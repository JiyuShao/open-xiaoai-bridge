import asyncio
import math
import os
import json
import shlex
from typing import Literal

import open_xiaoai_server

from core.ref import get_xiaoai, set_speaker
from core.utils.base import json_decode, json_encode
from core.utils.logger import logger


class CommandResult:
    def __init__(self, stdout: str, stderr: str, exit_code: int):
        self.stdout = stdout
        self.stderr = stderr
        self.exit_code = exit_code


class SpeakerManager:
    # LX06 1.94.13 exposes these vendor LED patterns through the firmware
    # scripts.  Keep the allowlist local so a config typo can never turn this
    # feedback path into an arbitrary remote shell command.
    _LED_PATTERNS = frozenset({"1", "2", "3", "11"})
    status: Literal["playing", "paused", "idle"] = "idle"

    def __init__(self):
        set_speaker(self)

    async def get_playing(self, sync=False):
        """获取播放状态"""
        if sync:
            # 同步远端最新状态
            res = await self.run_shell("mphelper mute_stat")
            if "1" in res.stdout:
                self.status = "playing"
            elif "2" in res.stdout:
                self.status = "paused"
        return self.status

    async def set_playing(self, playing=True):
        """播放/暂停"""
        command = "mphelper play" if playing else "mphelper pause"
        res = await self.run_shell(command)
        return '"code": 0' in res.stdout

    async def get_media_status(self):
        """回读媒体播放器；未知协议或失败不能回落到本地乐观状态。"""
        result = await self.run_shell('ubus call mediaplayer player_get_play_status')
        try:
            data = json.loads(result.stdout)
        except (ValueError, TypeError):
            return {'status': 'unknown'}
        if result.exit_code != 0 or not isinstance(data, dict) or data.get('code', 0) != 0:
            return {'status': 'unknown'}
        info = data.get('info', data.get('data', data))
        if isinstance(info, str):
            try:
                info = json.loads(info)
            except (ValueError, TypeError):
                return {'status': 'unknown'}
        if not isinstance(info, dict):
            return {'status': 'unknown'}
        status = {'play': 'playing', 'playing': 'playing', 'pause': 'paused',
                  'paused': 'paused', 'stop': 'idle', 'stopped': 'idle',
                  'idle': 'idle'}.get(info.get('status'), 'unknown')
        observed = {'status': status}
        volume = info.get('volume')
        if type(volume) in {int, float} and 0 <= volume <= 100:
            observed['volume_level'] = volume / 100
        return observed

    async def stop_media_playback(self):
        """只停止媒体播放器，避免音乐停止请求误杀当前 Hermes 播报。"""
        result = await self.run_shell('ubus call mediaplayer player_play_operation \'{"action":"stop"}\'')
        try:
            payload = json.loads(result.stdout)
        except (ValueError, TypeError):
            return False
        return result.exit_code == 0 and isinstance(payload, dict) and payload.get('code') == 0

    async def set_volume(self, volume: int):
        """设置音量；只接受 0 到 100 的数值，不开放任意 shell。"""
        if type(volume) is not int or not 0 <= volume <= 100:
            raise ValueError("volume must be an integer in [0, 100]")
        res = await self.run_shell(f"mphelper volume_set {volume}")
        return '"code": 0' in res.stdout

    async def play(
        self,
        text=None,
        url=None,
        buffer=None,
        server_file=None,
        blocking=True,
        timeout=10 * 60 * 1000,
    ):
        """
        播放文字、音频链接、音频流

        参数:
            text: 文字内容
            url: 音频链接
            buffer: 音频流
            server_file: 服务端本地音频文件路径
            timeout: 超时时长（毫秒），默认10分钟
            blocking: 是否阻塞运行
        """
        if server_file is not None:
            return await self.play_server_file(
                file_path=server_file,
                blocking=blocking,
            )

        if buffer is not None:
            return get_xiaoai().on_output_data(buffer)

        if blocking:
            command = (
                f"miplayer -f {shlex.quote(url)}"
                if url
                else f"/usr/sbin/tts_play.sh '{text.replace("'", "'\\''") or '你好'}'"
            )
            res = await self.run_shell(command, timeout=timeout)
            return res.exit_code == 0

        if url:
            data = json_encode({"url": url, "type": 1})
            command = f"ubus call mediaplayer player_play_url {shlex.quote(data)}"
        else:
            data = json_encode({"text": text or "你好", "save": 0})
            command = f"ubus call mibrain text_to_speech {shlex.quote(data)}"

        res = await self.run_shell(command, timeout=timeout)
        return '"code": 0' in res.stdout if res else False

    async def play_server_file(
        self,
        file_path: str,
        blocking: bool = True,
        sample_rate: int = 24000,
    ) -> bool:
        """播放服务端本地音频文件（解码为 PCM 后推流到音箱）"""
        if not file_path:
            raise ValueError("file_path is required")

        if not os.path.isfile(file_path):
            raise FileNotFoundError(file_path)

        logger.info(
            f"[Speaker] Playing local file via Rust audio pipeline: {file_path}, "
            f"sample_rate={sample_rate}"
        )

        if blocking:
            await open_xiaoai_server.play_audio_file(file_path, sample_rate=sample_rate)
            return True

        asyncio.create_task(
            open_xiaoai_server.play_audio_file(file_path, sample_rate=sample_rate)
        )
        return True

    async def stop_device_audio(self) -> None:
        """
        停止设备上的全部播放链路。
        aplay 不立即重启，由 Rust 侧 ensure_player_ready() 在首次
        发送音频数据时按需启动，避免空 buffer 导致 underrun。
        """
        await self.run_shell(
            "killall tts_play.sh miplayer 2>/dev/null; mphelper pause"
        )
        await open_xiaoai_server.stop_playing()

    async def wake_up(self, awake=True, silent=True):
        """
        （取消）唤醒小爱

        参数:
            awake: 是否唤醒
            silent: 是否静默唤醒
        """

        if awake:
            if silent:
                command = 'ubus call pnshelper event_notify \'{"src":1,"event":0}\''
            else:
                command = 'ubus call pnshelper event_notify \'{"src":0,"event":0}\''
        else:
            command = """
                ubus call pnshelper event_notify '{"src":3, "event":7}'
                sleep 0.1
                ubus call pnshelper event_notify '{"src":3, "event":8}'
            """
        res = await self.run_shell(command)
        return '"code": 0' in res.stdout

    async def show_led_feedback(
        self,
        pattern: str = "2",
        duration_seconds: float = 1.0,
    ) -> bool:
        """Show a short device LED pattern without entering XiaoAI wake state.

        The patched LX06 firmware ships ``/bin/show_led`` and its
        ``/bin/shut_led`` companion.  This uses those device-side commands
        directly instead of ``pnshelper event_notify``; the latter also starts
        the native XiaoAI listening state and can race Hermes' local VAD.
        Missing vendor commands are reported as ``False`` so the caller can
        retain its normal audio feedback path.
        """
        pattern = str(pattern).strip()
        if pattern not in self._LED_PATTERNS:
            raise ValueError(f"unsupported LED pattern: {pattern!r}")
        try:
            duration = float(duration_seconds)
        except (TypeError, ValueError) as exc:
            raise ValueError("duration_seconds must be a finite positive number") from exc
        if not math.isfinite(duration) or duration <= 0 or duration > 10:
            raise ValueError("duration_seconds must be a finite number in (0, 10]")

        # The delayed shut command is deliberately detached from the RPC
        # request.  The Bridge only waits for the show command to be accepted,
        # keeping wake-to-listen latency independent of the visual duration.
        delay = f"{duration:.3f}"
        command = (
            "if [ -x /bin/show_led ] && [ -x /bin/shut_led ]; then "
            f"/bin/show_led {pattern}; "
            f"(sleep {delay}; /bin/shut_led {pattern}) >/dev/null 2>&1 & "
            "printf '%s' led_feedback_accepted; "
            "else exit 127; fi"
        )
        res = await self.run_shell(command)
        return res.exit_code == 0 and "led_feedback_accepted" in res.stdout

    async def set_led_feedback(self, pattern: str = "2", enabled: bool = True) -> bool:
        """Turn the firmware LED pattern on or off without waking XiaoAI."""
        pattern = str(pattern).strip()
        if pattern not in self._LED_PATTERNS:
            raise ValueError(f"unsupported LED pattern: {pattern!r}")
        command = (
            "if [ -x /bin/show_led ] && [ -x /bin/shut_led ]; then "
            f"/bin/{'show_led' if enabled else 'shut_led'} {pattern}; "
            "printf '%s' led_feedback_accepted; "
            "else exit 127; fi"
        )
        res = await self.run_shell(command)
        return res.exit_code == 0 and "led_feedback_accepted" in res.stdout

    async def ask_xiaoai(self, text: str, silent=False):
        """
        把文字指令交给原来的小爱执行

        参数:
            text: 文字指令
            silent: 是否静默执行
        """

        res = await self.ask_xiaoai_result(text, silent=silent)
        try:
            payload = json.loads(res.stdout)
            return res.exit_code == 0 and isinstance(payload, dict) and payload.get("code") == 0
        except (ValueError, TypeError):
            return False

    async def ask_xiaoai_result(self, text: str, silent: bool = False) -> CommandResult:
        """提交同一受控指令并保留原始传输返回，供操作记录区分受理与未知。"""
        data = {"nlp": 1, "nlp_text": text}
        if not silent:
            data["tts"] = 1

        payload = json.dumps(data, ensure_ascii=False)
        command = f"ubus call mibrain ai_service {shlex.quote(payload)}"
        res = await self.run_shell(command)
        if res is None:
            return CommandResult("", "missing_transport_response", -1)
        return res

    async def abort_xiaoai(self):
        """
        中断原来小爱的运行

        注意：重启需要大约 1-2s 的时间，在此期间无法使用小爱音箱自带的 TTS 服务
        """
        # Stop current audio playback first, then restart xiaoai voice service
        res = await self.run_shell("/etc/init.d/mico_aivs_lab restart >/dev/null 2>&1")
        return res.exit_code == 0

    async def get_boot(self):
        """获取启动分区"""
        res = await self.run_shell("echo $(fw_env -g boot_part)")
        return res.stdout.strip()

    async def set_boot(self, boot_part: Literal["boot0", "boot1"]):
        """设置启动分区"""
        command = f"fw_env -s boot_part {boot_part} >/dev/null 2>&1 && echo $(fw_env -g boot_part)"
        res = await self.run_shell(command)
        return boot_part in res.stdout

    async def get_device(self):
        """获取设备型号、序列号信息"""
        res = await self.run_shell("echo $(micocfg_model) $(micocfg_sn)")
        info = res.stdout.strip().split(" ")
        return {
            "model": info[0] if len(info) > 0 else "unknown",
            "sn": info[1] if len(info) > 1 else "unknown",
        }

    async def get_mic(self):
        """获取麦克风状态"""
        res = await self.run_shell("[ ! -f /tmp/mipns/mute ] && echo on || echo off")
        status = "off"
        if "on" in res.stdout:
            status = "on"
        return status

    async def get_readonly_diagnostics(self):
        """读取设备安全状态；固定命令，不接受远端输入。"""
        device = await self.get_device()
        boot = await self.get_boot()
        mic = await self.get_mic()
        # All operations below are read-only.  Keep the command literal so
        # this endpoint cannot become a general-purpose shell transport.
        probe = await self.run_shell(
            "printf 'firmware='; "
            "if [ -r /etc/openwrt_release ]; then "
            "grep -E '^(DISTRIB_ID|DISTRIB_RELEASE|DISTRIB_REVISION)=' /etc/openwrt_release | tr '\\n' ';'; "
            "elif [ -r /etc/os-release ]; then "
            "grep -E '^(NAME|VERSION_ID|BUILD_ID)=' /etc/os-release | tr '\\n' ';'; "
            "else printf unknown; fi; "
            "printf '\\nled_show='; [ -x /bin/show_led ] && printf present || printf absent; "
            "printf '\\nled_shut='; [ -x /bin/shut_led ] && printf present || printf absent; "
            "printf '\\nclient='; pidof client >/dev/null 2>&1 && printf running || printf not-running; "
            "printf '\\nclient_hash='; "
            "for f in /data/client /usr/bin/client /usr/local/bin/client; do "
            "if [ -f \"$f\" ]; then sha256sum \"$f\" | cut -d' ' -f1; break; fi; "
            "done"
        )
        values = {}
        for line in probe.stdout.splitlines():
            if "=" in line:
                key, value = line.split("=", 1)
                values[key] = value[:512]
        return {
            "model": device.get("model", "unknown"),
            "boot_part": boot or "unknown",
            "mic": mic,
            "firmware": values.get("firmware", "unknown"),
            "led_scripts": {
                "show_led": values.get("led_show") == "present",
                "shut_led": values.get("led_shut") == "present",
            },
            "client": {
                "status": values.get("client", "unknown"),
                "binary_sha256": values.get("client_hash") or None,
            },
            "probe_exit_code": probe.exit_code,
        }

    async def set_mic(self, on=True):
        """打开/关闭麦克风"""
        if on:
            command = (
                'ubus -t1 -S call pnshelper event_notify \'{"src":3, "event":7}\' 2>&1'
            )
        else:
            command = (
                'ubus -t1 -S call pnshelper event_notify \'{"src":3, "event":8}\' 2>&1'
            )
        res = await self.run_shell(command)
        return '"code":0' in res.stdout

    async def run_shell(self, script: str, timeout=10000):
        """
        执行脚本

        参数:
            script: 脚本内容
            timeout: 超时时间（毫秒）
        """
        res = "unknown"
        try:
            res = await get_xiaoai().run_shell(script, timeout=timeout)
            data = json_decode(res)
            if data:
                return CommandResult(
                    data.get("stdout", ""),
                    data.get("stderr", ""),
                    data.get("exit_code", 0),
                )
        except Exception:
            return CommandResult("error", res, -1)
