"""设备安全诊断只能使用固定的只读探针。"""

import unittest

from core.services.speaker import CommandResult, SpeakerManager


class ReadonlySpeaker(SpeakerManager):
    def __init__(self):
        super().__init__()
        self.commands = []

    async def get_device(self):
        return {"model": "LX06", "sn": "must-not-be-returned"}

    async def get_boot(self):
        return "boot0"

    async def get_mic(self):
        return "on"

    async def run_shell(self, script, timeout=10000):
        self.commands.append(script)
        return CommandResult(
            "firmware=VERSION_ID=1.94.13;\n"
            "led_show=present\n"
            "led_shut=present\n"
            "client=running\n"
            "client_hash=abc123\n",
            "",
            0,
        )


class DeviceReadonlyTest(unittest.IsolatedAsyncioTestCase):
    async def test_diagnostics_return_safe_summary_and_no_write_command(self):
        speaker = ReadonlySpeaker()

        result = await speaker.get_readonly_diagnostics()

        self.assertEqual(result["model"], "LX06")
        self.assertEqual(result["boot_part"], "boot0")
        self.assertEqual(result["mic"], "on")
        self.assertEqual(result["client"]["status"], "running")
        self.assertEqual(result["client"]["binary_sha256"], "abc123")
        self.assertNotIn("sn", result)
        self.assertNotIn("set_boot", speaker.commands[0])
        self.assertNotIn("reboot", speaker.commands[0])
        self.assertNotIn("fw_env -s", speaker.commands[0])

    async def test_media_status_requires_observed_protocol_not_cached_state(self):
        from unittest.mock import AsyncMock
        speaker = ReadonlySpeaker()
        for payload, expected in [
            ('{"code":0,"info":"{\\"status\\":\\"pause\\",\\"volume\\":6}"}', 'paused'),
            ('{"code":0,"data":{"status":"playing"}}', 'playing'),
            ('{"code":0,"status":17}', 'unknown'),
            ('not-json', 'unknown'),
        ]:
            speaker.run_shell = AsyncMock(return_value=CommandResult(payload, '', 0))
            result = await speaker.get_media_status()
            self.assertEqual(result['status'], expected)

    async def test_url_is_one_shell_argument_even_with_quotes(self):
        import json
        import shlex
        from unittest.mock import AsyncMock
        speaker = ReadonlySpeaker()
        speaker.run_shell = AsyncMock(return_value=CommandResult('{"code":0}', '', 0))
        url = "https://example.test/a'$(false).mp3"
        await speaker.play(url=url, blocking=False)
        args = shlex.split(speaker.run_shell.call_args.args[0])
        self.assertEqual(args[:4], ['ubus', 'call', 'mediaplayer', 'player_play_url'])
        self.assertEqual(json.loads(args[4])['url'], url)


if __name__ == "__main__":
    unittest.main()
