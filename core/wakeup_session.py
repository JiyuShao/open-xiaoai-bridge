import asyncio

from core.ref import (
    get_app,
    get_kws,
    get_speaker,
    get_xiaozhi,
)
from core.services.protocols.typing import AbortReason
from core.services.audio.barge_in import resolve_barge_in_capability
from core.utils.config import ConfigManager
from core.utils.logger import logger


class WakeupSessionManager:
    """Dispatches wakeup events to XiaoZhi or external backend controllers."""

    def __init__(self):
        self.config = ConfigManager.instance()
        self._openclaw_controller = None
        self._openclaw_task: asyncio.Task | None = None
        self._openai_controller = None
        self._openai_task: asyncio.Task | None = None
        self._qwenpaw_controller = None
        self._qwenpaw_task: asyncio.Task | None = None
        self._mixed_transition = asyncio.Lock()
        self._xiaozhi_future: asyncio.Future | None = None
        self._mixed_led_task: asyncio.Task | None = None
        self._defer_music_resume = False

    def _get_loop(self):
        app = get_app()
        if app:
            return app.loop
        from core.xiaoai import XiaoAI
        return XiaoAI.async_loop

    async def _suspend_music_for_conversation(self):
        app = get_app()
        music = getattr(app, "music_service", None) if app else None
        if music is None:
            return
        try:
            await music.suspend_for_conversation()
        except Exception as exc:
            logger.debug(f"[Wakeup] Music pause handoff unavailable: {type(exc).__name__}")

    async def _resume_music_after_conversation(self):
        app = get_app()
        music = getattr(app, "music_service", None) if app else None
        if music is None:
            return
        try:
            await music.resume_after_conversation()
        except Exception as exc:
            logger.debug(f"[Wakeup] Music resume handoff unavailable: {type(exc).__name__}")

    async def _stop_device_playback(self):
        """Stop all audio playback on the device and restart recording.

        - killall tts_play.sh miplayer: stop blocking TTS (tts_play.sh + child miplayer)
        - mphelper pause: stop non-blocking TTS (mibrain text_to_speech via mediaplayer)
        - stop_playing: kill aplay (our PCM channel)
        - start_playing / start_recording: restart audio streams
        """
        speaker = get_speaker()
        if speaker:
            await speaker.stop_device_audio()
            import open_xiaoai_server
            await open_xiaoai_server.start_recording()
            return

        import open_xiaoai_server
        await open_xiaoai_server.stop_playing()
        await open_xiaoai_server.start_recording()

    def on_interrupt(self):
        logger.info("[Wakeup] XiaoAI wakeup — interrupting active sessions")

        loop = self._get_loop()

        # Stop XiaoZhi wakeup session (cancels futures + aborts server audio)
        if self._xiaozhi_future and not self._xiaozhi_future.done():
            self._xiaozhi_future.cancel()
        self._xiaozhi_future = None
        xiaozhi = get_xiaozhi()
        if xiaozhi:
            xiaozhi.stop_wakeup_session()

        # Stop external backend conversations (cancels VAD + stops TTS stream + kills aplay)
        if self._openclaw_controller and self._openclaw_controller.is_active():
            self._openclaw_controller.stop()
        if self._openclaw_task and not self._openclaw_task.done():
            loop.call_soon_threadsafe(self._openclaw_task.cancel)
        if self._openai_controller and self._openai_controller.is_active():
            self._openai_controller.stop()
        if self._openai_task and not self._openai_task.done():
            loop.call_soon_threadsafe(self._openai_task.cancel)
        if self._qwenpaw_controller and self._qwenpaw_controller.is_active():
            self._qwenpaw_controller.stop()
        if self._qwenpaw_task and not self._qwenpaw_task.done():
            loop.call_soon_threadsafe(self._qwenpaw_task.cancel)

        asyncio.run_coroutine_threadsafe(self._stop_device_playback(), loop)

        from core.xiaoai import XiaoAI
        XiaoAI.stop_conversation()

    def on_wakeup(self):
        logger.info("[Wakeup] Wakeup session started")
        xiaozhi = get_xiaozhi()
        if xiaozhi:
            xiaozhi._is_first_round = True
            future = asyncio.run_coroutine_threadsafe(
                xiaozhi.start_wakeup_session(), self._get_loop()
            )
            self._xiaozhi_future = future

            def _clear_future(done_future):
                if self._xiaozhi_future is done_future:
                    self._xiaozhi_future = None

            future.add_done_callback(_clear_future)

    def on_speech(self, speech_buffer: bytes):
        """Called by VAD when speech is detected."""
        pass

    def on_silence(self):
        """Called by VAD when silence is detected."""
        pass

    def consume_xiaoai_asr_result(
        self,
        dialog_id: str,
        text: str,
        is_final,
        is_vad_begin,
    ) -> bool:
        """Route XiaoAI native ASR results to the active external backend controller."""
        for controller in (
            self._openclaw_controller,
            self._openai_controller,
            self._qwenpaw_controller,
        ):
            if controller and controller.is_active():
                return controller.consume_xiaoai_recognize_result(
                    dialog_id=dialog_id,
                    text=text,
                    is_final=is_final,
                    is_vad_begin=is_vad_begin,
                )
        return False

    async def wakeup_mixed(self, text, source, native_wake) -> bool:
        """只串行短暂的路由切换；对话任务仍由本管理器持有。"""
        routes = self.config.get_app_config("wakeup.routes", {})
        if source != "kws" or text not in routes:
            return False
        async with self._mixed_transition:
            if self._openai_task and not self._openai_task.done():
                capability = resolve_barge_in_capability(self.config.get_app_config())
                controller = self._openai_controller
                if routes[text] == "openai":
                    return False
                if controller.is_playing:
                    if not capability.allowed:
                        return False
                elif not controller.is_listening:
                    return False
            await self._stop_mixed_conversation()
            if routes[text] == "native":
                return await native_wake.wakeup(get_speaker(), text, source)
            await self._suspend_music_for_conversation()
            await self.reset_all_sessions()
            await self._show_mixed_wakeup_feedback()
            from core.openai import OpenAIManager
            from core.openai_conversation import OpenAIConversationController
            OpenAIManager.set_session_key(self.config.get_app_config("openai.session_key"))
            controller = OpenAIConversationController()
            controller.keep_kws_while_listening = True
            self._openai_controller = controller
            self._openai_task = asyncio.create_task(self._run_mixed_conversation(controller))
            return True

    async def _show_mixed_wakeup_feedback(self) -> None:
        """Keep Hermes' device-side LED cue on for the active conversation.

        LX06 firmware can replace a custom LED pattern with a short volume
        indicator when a hardware volume key is pressed.  Reapply the
        allowlisted pattern during the session so that the conversation cue
        returns without entering the native XiaoAI wake state.
        """
        feedback = self.config.get_app_config("wakeup.feedback", {})
        if not isinstance(feedback, dict) or not feedback.get("led", False):
            return
        speaker = get_speaker()
        set_led = getattr(speaker, "set_led_feedback", None)
        if speaker is None or set_led is None:
            logger.debug("[Wakeup] Hermes LED feedback unavailable")
            return
        try:
            accepted = await set_led(
                pattern=feedback.get("pattern", "2"),
                enabled=True,
            )
            if not accepted:
                logger.debug("[Wakeup] Hermes LED feedback not accepted by device")
                return
            old_task = self._mixed_led_task
            if old_task and not old_task.done():
                old_task.cancel()
            try:
                refresh = max(0.2, float(feedback.get("refresh_seconds", 0.8)))
            except (TypeError, ValueError):
                refresh = 0.8
            self._mixed_led_task = asyncio.create_task(
                self._refresh_mixed_wakeup_feedback(speaker, feedback, refresh)
            )
        except Exception as exc:
            # LED feedback is advisory; a missing vendor command must not
            # prevent the Hermes conversation from starting.
            logger.debug(
                f"[Wakeup] Hermes LED feedback failed: {type(exc).__name__}"
            )

    async def _refresh_mixed_wakeup_feedback(self, speaker, feedback, refresh: float) -> None:
        """Reapply the LED cue after firmware UI actions replace it."""
        try:
            while True:
                await asyncio.sleep(refresh)
                await speaker.set_led_feedback(
                    pattern=feedback.get("pattern", "2"),
                    enabled=True,
                )
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.debug(
                f"[Wakeup] Hermes LED refresh failed: {type(exc).__name__}"
            )

    async def _hide_mixed_wakeup_feedback(self) -> None:
        """Turn off the Hermes LED cue after the conversation ends."""
        refresh_task = self._mixed_led_task
        self._mixed_led_task = None
        if refresh_task and not refresh_task.done():
            refresh_task.cancel()
            try:
                await refresh_task
            except asyncio.CancelledError:
                pass
        feedback = self.config.get_app_config("wakeup.feedback", {})
        if not isinstance(feedback, dict) or not feedback.get("led", False):
            return
        speaker = get_speaker()
        set_led = getattr(speaker, "set_led_feedback", None)
        if speaker is None or set_led is None:
            return
        try:
            await set_led(pattern=feedback.get("pattern", "2"), enabled=False)
        except Exception as exc:
            logger.debug(
                f"[Wakeup] Hermes LED feedback cleanup failed: {type(exc).__name__}"
            )

    async def _run_mixed_conversation(self, controller):
        kws = get_kws()
        if kws:
            kws.pause()
        try:
            await controller.start()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.error(f"[Wakeup] 混合会话失败: {type(exc).__name__}")
        finally:
            await self._hide_mixed_wakeup_feedback()
            controller.stop()
            from core.ref import get_vad
            vad = get_vad()
            if vad:
                vad.pause()
            # 包括在提示音/TTS 关麦期间取消的情况。
            import open_xiaoai_server
            try:
                if not controller.yielded_playback:
                    await open_xiaoai_server.start_recording()
            except Exception as exc:
                logger.warning(f"[Wakeup] 恢复录音失败: {type(exc).__name__}")
            finally:
                if not self._defer_music_resume:
                    await self._resume_music_after_conversation()
                if self._openai_controller is controller:
                    self._openai_controller = None
                    self._openai_task = None
                if kws:
                    kws.resume()

    async def _stop_mixed_conversation(self):
        task = self._openai_task
        if task and not task.done():
            self._openai_controller.stop()
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        self._openai_controller = None
        self._openai_task = None

    async def interrupt_mixed(self):
        """原厂唤醒事件的中断入口，不替原厂重新发送一次唤醒。"""
        async with self._mixed_transition:
            if not self._openai_task or self._openai_task.done():
                return
            await self._stop_mixed_conversation()
            await self._stop_device_playback()

    async def end_conversation(self) -> dict[str, bool]:
        """Explicitly end Hermes mixed mode and clean every owned resource."""
        async with self._mixed_transition:
            controller = self._openai_controller
            task = self._openai_task
            active_before = bool(
                (controller and controller.is_active())
                or (task and not task.done())
            )
            if not active_before:
                return {"ended": False, "active_before": False, "already_idle": True}

            self._defer_music_resume = True
            try:
                if controller and controller.is_active():
                    controller.stop()
                if task and not task.done() and task is not asyncio.current_task():
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)

                # The runner normally performs these actions in finally; repeat
                # them here for a task cancelled before its runner started or for
                # playback handed off to a device.
                await self._hide_mixed_wakeup_feedback()
                await self._stop_device_playback()
                await self._resume_music_after_conversation()
                kws = get_kws()
                if kws:
                    kws.resume()
                self._openai_controller = None
                self._openai_task = None
                return {"ended": True, "active_before": True, "already_idle": False}
            finally:
                self._defer_music_resume = False

    async def wakeup(self, text, source):
        before_wakeup = self.config.get_app_config("wakeup.before_wakeup")
        kws = get_kws()
        logger.debug(f"[Wakeup] Received wakeup request from {source}: {text}")

        # Reset session_key to config default before each wakeup,
        # so paths that don't call set_openclaw_session_key() always use the default.
        from core.openclaw import OpenClawManager
        default_session_key = self.config.get_app_config("openclaw", {}).get(
            "session_key", "agent:main:open-xiaoai-bridge"
        )
        OpenClawManager._session_key = default_session_key
        from core.openai import OpenAIManager
        default_openai_session_key = self.config.get_app_config(
            "openai", {}
        ).get("session_key", "agent:default:open-xiaoai-bridge")
        OpenAIManager._session_key = default_openai_session_key
        from core.qwenpaw import QwenPawManager
        default_qwenpaw_session_key = self.config.get_app_config(
            "qwenpaw", {}
        ).get("session_key", "agent:default:open-xiaoai-bridge")
        QwenPawManager._session_key = default_qwenpaw_session_key

        if kws:
            kws.pause()
        should_wakeup = await before_wakeup(
            get_speaker(),
            text,
            source,
            get_app(),
        )
        if kws:
            kws.resume()
        logger.info(f"[Wakeup] before_wakeup returned: {should_wakeup}")
        if should_wakeup is not None:
            await self.reset_all_sessions()

        if should_wakeup == "openclaw":
            await self._start_openclaw_conversation()
        elif should_wakeup == "openai":
            await self._start_openai_conversation()
        elif should_wakeup == "qwenpaw":
            await self._start_qwenpaw_conversation()
        elif should_wakeup == "xiaozhi":
            self.on_wakeup()

    async def _start_openclaw_conversation(self):
        """Start an OpenClaw continuous conversation session.

        This runs independently of the XiaoZhi session state machine.
        KWS is paused during the conversation and resumed when done.
        """
        from core.openclaw_conversation import OpenClawConversationController

        kws = get_kws()
        if kws:
            kws.pause()
        try:
            self._openclaw_controller = OpenClawConversationController()
            self._openclaw_task = asyncio.create_task(self._openclaw_controller.start())
            await self._openclaw_task
        except asyncio.CancelledError:
            pass  # interrupted cleanly by on_interrupt
        except Exception as exc:
            logger.error(
                f"[Wakeup] OpenClaw conversation failed: {type(exc).__name__}: {exc}",
                module="Wakeup",
            )
        finally:
            self._openclaw_controller = None
            self._openclaw_task = None
            if kws:
                kws.resume()

    async def _start_openai_conversation(self):
        """Start an OpenAI-compatible continuous conversation session."""
        from core.openai_conversation import OpenAIConversationController

        kws = get_kws()
        if kws:
            kws.pause()
        try:
            self._openai_controller = OpenAIConversationController()
            self._openai_task = asyncio.create_task(self._openai_controller.start())
            await self._openai_task
        except asyncio.CancelledError:
            pass
        except Exception as exc:
            logger.error(
                f"[Wakeup] OpenAI conversation failed: {type(exc).__name__}: {exc}",
                module="Wakeup",
            )
        finally:
            self._openai_controller = None
            self._openai_task = None
            if kws:
                kws.resume()

    async def _start_qwenpaw_conversation(self):
        """Start a QwenPaw continuous conversation session."""
        from core.qwenpaw_conversation import QwenPawConversationController

        kws = get_kws()
        if kws:
            kws.pause()
        try:
            self._qwenpaw_controller = QwenPawConversationController()
            self._qwenpaw_task = asyncio.create_task(self._qwenpaw_controller.start())
            await self._qwenpaw_task
        except asyncio.CancelledError:
            pass
        except Exception as exc:
            logger.error(
                f"[Wakeup] QwenPaw conversation failed: {type(exc).__name__}: {exc}",
                module="Wakeup",
            )
        finally:
            self._qwenpaw_controller = None
            self._qwenpaw_task = None
            if kws:
                kws.resume()

    async def reset_all_sessions(self):
        """Reset all active sessions before starting a new one.

        Stops XiaoAI continuous conversation, interrupts any active XiaoZhi
        session, and stops any external backend continuous conversation.
        """
        from core.xiaoai import XiaoAI
        from core.ref import get_xiaozhi

        # Stop XiaoAI continuous conversation
        XiaoAI.stop_conversation()

        # Interrupt active XiaoZhi session
        xiaozhi = get_xiaozhi()
        if xiaozhi and xiaozhi.is_connected():
            try:
                await xiaozhi.send_abort_speaking(AbortReason.ABORT)
            except Exception:
                pass

        # Stop OpenClaw continuous conversation (also stops its TTS stream)
        if self._openclaw_controller and self._openclaw_controller.is_active():
            self._openclaw_controller.stop()
        if self._openai_controller and self._openai_controller.is_active():
            self._openai_controller.stop()
        if self._qwenpaw_controller and self._qwenpaw_controller.is_active():
            self._qwenpaw_controller.stop()

        # Stop all audio playback on the device
        await self._stop_device_playback()

        logger.debug("[Wakeup] All sessions reset")


EventManager = WakeupSessionManager()
