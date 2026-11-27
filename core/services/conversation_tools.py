"""单轮对话可调用的受控语义工具；持续播放在反馈成功后才提交。"""

from dataclasses import dataclass, field
import json
import re
from typing import Any

from core.services.native_bridge import NativeBridgeService, OperationOutcome
from core.services.music import READ_ONLY_MUSIC


@dataclass
class ConversationTools:
    bridge: NativeBridgeService
    session_key: str
    home: Any = None
    user_text: str = ""
    records: Any = None
    music: Any = None
    defer_music: bool = True
    _record_results: list = field(default_factory=list)
    _mutation_sent: bool = False
    outcomes: list[dict[str, Any]] = field(default_factory=list)
    _calls: dict[str, tuple[str, dict[str, Any], dict[str, Any]]] = field(default_factory=dict)
    _deferred: tuple[str, str] | None = None
    _deferred_music: tuple[str, str, dict] | None = None
    _finished: bool = False

    @property
    def definitions(self) -> list[dict[str, Any]]:
        if self.records:
            from core.services.ambient.tools import record_intent
            if record_intent(self.user_text):
                return self.records.definitions
        native = [{"type": "function", "function": {
            "name": "xiaoai_command",
            "description": "提交明确原生请求。short 静默执行后反馈受理情况；continuous 音乐等持续播放须等反馈结束后提交，不能宣称已完成。",
            "parameters": {"type": "object", "properties": {
                "command": {"type": "string", "maxLength": 1000},
                "playback": {"type": "string", "enum": ["short", "continuous"]},
            }, "required": ["command", "playback"], "additionalProperties": False},
        }}, {"type": "function", "function": {
            "name": "xiaoai_end_conversation",
            "description": "结束当前小爱豆包混合连续对话并清理播放、录音、唤醒词和灯效；只在用户明确结束对话时调用。",
            "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
        }}, {"type": "function", "function": {
            "name": "xiaoai_device_status",
            "description": "只读查询小爱音箱型号、固件、麦克风、LED 和 Client 状态；不会播放、唤醒、改音量或修改设备。",
            "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
        }}]
        if self.music:
            native.extend(self.music.definitions)
        if self.home and self.home.read_only:
            readonly_names = READ_ONLY_MUSIC | {'xiaoai_device_status'}
            readonly = [d for d in native if d['function']['name'] in readonly_names]
            return readonly + self.home.definitions
        return native + (self.home.definitions if self.home else [])

    async def invoke(self, call_id: str, name: str, arguments: str) -> dict[str, Any]:
        args = json.loads(arguments)
        if call_id in self._calls:
            old_name, old_args, result = self._calls[call_id]
            if (old_name, old_args) != (name, args):
                raise ValueError("同一工具调用标识不能改变参数")
            return result
        if self.records:
            from core.services.ambient.tools import record_intent
            if record_intent(self.user_text):
                try:
                    result = await self.records.invoke(name, args, self.user_text)
                except (ValueError, OSError):
                    self._record_results.append({'state': 'unavailable'})
                    raise
                self._record_results.append(result)
                wrapped = {"data": result}
                self._calls[call_id] = (name, args, wrapped)
                return wrapped
        if self.music and name.startswith("music_") and isinstance(args, dict):
            readonly_music = READ_ONLY_MUSIC
            if name not in readonly_music and self.home and self.home.read_only:
                raise ValueError('home_assistant_read_only')
            if name not in readonly_music and self._mutation_sent:
                raise ValueError('本轮已有设备操作，不能换路径双发')
            deferred_control = name in {'music_resume', 'music_next', 'music_previous'}
            deferred_play = name in {'music_play', 'music_playlist_play'} and args.get('enqueue', 'replace') in {'replace', 'play'}
            if self.defer_music and (deferred_control or deferred_play):
                if self._mutation_sent:
                    raise ValueError('本轮已有设备操作，不能换路径双发')
                if deferred_control:
                    if args:
                        raise ValueError('music_tool_arguments_invalid')
                else:
                    required_key = 'track_id' if name == 'music_play' else 'playlist_id'
                    if set(args) - {required_key, 'enqueue'} or not isinstance(args.get(required_key), str):
                        raise ValueError('music_tool_arguments_invalid')
                if name == 'music_play':
                    from core.services.music import TRACK_ID
                    if not TRACK_ID.fullmatch(args['track_id']):
                        raise ValueError('music_track_invalid')
                elif name == 'music_playlist_play':
                    import re
                    if not re.fullmatch(r'[1-9][0-9]{0,19}', args['playlist_id']):
                        raise ValueError('playlist_id_invalid')
                self._mutation_sent = True
                self._deferred_music = (call_id, name, dict(args))
                result = {'status': 'prepared', 'message': '播放请求已登记；语音反馈结束后检查并提交，尚未确认播放'}
            else:
                if name not in readonly_music:
                    self._mutation_sent = True
                result = await self.music.invoke(name, args, session_key=self.session_key, request_id=call_id)
            wrapped = {"data": result}
            self._calls[call_id] = (name, args, wrapped)
            if isinstance(result, dict) and 'message' in result:
                self.outcomes.append(result)
            return wrapped
        if self.home and (name.startswith("ha_") or name == "device_control") and isinstance(args, dict):
            mutating = name not in ("ha_entities","ha_state","ha_services","ha_history","ha_pending","ha_rules","ha_tasks")
            if mutating and self._mutation_sent:
                raise ValueError("本轮已选择控制路径，不能再次发令")
            result = await self.home.invoke(name, args, self.session_key, self.user_text, request_id=call_id)
            if mutating:
                self._mutation_sent = True
                if isinstance(result,dict) and "message" in result:
                    self.outcomes.append(result)
            wrapped = {"data": result}
            self._calls[call_id] = (name, args, wrapped)
            return wrapped
        if name == "xiaoai_device_status" and args == {}:
            result = {"data": await self.bridge.readonly_diagnostics()}
            self._calls[call_id] = (name, args, result)
            return result
        if name != "xiaoai_command" or not isinstance(args, dict) or set(args) != {"command", "playback"}:
            raise ValueError("仅允许已注册工具及白名单参数")
        if self.home and self.home.read_only:
            raise ValueError("home_assistant_read_only")
        command, playback = args["command"], args["playback"]
        if not isinstance(command, str) or not command.strip() or len(command) > 1000 or '\x00' in command or playback not in ("short", "continuous"):
            raise ValueError("原生指令参数无效")
        if self.home and (playback != "continuous" or not re.fullmatch(r"播放(?:音乐|歌曲|一首歌|歌单)", command.strip())):
            raise ValueError("设备操作必须使用实体绑定的device_control；自由文本仅允许播放音乐")
        if self._deferred:
            raise ValueError("持续播放已准备，本轮不能再追加操作")
        if self._mutation_sent:
            raise ValueError("本轮已有设备操作，不能换路径双发")
        self._mutation_sent = True
        request_id = call_id
        if playback == "continuous":
            self._deferred = (request_id, command)
            result = {"status": "prepared", "request_id": request_id,
                      "message": "尚未提交；反馈完成后提交原生播放请求，结果未确认"}
        else:
            record = await self.bridge.submit(command, request_id=request_id, session_key=self.session_key, silent=True)
            result = record.as_dict()
        self._calls[call_id] = (name, args, result)
        self.outcomes.append(result)
        return result

    def feedback(self, model_text: str) -> str:
        """设备完成缺乏证据时使用可信回执，不能让模型把受理改写为成功。"""
        if self._record_results:
            for result in self._record_results:
                model_text = self.records.spoken(model_text, result)
        if not self.outcomes:
            return model_text
        return "；".join(dict.fromkeys(item["message"] for item in self.outcomes))

    @property
    def has_deferred_playback(self) -> bool:
        return (self._deferred is not None or self._deferred_music is not None) and not self._finished

    async def finish_feedback(self, succeeded: bool) -> bool:
        """返回是否交出音箱；取消/失败不提交准备中的播放。"""
        if self._finished:
            return False
        self._finished = True
        if self._deferred_music:
            request_id, name, args = self._deferred_music
            if not succeeded:
                await self.music.cancel_prepared(args, operation=name, session_key=self.session_key, request_id=request_id)
                return False
            result = await self.music.invoke(name, args, session_key=self.session_key, request_id=request_id)
            return result.get('status') in {'accepted', 'completed', 'unknown'}
        if not self._deferred:
            return False
        request_id, command = self._deferred
        if not succeeded:
            async def cancelled():
                return OperationOutcome("rejected", False, error="cancelled_before_submit", confirmation="not_submitted")
            await self.bridge.run_operation("xiaoai_command", command, {"silent": True}, cancelled,
                                            session_key=self.session_key, request_id=request_id)
            return False
        await self.bridge.submit(command, request_id=request_id, session_key=self.session_key, silent=True)
        # 请求已发出，即使回执未知也不恢复提示/录音去干扰可能已开始的音乐。
        return True
