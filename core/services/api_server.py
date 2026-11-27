"""
HTTP API Server for XiaoZhi
Provides endpoints to play text/audio remotely
"""

import asyncio
import json
import hmac
import os
import tempfile
import re
from collections.abc import Coroutine
from typing import Any

import open_xiaoai_server
from aiohttp import BodyPartReader, web
from core.ref import get_app, get_kws, get_speaker, get_xiaoai
from core.services.tts.doubao import DoubaoTTS
from core.services.tts.voice import VoiceDirective
from core.services.native_bridge import NativeBridgeService, OperationOutcome
from core.services.operation_records import OperationRecords
from core.utils.config import ConfigManager
from core.utils.logger import logger
from core.wakeup_session import EventManager


class APIServer:
    """HTTP API Server to control XiaoZhi speaker remotely"""

    def __init__(self, host: str = "0.0.0.0", port: int = 8080, *, operation_evidence: str = "device_interface"):
        self.host = host
        self.port = port
        self.config = ConfigManager.instance()
        @web.middleware
        async def authenticate(request, handler):
            token = os.environ.get('OPEN_XIAOAI_TOKEN', '')
            if request.path != '/api/health' and token:
                if not hmac.compare_digest(request.headers.get('Authorization', ''), 'Bearer ' + token):
                    return web.json_response({'error': 'unauthorized'}, status=401)
            return await handler(request)
        self.app = web.Application(middlewares=[authenticate])
        self.runner = None
        self.site = None
        self._announcement_tokens: set[int] = set()
        operation_db = os.environ.get(
            "XIAOAI_OPERATION_DB",
            self.config.get_app_config("xiaoai.operation_db", "app/xiaoai/operations.sqlite3"),
        )
        app = get_app()
        self.native_bridge = app.native_bridge if app is not None else NativeBridgeService(
            OperationRecords(operation_db), lambda: get_speaker(), evidence=operation_evidence
        )
        self.music = getattr(app, "music_service", None) if app is not None else None
        self._setup_routes()

    def _setup_routes(self):
        """Setup API routes"""
        self.app.router.add_post("/api/play/text", self.handle_play_text)
        self.app.router.add_post("/api/play/url", self.handle_play_url)
        self.app.router.add_post("/api/play/file", self.handle_play_file)
        self.app.router.add_get("/api/status", self.handle_get_status)
        self.app.router.add_get("/api/xiaoai/device-readonly", self.handle_device_readonly)
        self.app.router.add_post("/api/wakeup", self.handle_wakeup)
        self.app.router.add_post("/api/interrupt", self.handle_stop)
        self.app.router.add_get("/api/health", self.handle_health)
        self.app.router.add_post('/api/records/{operation:query|context|report|status}', self.handle_records)
        self.app.router.add_get('/api/tools', self.handle_tool_definitions)
        self.app.router.add_post('/api/tools/{name}', self.handle_tool_call)
        self.app.router.add_get('/api/music/status', self.handle_music_status)
        self.app.router.add_post('/api/music/search', self.handle_music_search)
        self.app.router.add_post('/api/music/{operation:play|pause|resume|stop|previous|next|volume|volume_relative|shuffle|repeat}', self.handle_music)
        self.app.router.add_get('/api/music/device/status', self.handle_music_device_status)
        self.app.router.add_post('/api/music/device/{operation:play|pause|resume|stop|volume}', self.handle_music_device)
        # TTS endpoints
        self.app.router.add_post("/api/tts/doubao", self.handle_tts_doubao)
        self.app.router.add_get("/api/tts/doubao_voices", self.handle_tts_voices)
        self.app.router.add_post("/api/xiaoai/command", self.handle_xiaoai_command)
        self.app.router.add_post(
            "/api/xiaoai/{operation:announce|status|interrupt|end_conversation|wakeup}", self.handle_xiaoai_control
        )
        self.app.router.add_get("/api/xiaoai/operations", self.handle_xiaoai_operations)
        self.app.router.add_get(
            "/api/xiaoai/operations/{request_id}", self.handle_xiaoai_operation
        )
        self.app.router.add_delete(
            "/api/xiaoai/operations/{request_id}", self.handle_delete_xiaoai_operation
        )

    def _create_background_task(
        self,
        coro: Coroutine[Any, Any, Any],
        name: str,
    ) -> asyncio.Task:
        """Create a background task and log any unhandled exception."""
        task = asyncio.create_task(coro)

        def _log_task_result(done_task: asyncio.Task):
            try:
                done_task.result()
            except Exception as exc:
                logger.error(f"[APIServer] Background task failed ({name}): {exc}")

        task.add_done_callback(_log_task_result)
        return task

    def _pause_kws_for_playback(self):
        """Pause custom wake-word detection while Bridge audio is playing.

        Direct TTS requests use the same speaker as conversational playback,
        so leaving KWS enabled would let the speaker's own audio retrigger a
        custom wake word. Preserve an already-paused state for an active
        conversation and restore it only when this playback acquired the
        pause.
        """
        kws = get_kws()
        if kws is None or not hasattr(kws, "pause"):
            return None
        was_paused = bool(getattr(kws, "paused", False))
        kws.pause()
        return kws, was_paused

    @staticmethod
    def _resume_kws_after_playback(guard) -> None:
        if guard is None:
            return
        kws, was_paused = guard
        if not was_paused and hasattr(kws, "resume"):
            kws.resume()

    async def _play_with_kws_guard(self, play_coro_factory) -> None:
        guard = self._pause_kws_for_playback()
        try:
            await play_coro_factory()
        finally:
            self._resume_kws_after_playback(guard)

    async def start(self):
        """Start the HTTP server"""
        if self.host not in ('127.0.0.1', 'localhost', '::1') and not os.environ.get('OPEN_XIAOAI_TOKEN', '').strip():
            raise ValueError('对外监听HTTP接口需要OPEN_XIAOAI_TOKEN')
        self.runner = web.AppRunner(self.app)
        await self.runner.setup()
        self.site = web.TCPSite(self.runner, self.host, self.port)
        await self.site.start()
        logger.info(f"[APIServer] HTTP server started at http://{self.host}:{self.port}")

    async def stop(self):
        """Stop the HTTP server"""
        self._cancel_announcements()
        if self.runner:
            await self.runner.cleanup()
            logger.info("[APIServer] HTTP server stopped")

    # ============ Handlers ============

    def _tool_context(self, session_key, user_text=''):
        from core.services.conversation_tools import ConversationTools
        if not isinstance(session_key, str) or not re.fullmatch(r'agent:xiaoai-doubao:[a-zA-Z0-9:_-]{1,160}', session_key):
            raise ValueError('invalid_session_key')
        if not isinstance(user_text, str) or len(user_text) > 4000:
            raise ValueError('invalid_user_text')
        app = get_app()
        active = getattr(app, 'conversation_tools', {}).get(session_key)
        if active is not None:
            return active, True
        return ConversationTools(self.native_bridge, session_key,
            home=getattr(app, 'home_assistant', None), records=getattr(app, 'record_tools', None),
            music=getattr(app, 'music_service', None),
            defer_music=False,
            user_text=user_text), False

    async def handle_tool_definitions(self, request):
        if not os.environ.get('OPEN_XIAOAI_TOKEN', '').strip():
            return web.json_response({'error': 'tool_token_required'}, status=503)
        try:
            tools, _ = self._tool_context(request.query.get('session_key', 'agent:xiaoai-doubao:default'))
            return web.json_response({'success': True, 'tools': tools.definitions})
        except (ValueError, TypeError):
            return web.json_response({'error': 'invalid_tool_request'}, status=400)

    async def handle_tool_call(self, request):
        """Hermes 原生工具经 HTTP 调用现有语义服务；不运行第二个 Agent。"""
        if not os.environ.get('OPEN_XIAOAI_TOKEN', '').strip():
            return web.json_response({'error': 'tool_token_required'}, status=503)
        try:
            data = await request.json()
            if not isinstance(data, dict) or set(data) - {'arguments', 'session_key', 'request_id', 'user_text'}:
                raise ValueError('invalid_tool_request')
            arguments, request_id = data.get('arguments', {}), data.get('request_id')
            if not isinstance(arguments, dict) or not isinstance(request_id, str) or not 1 <= len(request_id) <= 128:
                raise ValueError('invalid_tool_arguments')
            tools, active = self._tool_context(data.get('session_key', 'agent:xiaoai-doubao:default'), data.get('user_text', ''))
            name = request.match_info['name']
            allowed = {item['function']['name'] for item in tools.definitions}
            if name not in allowed:
                raise ValueError('tool_not_available')
            if not active and name == 'xiaoai_command' and arguments.get('playback') == 'continuous':
                raise ValueError('continuous_playback_requires_voice_turn')
            result = await tools.invoke(request_id, name, json.dumps(arguments, ensure_ascii=False))
            return web.json_response({'success': True, 'result': result})
        except (ValueError, TypeError, KeyError):
            return web.json_response({'error': 'invalid_tool_or_permission'}, status=400)
        except Exception as exc:
            logger.error(f'工具接口失败: {type(exc).__name__}', module='APIServer')
            return web.json_response({'error': 'tool_unavailable'}, status=503)

    async def handle_music_status(self, request):
        if self.music is None:
            return web.json_response({'error': 'music_disabled'}, status=503)
        try:
            return web.json_response({'success': True, 'data': await self.music.status_snapshot()})
        except ValueError as exc:
            return web.json_response({'error': str(exc)}, status=503)
        except Exception:
            return web.json_response({'error': 'music_status_unavailable'}, status=503)

    async def handle_music_device_status(self, request):
        if self.music is None:
            return web.json_response({'error': 'music_disabled'}, status=503)
        return web.json_response({'success': True, 'data': await self.music.device_status()})

    async def handle_music_device(self, request):
        if self.music is None:
            return web.json_response({'error': 'music_disabled'}, status=503)
        try:
            data = await request.json()
            if not isinstance(data, dict) or not isinstance(data.get('request_id'), str):
                raise ValueError('music_request_id_required')
            result = await self.music.device_action(request.match_info['operation'], data,
                        request_id=data['request_id'], session_key='ha:music:device')
            return web.json_response({'success': result.status in {'accepted', 'completed'}, 'operation': result.as_dict()})
        except (ValueError, TypeError):
            return web.json_response({'error': 'music_device_request_invalid'}, status=400)
        except Exception:
            return web.json_response({'error': 'music_device_unavailable'}, status=503)

    async def handle_music_search(self, request):
        if self.music is None:
            return web.json_response({'error': 'music_disabled'}, status=503)
        try:
            data = await request.json()
            if not isinstance(data, dict) or set(data) - {'query'}:
                raise ValueError('music_search_request_invalid')
            result = await self.music.search(data.get('query'))
            return web.json_response({'success': True, 'results': result})
        except (ValueError, TypeError, json.JSONDecodeError) as exc:
            return web.json_response({'error': str(exc)}, status=400)
        except Exception:
            return web.json_response({'error': 'music_search_unavailable'}, status=503)

    async def handle_music(self, request):
        if self.music is None:
            return web.json_response({'error': 'music_disabled'}, status=503)
        try:
            data = await request.json()
            operation = request.match_info['operation']
            request_id = data.get('request_id')
            session_key = data.get('session_key', 'agent:xiaoai-doubao:default')
            if not isinstance(request_id, str) or not isinstance(session_key, str):
                raise ValueError('music_request_id_required')
            if operation == 'play':
                result = await self.music.play(session_key=session_key, request_id=request_id, **{
                    key: data[key] for key in ('url', 'track_id', 'media_content_type', 'enqueue', 'title', 'artist', 'album') if key in data
                })
            elif operation == 'volume':
                result = await self.music.volume(data.get('volume_level'), session_key=session_key, request_id=request_id)
            elif operation == 'volume_relative':
                result = await self.music.volume_relative(data.get('delta', 0.05), session_key=session_key, request_id=request_id)
            elif operation == 'shuffle':
                result = await self.music.shuffle(data.get('shuffle_enabled'), session_key=session_key, request_id=request_id)
            elif operation == 'repeat':
                result = await self.music.repeat(data.get('repeat_mode'), session_key=session_key, request_id=request_id)
            else:
                result = await getattr(self.music, operation)(session_key=session_key, request_id=request_id)
            return web.json_response({'success': result.status in ('accepted', 'completed'), 'operation': result.as_dict()})
        except (ValueError, TypeError, json.JSONDecodeError) as exc:
            return web.json_response({'error': str(exc)}, status=400)
        except Exception:
            return web.json_response({'error': 'music_operation_unavailable'}, status=503)

    async def handle_records(self, request):
        """记录专用只读入口；不回落到任何设备操作或音频接口。"""
        token = os.environ.get('OPEN_XIAOAI_TOKEN', '')
        if not token or not hmac.compare_digest(request.headers.get('Authorization', ''), 'Bearer ' + token):
            return web.json_response({'error': 'unauthorized'}, status=401)
        app = get_app()
        records = getattr(app, 'record_tools', None)
        if records is None:
            return web.json_response({'error': 'ambient_recording_disabled'}, status=503)
        try:
            data = await request.json()
            result = await records.invoke('record_' + request.match_info['operation'], data, '查询对话记录')
            return web.json_response({'success': True, 'data': result})
        except (ValueError, TypeError, KeyError):
            return web.json_response({'error': 'invalid_record_query'}, status=400)
        except Exception:
            return web.json_response({'error': 'record_store_unavailable'}, status=503)

    async def handle_xiaoai_command(self, request: web.Request) -> web.Response:
        """经受控接口提交一条自然语言原生指令，并返回持久化记录。"""
        try:
            data = await request.json()
        except (json.JSONDecodeError, ValueError):
            return web.json_response({"success": False, "error": "Invalid JSON"}, status=400)
        if not isinstance(data, dict):
            return web.json_response(
                {"success": False, "error": "JSON body must be an object"}, status=400
            )

        try:
            record = await self.native_bridge.submit(
                data.get("command", ""),
                session_key=data.get("session_key", "agent:xiaoai-doubao:default"),
                request_id=data.get("request_id"),
                silent=data.get("silent", True),
                timeout_ms=data.get("timeout_ms", 10000),
            )
        except ValueError as exc:
            return web.json_response({"success": False, "error": str(exc)}, status=400)
        except Exception as exc:
            logger.error(f"[APIServer] Native XiaoAI command failed: {type(exc).__name__}")
            return web.json_response(
                {"success": False, "error": type(exc).__name__}, status=500
            )

        status = 202 if record.status == "accepted" else 200
        return web.json_response(
            {"success": record.status == "accepted", "operation": record.as_dict()},
            status=status,
        )

    async def handle_xiaoai_control(self, request: web.Request) -> web.Response:
        """仅接受已注册的播报、状态、打断和调度唤醒动作，并记录实际结果。"""
        try:
            data = await request.json()
            if not isinstance(data, dict):
                raise ValueError("JSON body must be an object")
            action = request.match_info["operation"]
            command = data.get("text", "") if action == "announce" else action
            parameters: dict[str, Any] = {}
            if action == "announce":
                if not isinstance(command, str) or not command.strip() or len(command) > 1000:
                    raise ValueError("text 必须是 1 到 1000 字的非空文本")
                speed = data.get("speed", 1.0)
                if type(speed) not in (int, float) or not 0.5 <= speed <= 2.0:
                    raise ValueError("speed 必须在 0.5 到 2.0 之间")
                speaker_id = data.get("speaker_id")
                if speaker_id is not None and (not isinstance(speaker_id, str) or len(speaker_id) > 128):
                    raise ValueError("speaker_id 无效")
                # 参数白名单不会把工具请求中的凭据或其他字段写入操作记录。
                voice = VoiceDirective.from_mapping(data)
                parameters = {
                    "speaker_id": speaker_id, "speed": speed,
                    "context_texts": voice.context_texts() if voice else None,
                    "emotion": voice.emotion if voice else None,
                    "explicit_language": voice.explicit_language if voice else None,
                    "explicit_dialect": voice.explicit_dialect if voice else None,
                }
            elif action == "wakeup":
                if type(data.get("silent", True)) is not bool:
                    raise ValueError("silent 必须是布尔值")
                parameters = {"silent": data.get("silent", True)}

            async def invoke() -> OperationOutcome:
                speaker = get_speaker()
                if speaker is None:
                    return OperationOutcome("rejected", False, error="speaker_unavailable", confirmation="rejected")
                if action == "status":
                    playing = await speaker.get_playing()
                    return OperationOutcome("completed", True, {"status": playing, "cached": True}, confirmation="cached_status")
                if action == "interrupt":
                    self._cancel_announcements()
                    await speaker.stop_device_audio()
                    return OperationOutcome("accepted", True, {"control_returned": True}, confirmation="accepted_only")
                if action == "end_conversation":
                    result = await EventManager.end_conversation()
                    return OperationOutcome("completed", True, result, confirmation="completed")
                if action == "wakeup":
                    accepted = await speaker.wake_up(awake=True, silent=parameters["silent"])
                    return OperationOutcome(
                        "accepted" if accepted else "unknown", True if accepted else None,
                        {"control_returned": accepted}, confirmation="accepted_only" if accepted else "unknown",
                    )
                await self._announce_xiaoai(command, parameters)
                return OperationOutcome("accepted", True, {"playback_call_returned": True}, confirmation="accepted_only")

            record = await self.native_bridge.run_operation(
                f"xiaoai_{action}", command, parameters, invoke,
                session_key=data.get("session_key", "agent:xiaoai-doubao:default"),
                request_id=data.get("request_id"), timeout_ms=data.get("timeout_ms", 10000),
            )
        except (ValueError, json.JSONDecodeError) as exc:
            return web.json_response({"success": False, "error": str(exc)}, status=400)
        except Exception as exc:
            logger.error(f"[APIServer] Controlled operation failed: {type(exc).__name__}")
            return web.json_response({"success": False, "error": type(exc).__name__}, status=500)
        return web.json_response(
            {"success": record.status in ("accepted", "completed"), "operation": record.as_dict()},
            status=202 if record.status == "accepted" else 200,
        )

    async def _announce_xiaoai(self, text: str, parameters: dict[str, Any]) -> None:
        """使用服务端豆包凭据进行阻塞播报，不接受 Agent 提供凭据或文件路径。"""
        config = self.config.get_app_config("tts.doubao", {})
        if not config.get("api_key"):
            raise ValueError("Doubao TTS credentials not configured")
        speaker_id = parameters["speaker_id"] or config.get("default_speaker", "zh_female_vv_uranus_bigtts")
        tts = DoubaoTTS(api_key=config["api_key"],
                        resource_id=config.get("resource_id"), speaker=speaker_id)
        play = (
            getattr(open_xiaoai_server, "tts_stream_play", None)
            if config.get("stream", False)
            else None
        ) or open_xiaoai_server.tts_play
        self._cancel_announcements()
        token = open_xiaoai_server.begin_playback_session()
        self._announcement_tokens.add(token)
        try:
            await play(
                text, api_key=config["api_key"], resource_id=tts.resource_id,
                speaker=speaker_id, speed=parameters["speed"], format=tts.resolve_audio_format(text), sample_rate=24000,
                emotion=parameters["emotion"], context_texts=parameters["context_texts"], playback_token=token,
                explicit_language=parameters["explicit_language"], explicit_dialect=parameters["explicit_dialect"],
            )
            if token not in self._announcement_tokens:
                raise RuntimeError("announcement_interrupted")
        finally:
            # 只取消自己持有的令牌，不能停止后来开始的其他播报。
            open_xiaoai_server.stop_tts_playback(token)
            self._announcement_tokens.discard(token)

    def _cancel_announcements(self) -> None:
        """使受控播报令牌失效，原生异步合成即使迟到也不能继续发送音频。"""
        for token in self._announcement_tokens:
            open_xiaoai_server.stop_tts_playback(token)
        self._announcement_tokens.clear()

    async def handle_xiaoai_operations(self, request: web.Request) -> web.Response:
        try:
            limit = int(request.query.get("limit", "50"))
        except ValueError:
            return web.json_response({"success": False, "error": "limit 无效"}, status=400)
        records = await self.native_bridge.list(
            limit=limit, session_key=request.query.get("session_key")
        )
        return web.json_response(
            {"success": True, "operations": [record.as_dict() for record in records]}
        )

    async def handle_xiaoai_operation(self, request: web.Request) -> web.Response:
        record = await self.native_bridge.get(request.match_info["request_id"])
        if record is None:
            return web.json_response({"success": False, "error": "operation_not_found"}, status=404)
        return web.json_response({"success": True, "operation": record.as_dict()})

    async def handle_delete_xiaoai_operation(self, request: web.Request) -> web.Response:
        deleted = await self.native_bridge.delete(request.match_info["request_id"])
        if not deleted:
            return web.json_response({"success": False, "error": "operation_not_found"}, status=404)
        return web.json_response({"success": True, "deleted": True})

    async def handle_play_text(self, request: web.Request) -> web.Response:
        """
        POST /api/play/text
        Play text via TTS

        Request body:
            {
                "text": "你好",           # required
                "blocking": false,        # optional, default false
                "timeout": 60000          # optional, timeout in ms
            }
        """
        try:
            data = await request.json()
            text = data.get("text")

            if not text:
                return web.json_response(
                    {"success": False, "error": "Missing required field: text"},
                    status=400
                )

            blocking = data.get("blocking", False)
            timeout = data.get("timeout", 10 * 60 * 1000)

            speaker = get_speaker()
            if not speaker:
                return web.json_response(
                    {"success": False, "error": "Speaker not initialized"},
                    status=503
                )

            # Run in background to not block the response
            if blocking:
                result = await speaker.play(text=text, blocking=True, timeout=timeout)
                return web.json_response({"success": result})
            else:
                asyncio.create_task(speaker.play(text=text, blocking=False, timeout=timeout))
                return web.json_response({"success": True, "message": "Playing text in background"})

        except json.JSONDecodeError:
            return web.json_response(
                {"success": False, "error": "Invalid JSON"},
                status=400
            )
        except Exception as e:
            logger.error(f"[APIServer] Error playing text: {e}")
            return web.json_response(
                {"success": False, "error": str(e)},
                status=500
            )

    async def handle_play_url(self, request: web.Request) -> web.Response:
        """
        POST /api/play/url
        Play audio from URL

        Request body:
            {
                "url": "http://example.com/audio.mp3",  # required
                "blocking": false,                       # optional, default false
                "timeout": 60000                         # optional, timeout in ms
            }
        """
        try:
            data = await request.json()
            url = data.get("url")

            if not url:
                return web.json_response(
                    {"success": False, "error": "Missing required field: url"},
                    status=400
                )

            blocking = data.get("blocking", False)
            timeout = data.get("timeout", 10 * 60 * 1000)

            speaker = get_speaker()
            if not speaker:
                return web.json_response(
                    {"success": False, "error": "Speaker not initialized"},
                    status=503
                )

            if blocking:
                result = await speaker.play(url=url, blocking=True, timeout=timeout)
                return web.json_response({"success": result})
            else:
                asyncio.create_task(speaker.play(url=url, blocking=False, timeout=timeout))
                return web.json_response({"success": True, "message": "Playing URL in background"})

        except json.JSONDecodeError:
            return web.json_response(
                {"success": False, "error": "Invalid JSON"},
                status=400
            )
        except Exception as e:
            logger.error(f"[APIServer] Error playing URL: {e}")
            return web.json_response(
                {"success": False, "error": str(e)},
                status=500
            )

    async def handle_play_file(self, request: web.Request) -> web.Response:
        """
        POST /api/play/file
        Upload and play audio file directly via audio buffer

        Request: multipart/form-data
            - file: audio file (required, mp3/wav/opus etc.)

        Query params:
            - blocking: true/false (optional, default false)
            - sample_rate: target sample rate in Hz (optional, default 24000, can be 48000, 44100, etc.)

        Response:
            {
                "success": true,
                "message": "File played"
            }
        """
        try:
            # Parse query params
            blocking = request.query.get("blocking", "false").lower() == "true"
            sample_rate = int(request.query.get("sample_rate", "24000"))

            reader = await request.multipart()

            # Get the file field
            field = await reader.next()
            if not isinstance(field, BodyPartReader) or field.name != "file":
                return web.json_response(
                    {"success": False, "error": "Missing required field: file"},
                    status=400
                )

            # Check filename
            filename = field.filename
            if not filename:
                return web.json_response(
                    {"success": False, "error": "No filename provided"},
                    status=400
                )

            speaker = get_speaker()
            if not speaker:
                return web.json_response(
                    {"success": False, "error": "Speaker not initialized"},
                    status=503
                )

            suffix = os.path.splitext(filename)[1] or ".mp3"
            with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as temp_file:
                total_size = 0
                while True:
                    chunk = await field.read_chunk(size=8192)
                    if not chunk:
                        break
                    temp_file.write(chunk)
                    total_size += len(chunk)
                temp_path = temp_file.name

            logger.info(f"[APIServer] Received file: {filename}, size: {total_size} bytes, blocking={blocking}, sample_rate={sample_rate}")
            logger.info(f"[APIServer] Saved upload to temp file: {temp_path}")

            async def play_audio():
                try:
                    success = await speaker.play_server_file(
                        temp_path,
                        blocking=True,
                        sample_rate=sample_rate,
                    )
                    if success:
                        logger.info(f"[APIServer] Finished playing: {filename}")
                    else:
                        logger.error(f"[APIServer] Error playing file: {filename}")
                    return success
                finally:
                    if os.path.exists(temp_path):
                        os.unlink(temp_path)

            if blocking:
                # Wait for playback to complete
                success = await play_audio()
                return web.json_response({
                    "success": success,
                    "message": f"Finished playing: {filename}",
                    "filename": filename,
                    "size": total_size,
                    "sample_rate": sample_rate
                })
            else:
                # Run in background
                asyncio.create_task(play_audio())
                return web.json_response({
                    "success": True,
                    "message": f"Playing file: {filename}",
                    "filename": filename,
                    "size": total_size,
                    "sample_rate": sample_rate
                })

        except Exception as e:
            logger.error(f"[APIServer] Error handling file upload: {e}")
            return web.json_response(
                {"success": False, "error": str(e)},
                status=500
            )

    async def handle_get_status(self, request: web.Request) -> web.Response:
        """
        GET /api/status
        Get current speaker status
        """
        try:
            speaker = get_speaker()

            if not speaker:
                return web.json_response(
                    {"success": False, "error": "Speaker not initialized"},
                    status=503
                )

            status = await speaker.get_playing()

            return web.json_response({
                "success": True,
                "data": {
                    "status": status  # "playing", "paused", "idle"
                }
            })

        except Exception as e:
            logger.error(f"[APIServer] Error getting status: {e}")
            return web.json_response(
                {"success": False, "error": str(e)},
                status=500
            )

    async def handle_device_readonly(self, request: web.Request) -> web.Response:
        """Return fixed, read-only device diagnostics; never accepts commands."""
        try:
            speaker = get_speaker()
            if not speaker:
                return web.json_response(
                    {"success": False, "error": "Speaker not initialized"}, status=503
                )
            return web.json_response({"success": True, "data": await speaker.get_readonly_diagnostics()})
        except Exception as exc:
            logger.error(f"[APIServer] Read-only device diagnostics failed: {type(exc).__name__}")
            return web.json_response({"success": False, "error": "device_diagnostics_unavailable"}, status=503)

    async def handle_wakeup(self, request: web.Request) -> web.Response:
        """
        POST /api/wakeup
        Wake up the speaker

        Request body:
            {
                "silent": false   # optional, default false (audible wakeup)
            }
        """
        try:
            data = await request.json() if request.can_read_body else {}
            silent = data.get("silent", False)

            speaker = get_speaker()
            if not speaker:
                return web.json_response(
                    {"success": False, "error": "Speaker not initialized"},
                    status=503
                )

            result = await speaker.wake_up(awake=True, silent=silent)
            return web.json_response({"success": result})

        except Exception as e:
            logger.error(f"[APIServer] Error waking up: {e}")
            return web.json_response(
                {"success": False, "error": str(e)},
                status=500
            )

    async def handle_stop(self, request: web.Request) -> web.Response:
        """
        POST /api/interrupt
        Interrupt current playback
        """
        try:
            speaker = get_speaker()
            xiaoai = get_xiaoai()
            if not speaker:
                return web.json_response(
                    {"success": False, "error": "Speaker not initialized"},
                    status=503
                )

            await speaker.stop_device_audio()
            # 停止连续对话
            if xiaoai:
                xiaoai.stop_conversation()

            return web.json_response({"success": True})

        except Exception as e:
            logger.error(f"[APIServer] Error interrupting: {e}")
            return web.json_response(
                {"success": False, "error": str(e)},
                status=500
            )

    async def handle_health(self, request: web.Request) -> web.Response:
        """
        GET /api/health
        Health check endpoint
        """
        return web.json_response({
            "success": True,
            "data": {
                "status": "healthy",
                "speaker_ready": get_speaker() is not None
            }
        })

    async def handle_tts_doubao(self, request: web.Request) -> web.Response:
        """
        POST /api/tts/doubao
        Synthesize text using Doubao (ByteDance Volcano) TTS and play it

        Request body:
            {
                "text": "你好",                    # required
                "api_key": "your_api_key",         # optional (uses config if not provided)
                "resource_id": "your_resource_id", # optional (auto-detected based on speaker_id)
                "speaker_id": "zh_female_cancan_mars_bigtts",  # optional, default voice
                "speed": 1.0,                       # optional, 0.5-2.0
                "blocking": true,                   # optional, default false
                "emotion": "happy",                 # optional, emotion for multi-emotion speakers
                "explicit_language": "zh",          # optional, e.g. zh or en
                "explicit_dialect": "sichuan",      # optional, supported dialect hint
                "context_texts": [                   # optional, only for 2.0 speakers (only first value effective)
                    "你可以说慢一点吗？",
                    "你可以用特别痛心的语气说话吗？",
                    "你能用骄傲的语气来说话吗？"
                ]
            }
        """
        speaker_id = "<unknown>"
        resource_id_for_log = "<unknown>"
        resolved_format = "<unknown>"
        blocking = False
        use_stream = False

        try:
            data = await request.json()
            text = data.get("text")

            if not text:
                return web.json_response(
                    {"success": False, "error": "Missing required field: text"},
                    status=400
                )

            # Get credentials from request or config
            tts_config = self.config.get_app_config("tts.doubao", {})

            api_key = data.get("api_key") or tts_config.get("api_key")
            # resource_id is now optional - will be auto-detected based on speaker
            resource_id = data.get("resource_id") or tts_config.get("resource_id")
            resource_id_for_log = resource_id or "<auto>"

            if not api_key:
                return web.json_response(
                    {"success": False, "error": "Doubao TTS credentials not configured. Configure DOUBAO_TTS_API_KEY"},
                    status=400
                )

            speaker_id = data.get("speaker_id") or data.get("speaker") or tts_config.get("default_speaker") or "zh_female_vv_uranus_bigtts"
            speed = float(data.get("speed", 1.0))
            blocking = data.get("blocking", False)
            voice_directive = VoiceDirective.from_mapping(data)
            context_texts = voice_directive.context_texts() if voice_directive else None
            emotion = voice_directive.emotion if voice_directive else None
            explicit_language = (
                voice_directive.explicit_language if voice_directive else None
            )
            explicit_dialect = (
                voice_directive.explicit_dialect if voice_directive else None
            )

            speaker = get_speaker()
            if not speaker:
                return web.json_response(
                    {"success": False, "error": "Speaker not initialized"},
                    status=503
                )

            # Create TTS instance (auto-detects resource_id if not provided)
            tts = DoubaoTTS(
                api_key=api_key,
                resource_id=resource_id,
                speaker=speaker_id,
            )
            resolved_format = tts.resolve_audio_format(text)
            resource_id_for_log = tts.resource_id
            logger.info(
                f"[APIServer] Doubao TTS: speaker={speaker_id}, resource_id={tts.resource_id}, format={resolved_format}"
            )

            use_stream = tts_config.get("stream", False)
            if use_stream:
                async def play_tts_stream():
                    # Keep the KWS guard alive for the full playback. The
                    # native "background" helper returns after request
                    # acceptance, which would reopen KWS while audio is still
                    # coming from the speaker.
                    await open_xiaoai_server.tts_stream_play(
                        text,
                        api_key=api_key,
                        resource_id=tts.resource_id,
                        speaker=speaker_id,
                        speed=speed,
                        format=resolved_format,
                        sample_rate=24000,
                        emotion=emotion,
                        context_texts=context_texts,
                        explicit_language=explicit_language,
                        explicit_dialect=explicit_dialect,
                    )

                if blocking:
                    guard = self._pause_kws_for_playback()
                    try:
                        await play_tts_stream()
                    finally:
                        self._resume_kws_after_playback(guard)
                else:
                    self._create_background_task(
                        self._play_with_kws_guard(play_tts_stream),
                        "doubao_tts_stream",
                    )
            else:
                async def play_tts_audio():
                    await open_xiaoai_server.tts_play(
                        text,
                        api_key=api_key,
                        resource_id=tts.resource_id,
                        speaker=speaker_id,
                        speed=speed,
                        format=resolved_format,
                        sample_rate=24000,
                        emotion=emotion,
                        context_texts=context_texts,
                        explicit_language=explicit_language,
                        explicit_dialect=explicit_dialect,
                    )
                    logger.debug("[APIServer] Finished playing TTS audio")

                if blocking:
                    guard = self._pause_kws_for_playback()
                    try:
                        await play_tts_audio()
                    except Exception as e:
                        return web.json_response(
                            {"success": False, "error": f"TTS playback failed: {type(e).__name__}"},
                            status=500
                        )
                    finally:
                        self._resume_kws_after_playback(guard)
                else:
                    self._create_background_task(
                        self._play_with_kws_guard(play_tts_audio),
                        "doubao_tts",
                    )

            if blocking:
                return web.json_response({
                    "success": True,
                    "message": f"TTS played: {text[:50]}..." if len(text) > 50 else f"TTS played: {text}",
                    "speaker_id": speaker_id,
                })

            return web.json_response(
                {
                    "success": True,
                    "message": "TTS request accepted for background playback",
                    "speaker_id": speaker_id,
                    "accepted": True,
                    "blocking": False,
                },
                status=202,
            )

        except json.JSONDecodeError:
            return web.json_response(
                {"success": False, "error": "Invalid JSON"},
                status=400
            )
        except Exception as e:
            logger.error(
                f"[APIServer] Doubao TTS failed: "
                f"speaker={speaker_id}, resource_id={resource_id_for_log}, "
                f"format={resolved_format}, blocking={blocking}, stream={use_stream}, "
                f"error={type(e).__name__}"
            )
            return web.json_response(
                {"success": False, "error": type(e).__name__},
                status=500
            )

    async def handle_tts_voices(self, request: web.Request) -> web.Response:
        """
        GET /api/tts/doubao_voices
        Get available TTS voices for Doubao

        Query params:
            - version: "1.0", "2.0", or "all" (optional, default shows all)
        """
        try:
            tts_config = self.config.get_app_config("tts.doubao", {})
            resource_id = tts_config.get("resource_id", "")

            # Get version from query param or auto-detect from resource_id
            version = request.query.get("version", "all")

            if version == "2.0":
                voices = DoubaoTTS.VOICES_2_0
            elif version == "1.0":
                voices = DoubaoTTS.VOICES_1_0
            else:
                voices = DoubaoTTS.list_voices()
                # Add version info for all voices
                return web.json_response({
                    "success": True,
                    "data": {
                        "provider": "doubao",
                        "resource_id": resource_id,
                        "versions": {
                            "1.0": {
                                "count": len(DoubaoTTS.VOICES_1_0),
                                "description": "豆包语音合成模型1.0",
                                "voices": DoubaoTTS.VOICES_1_0
                            },
                            "2.0": {
                                "count": len(DoubaoTTS.VOICES_2_0),
                                "description": "豆包语音合成模型2.0 - 支持情感变化、指令遵循、ASMR",
                                "voices": DoubaoTTS.VOICES_2_0
                            }
                        },
                        "total_voices": len(voices)
                    }
                })

            return web.json_response({
                "success": True,
                "data": {
                    "provider": "doubao",
                    "version": version,
                    "resource_id": resource_id,
                    "voices": voices,
                    "count": len(voices)
                }
            })
        except Exception as e:
            logger.error(f"[APIServer] Error getting voices: {e}")
            return web.json_response(
                {"success": False, "error": str(e)},
                status=500
            )
