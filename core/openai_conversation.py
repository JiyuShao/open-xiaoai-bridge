"""OpenAI-compatible continuous conversation controller."""

import asyncio
from collections import deque
import time
import uuid

from core.openai import OpenAIManager
from core.external_conversation import ExternalConversationController
from core.services.streaming_playback import OrderedPlaybackQueue
from core.utils.logger import logger


class OpenAIConversationController(ExternalConversationController):
    """Manages multi-turn conversation for OpenAI-compatible services."""

    CONFIG_PREFIX = "openai"
    BACKEND_NAME = "OpenAI"
    LOG_MODULE = "OpenAI Conv"
    WAKEUP_SOURCE = "openai"
    MANAGER = OpenAIManager

    def __init__(self):
        super().__init__()
        self._turn_tools = None
        self._turn_voice = None
        self._feedback_succeeded = False
        self._stream_queue = None
        self._streaming_played = False

    @property
    def exit_keywords(self):
        return list(dict.fromkeys(super().exit_keywords + ["拜拜","再见","没事了","不用了"]))

    def stop(self):
        # WakeupSessionManager normally cancels the owning conversation task;
        # cancel the sentence queue here as well for direct controller users.
        if self._stream_queue is not None:
            asyncio.create_task(self._stream_queue.cancel())
        super().stop()

    async def start(self):
        try:
            await super().start()
        finally:
            if self._turn_tools:
                await self._turn_tools.finish_feedback(False)
                from core.ref import get_app
                app = get_app()
                if app is not None:
                    app.conversation_tools.pop(self._turn_tools.session_key, None)

    async def _request_response(self, text):
        from core.ref import get_app
        from core.services.conversation_tools import ConversationTools
        app = get_app()
        if self._cfg("tools_enabled", False):
            if app is None:
                raise RuntimeError("受控工具需要 MainApp 审计服务")
            record_tools = getattr(app, "record_tools", None)
            if record_tools is None:
                ambient = getattr(app, "_ambient", None)
                record_tools = getattr(ambient, "tools", None)
            self._turn_tools = ConversationTools(
                app.native_bridge,
                self.backend._session_key,
                home=app.home_assistant,
                records=record_tools,
                music=app.music_service,
                user_text=getattr(self, "_current_user_text", text),
            )
            app.conversation_tools[self._turn_tools.session_key] = self._turn_tools
        else:
            self._turn_tools = None
        if self.backend._chat_streaming_enabled:
            spoken = []
            queued_at = deque()
            turn_id = uuid.uuid4().hex[:12]
            input_timings = getattr(self, "_turn_input_timings", {})
            started_at = input_timings.get("speech_captured", time.monotonic())
            input_stages = " ".join(
                f"{name}_ms={(input_timings[name] - started_at) * 1000:.0f}"
                for name in ("asr_start", "asr_end") if name in input_timings
            )
            if "listen_started" in input_timings:
                input_stages += (
                    f" capture_window_ms={(started_at - input_timings['listen_started']) * 1000:.0f}"
                )
            logger.info(f"turn={turn_id} stage=input_ready {input_stages}",
                        module="StreamPlayback")
            sentence_count = 0
            import open_xiaoai_server

            # Reuse the base controller token so a wake interruption can stop
            # the currently active sentence as well as canceling the queue.
            self._playback_token = open_xiaoai_server.begin_playback_session()
            self._feedback_succeeded = True

            async def consume(sentence):
                spoken.append(sentence)
                index, enqueued_at = queued_at.popleft()
                tts_at = time.monotonic()
                logger.info(
                    f"turn={turn_id} sentence={index} stage=tts_start "
                    f"token={self._playback_token} "
                    f"elapsed_ms={(tts_at - started_at) * 1000:.0f} "
                    f"queue_wait_ms={(tts_at - enqueued_at) * 1000:.0f}",
                    module="StreamPlayback",
                )
                try:
                    succeeded = await self.backend._play_response_with_tts(
                        sentence,
                        playback_token=self._playback_token,
                        voice_directive=self._turn_voice,
                    )
                finally:
                    logger.info(
                        f"turn={turn_id} sentence={index} stage=tts_return "
                        f"token={self._playback_token} "
                        f"elapsed_ms={(time.monotonic() - started_at) * 1000:.0f} "
                        f"duration_ms={(time.monotonic() - tts_at) * 1000:.0f}",
                        module="StreamPlayback",
                    )
                if succeeded is False:
                    self._feedback_succeeded = False

            async def on_sentence(sentence, directive=None):
                nonlocal sentence_count
                if directive is not None:
                    self._turn_voice = directive
                sentence_count += 1
                enqueued_at = time.monotonic()
                queued_at.append((sentence_count, enqueued_at))
                logger.info(
                    f"turn={turn_id} sentence={sentence_count} stage=queued "
                    f"elapsed_ms={(enqueued_at - started_at) * 1000:.0f}",
                    module="StreamPlayback",
                )
                await self._stream_queue.put(sentence)

            self._stream_queue = OrderedPlaybackQueue(consume)
            await self._stream_queue.start()
            request_at = time.monotonic()
            request_offset_ms = (request_at - started_at) * 1000

            def record_timings(timings):
                stages = " ".join(
                    f"{name}_ms={timings[name] * 1000:.0f}"
                    for name in ("first_byte", "first_event", "first_text", "first_sentence",
                                 "tool_completion", "fallback_duration", "finish")
                    if name in timings
                )
                logger.info(
                    f"turn={turn_id} stage=hermes_return "
                    f"request_offset_ms={request_offset_ms:.0f} "
                    f"outcome={timings.get('outcome', 'unknown')} {stages}",
                    module="StreamPlayback",
                )

            try:
                response, self._turn_voice = await self.backend.chat_turn_stream(
                    text,
                    None if self.backend._protocol == 'hermes_native' else self._turn_tools,
                    on_sentence=on_sentence,
                    on_timings=record_timings,
                )
                await self._stream_queue.finish()
                self._streaming_played = bool(spoken)
            except asyncio.CancelledError:
                await self._stream_queue.cancel()
                if self._playback_token is not None:
                    open_xiaoai_server.stop_tts_playback(self._playback_token)
                raise
            except Exception:
                await self._stream_queue.cancel()
                if self._playback_token is not None:
                    open_xiaoai_server.stop_tts_playback(self._playback_token)
                raise
            finally:
                logger.info(
                    f"turn={turn_id} stage=turn_end "
                    f"elapsed_ms={(time.monotonic() - started_at) * 1000:.0f} "
                    f"sentences={len(spoken)}",
                    module="StreamPlayback",
                )
                self._stream_queue = None
                self._playback_token = None
            self._feedback_succeeded = self._feedback_succeeded and bool(spoken)
        else:
            response, self._turn_voice = await self.backend.chat_turn(
                text, None if self.backend._protocol == 'hermes_native' else self._turn_tools)
        if response and self._turn_tools and self.backend._protocol == 'hermes_native':
            response = self._turn_tools.feedback(response)
        if not response and self._turn_tools:
            await self._turn_tools.finish_feedback(False)
        return response

    async def _play_tts(self, text):
        if self._streaming_played:
            # The queue already consumed each sentence in order while Hermes
            # was generating.  Do not speak the final aggregate a second time.
            self._streaming_played = False
            return
        import open_xiaoai_server
        self._playback_token = open_xiaoai_server.begin_playback_session()
        try:
            self._feedback_succeeded = False
            succeeded = await self.backend._play_response_with_tts(text, playback_token=self._playback_token,
                                                                  voice_directive=self._turn_voice)
            self._feedback_succeeded = succeeded is not False and self.active
        finally:
            self._playback_token = None

    async def _finish_turn_feedback(self) -> bool:
        if self._turn_tools:
            if self._feedback_succeeded and self._turn_tools.has_deferred_playback:
                # 音乐提交前恢复采音；提交后绝不再插入录音/提示动作。
                # 在等待设备回执前标记交接，取消后也不能干扰可能已开始的音乐。
                await self._start_recording()
                self.yielded_playback = True
            try:
                handed_off = await self._turn_tools.finish_feedback(self._feedback_succeeded)
                self.yielded_playback = handed_off
                return handed_off
            finally:
                from core.ref import get_app
                app = get_app()
                if app is not None:
                    app.conversation_tools.pop(self._turn_tools.session_key, None)
        return False
