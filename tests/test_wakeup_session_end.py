"""Hermes 混合会话结束边界的回归测试。"""

import asyncio
import types
import unittest
from unittest.mock import AsyncMock, Mock, patch


class WakeupSessionEndTest(unittest.IsolatedAsyncioTestCase):
    async def test_end_conversation_cleans_controller_task_playback_recording_kws_and_led(self):
        from core.wakeup_session import WakeupSessionManager

        manager = WakeupSessionManager()
        controller = Mock(is_active=Mock(return_value=True), is_playing=True)
        task = asyncio.create_task(asyncio.sleep(60))
        led_task = asyncio.create_task(asyncio.sleep(60))
        kws = Mock()
        manager._openai_controller = controller
        manager._openai_task = task
        manager._mixed_led_task = led_task

        with patch("core.wakeup_session.get_kws", return_value=kws), \
             patch.object(manager, "_stop_device_playback", new=AsyncMock()) as stop_playback, \
             patch.object(manager, "_hide_mixed_wakeup_feedback", new=AsyncMock()) as hide_led:
            result = await manager.end_conversation()

        self.assertEqual(
            {"ended": True, "active_before": True, "already_idle": False}, result
        )
        controller.stop.assert_called_once_with()
        self.assertTrue(task.cancelled())
        stop_playback.assert_awaited_once_with()
        hide_led.assert_awaited_once_with()
        kws.resume.assert_called_once_with()
        self.assertIsNone(manager._openai_controller)
        self.assertIsNone(manager._openai_task)

    async def test_end_conversation_is_idempotent_when_already_idle(self):
        from core.wakeup_session import WakeupSessionManager

        manager = WakeupSessionManager()
        with patch("core.wakeup_session.get_kws") as get_kws, \
             patch.object(manager, "_stop_device_playback", new=AsyncMock()) as stop_playback, \
             patch.object(manager, "_hide_mixed_wakeup_feedback", new=AsyncMock()) as hide_led:
            result = await manager.end_conversation()

        self.assertEqual(
            {"ended": False, "active_before": False, "already_idle": True}, result
        )
        get_kws.assert_not_called()
        stop_playback.assert_not_awaited()
        hide_led.assert_not_awaited()

    async def test_explicit_end_resumes_music_after_final_device_cleanup_once(self):
        import sys
        from core.wakeup_session import WakeupSessionManager
        native = sys.modules['open_xiaoai_server']
        manager = WakeupSessionManager()
        started = asyncio.Event()
        order = []
        async def start():
            started.set()
            await asyncio.Event().wait()
        async def stop_device():
            order.append('stop')
        async def resume():
            order.append('resume')
        controller = types.SimpleNamespace(start=start, stop=Mock(), is_active=lambda: True, yielded_playback=False)
        with patch('core.wakeup_session.get_kws', return_value=Mock()), \
             patch('core.ref.get_vad', return_value=None), \
             patch.object(native, 'start_recording', new=AsyncMock(), create=True), \
             patch.object(manager, '_hide_mixed_wakeup_feedback', new=AsyncMock()), \
             patch.object(manager, '_stop_device_playback', new=stop_device), \
             patch.object(manager, '_resume_music_after_conversation', new=resume):
            manager._openai_controller = controller
            manager._openai_task = asyncio.create_task(manager._run_mixed_conversation(controller))
            await started.wait()
            await manager.end_conversation()
        self.assertEqual(order, ['stop', 'resume'])


if __name__ == "__main__":
    unittest.main()
