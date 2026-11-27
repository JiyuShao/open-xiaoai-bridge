"""Device LED feedback uses a fixed firmware command and never native wake."""

import asyncio
import json
import types
import unittest
import importlib
import sys
from unittest import mock


class SpeakerLedFeedbackTest(unittest.IsolatedAsyncioTestCase):
    def tearDown(self):
        # The production module holds the imported Rust extension as a module
        # global. Remove this test's stub so later integration tests can load
        # their own runtime replacement.
        for name in list(sys.modules):
            if name.startswith("core."):
                sys.modules.pop(name, None)
        core = sys.modules.get("core")
        if core is not None:
            for name in list(core.__dict__):
                if name.startswith("services") or name in {"app", "xiaoai"}:
                    core.__dict__.pop(name, None)

    async def test_uses_vendor_led_scripts_and_detaches_shutdown(self):
        transport = mock.AsyncMock(return_value=json.dumps({
            "stdout": "led_feedback_accepted",
            "stderr": "",
            "exit_code": 0,
        }))
        fake_xiaoai = types.SimpleNamespace(run_shell=transport)
        with mock.patch.dict(sys.modules, {"open_xiaoai_server": types.SimpleNamespace()}):
            module = importlib.import_module("core.services.speaker")
            with mock.patch.object(module, "get_xiaoai", return_value=fake_xiaoai):
                speaker = module.SpeakerManager()
                self.assertTrue(await speaker.show_led_feedback(pattern="2", duration_seconds=1.25))

        command = transport.await_args.args[0]
        timeout = transport.await_args.kwargs["timeout"]
        self.assertIn("[ -x /bin/show_led ]", command)
        self.assertIn("/bin/show_led 2", command)
        self.assertIn("/bin/shut_led 2", command)
        self.assertIn("sleep 1.250", command)
        self.assertNotIn("pnshelper event_notify", command)
        self.assertEqual(timeout, 10000)

    async def test_rejects_untrusted_pattern_and_duration(self):
        with mock.patch.dict(sys.modules, {"open_xiaoai_server": types.SimpleNamespace()}):
            module = importlib.import_module("core.services.speaker")
            speaker = module.SpeakerManager()
            with self.assertRaises(ValueError):
                await speaker.show_led_feedback(pattern="2; reboot")
            with self.assertRaises(ValueError):
                await speaker.show_led_feedback(duration_seconds=0)
            with self.assertRaises(ValueError):
                await speaker.show_led_feedback(duration_seconds=11)

    async def test_set_led_feedback_has_no_delayed_shutdown(self):
        transport = mock.AsyncMock(return_value=json.dumps({
            "stdout": "led_feedback_accepted",
            "stderr": "",
            "exit_code": 0,
        }))
        fake_xiaoai = types.SimpleNamespace(run_shell=transport)
        with mock.patch.dict(sys.modules, {"open_xiaoai_server": types.SimpleNamespace()}):
            module = importlib.import_module("core.services.speaker")
            with mock.patch.object(module, "get_xiaoai", return_value=fake_xiaoai):
                speaker = module.SpeakerManager()
                self.assertTrue(await speaker.set_led_feedback(pattern="2", enabled=True))
                self.assertTrue(await speaker.set_led_feedback(pattern="2", enabled=False))

        on_command = transport.await_args_list[0].args[0]
        off_command = transport.await_args_list[1].args[0]
        self.assertIn("/bin/show_led 2", on_command)
        self.assertIn("/bin/shut_led 2", off_command)
        self.assertNotIn("sleep ", on_command)
        self.assertNotIn("pnshelper event_notify", on_command + off_command)

    async def test_mixed_session_refreshes_led_after_firmware_overrides_it(self):
        module = importlib.import_module("core.wakeup_session")

        class Config:
            def get_app_config(self, key, default=None):
                if key == "wakeup.feedback":
                    return {"led": True, "pattern": "2", "refresh_seconds": 0.2}
                return default

        manager = module.WakeupSessionManager.__new__(module.WakeupSessionManager)
        manager.config = Config()
        manager._mixed_led_task = None
        speaker = types.SimpleNamespace(set_led_feedback=mock.AsyncMock(return_value=True))
        with mock.patch.object(module, "get_speaker", return_value=speaker):
            await manager._show_mixed_wakeup_feedback()
            await asyncio.sleep(0.45)
            await manager._hide_mixed_wakeup_feedback()

        self.assertGreaterEqual(speaker.set_led_feedback.await_count, 3)
        self.assertFalse(manager._mixed_led_task)
        self.assertEqual(
            speaker.set_led_feedback.await_args_list[-1].kwargs,
            {"pattern": "2", "enabled": False},
        )
