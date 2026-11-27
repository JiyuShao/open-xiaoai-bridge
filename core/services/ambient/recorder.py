"""独立音频消费者及可恢复本地 ASR 队列，不控制麦克风或播放器。"""

import asyncio
from collections import deque
from datetime import timedelta
import inspect
import hashlib
import queue
import threading
import uuid

from core.services.ambient.store import SHANGHAI, day_of, instant
from core.utils.logger import logger


class Segmenter:
    """逐帧 VAD 分段；静音只保存前后文，跨日或缺口主动截断。"""

    def __init__(self, store, vad, *, pre_frames=10, silence_frames=16, max_frames=1500):
        self.store, self.vad = store, vad
        self.pre = deque(maxlen=pre_frames)
        self.silence_frames, self.max_frames = silence_frames, max_frames
        self.frames = []
        self.silent = 0
        self.last_end = None
        self.pending = bytearray()
        self.pending_at = None

    def flush(self):
        if self.frames:
            self.store.add_segment(b''.join(frame for _, frame in self.frames), self.frames[0][0])
        self.frames = []
        self.silent = 0
        self.pre.clear()

    def discontinuity(self, start, end, reason='audio_interrupted'):
        self.flush()
        self.pending.clear()
        self.pending_at = None
        self.store.gap(start, end, reason)
        if hasattr(self.vad, 'reset'):
            self.vad.reset()

    def feed(self, pcm, observed_at):
        at = instant(observed_at)
        if len(pcm) % 2:
            raise ValueError('invalid_pcm_frame')
        if self.last_end and at > self.last_end + timedelta(seconds=2):
            self.discontinuity(self.last_end, at)
        if not self.pending:
            self.pending_at = at
        self.pending.extend(pcm)
        while len(self.pending) >= 1024:
            frame = bytes(self.pending[:1024]); del self.pending[:1024]
            frame_at = self.pending_at
            self.pending_at += timedelta(seconds=0.032)
            if self.frames and day_of(self.frames[0][0]) != day_of(frame_at):
                self.flush()
            elif self.pre and day_of(self.pre[0][0]) != day_of(frame_at):
                self.pre.clear()
            speech = bool(self.vad(frame))
            if speech:
                if not self.frames:
                    self.frames = list(self.pre)
                    self.pre.clear()
                self.frames.append((frame_at, frame)); self.silent = 0
            elif self.frames:
                self.frames.append((frame_at, frame)); self.silent += 1
            else:
                self.pre.append((frame_at, frame))
            if self.frames and (self.silent >= self.silence_frames or len(self.frames) >= self.max_frames):
                self.flush()
        self.last_end = at + timedelta(seconds=len(pcm) / 32000)


class LocalVAD:
    """拥有独立 Silero 状态，不借用或暂停对话的 VAD。"""

    def __init__(self):
        from core.services.audio.vad.silero import SileroDetector
        self.detector = SileroDetector()

    def __call__(self, pcm):
        return self.detector.vad(pcm, 16000) >= 0.5

    def reset(self):
        self.detector.model.reset_states()


class AmbientRecorder:
    """输入回调只投递有界队列；落盘/VAD 在专用消费者线程运行。"""

    def __init__(self, store, vad, *, queue_size=256):
        self.id = uuid.uuid4()
        self.store = store
        self.segmenter = Segmenter(store, vad)
        self.queue = queue.Queue(maxsize=queue_size)
        self.stopping = threading.Event()
        self.thread = None
        self._lost = None
        self._lost_lock = threading.Lock()
        self.failed = None
        self._checkpoint = None
        self._capture_day = None
        self._gap_cursor = None
        self.started_at = None

    def input(self, pcm):
        if self.stopping.is_set() or not pcm:
            return
        at = instant(self.store.clock())
        try:
            self.queue.put_nowait((at, bytes(pcm)))
        except queue.Full:
            with self._lost_lock:
                self._lost = self._lost or at

    def start(self, stream):
        if self.thread:
            raise ValueError('recorder_already_started')
        self.stream = stream
        self.thread = threading.Thread(target=self._consume, name='ambient-recorder', daemon=True)
        marker = self.store._json(self.store.path('capture.json'))
        if marker:
            lost_from = marker.get('uncommitted_at') or marker['at']
            if instant(lost_from) < instant(self.store.clock()):
                self.store.gap(lost_from, self.store.clock(), 'capture_restarted')
        self.started_at = instant(self.store.clock())
        if marker is None:
            local = self.started_at.astimezone(SHANGHAI)
            midnight = local.replace(hour=0, minute=0, second=0, microsecond=0)
            if midnight < local:
                self.store.gap(midnight, self.started_at, 'capture_not_started')
        self.store._write_json(self.store.path('capture.json'), {'at': self.started_at.isoformat()})
        stream.register_reader(self)
        try:
            self.thread.start()
        except BaseException:
            stream.unregister_reader(self)
            self.thread = None
            raise

    def _consume(self):
        try:
            while not self.stopping.is_set() or not self.queue.empty():
                try:
                    at, pcm = self.queue.get(timeout=0.1)
                except queue.Empty:
                    now = instant(self.store.clock())
                    last = self.segmenter.last_end or self.started_at
                    cursor = self._gap_cursor or last
                    if (now-last).total_seconds() > 2 and (now-cursor).total_seconds() >= 5:
                        self.segmenter.flush()
                        self.store.gap(cursor, now, 'audio_interrupted')
                        self._gap_cursor = now
                    continue
                with self._lost_lock:
                    # 已排队的旧帧不能越过尚未消费的实际缺口。
                    if self._lost is not None and at >= self._lost:
                        self.segmenter.discontinuity(self._lost, at, 'consumer_overflow')
                        self._lost = None
                day = day_of(at)
                if self._capture_day != day:
                    if not self.store.path('days', day, 'report.job.json').exists():
                        self.store.save_job(day, {'state': 'pending', 'attempts': 0, 'next_attempt': 0})
                    self._capture_day = day
                self.segmenter.feed(pcm, at)
                self._gap_cursor = None
                if self._checkpoint is None or (at - self._checkpoint).total_seconds() >= 1:
                    self.store._write_json(self.store.path('capture.json'), {
                        'at': min(self.segmenter.last_end, instant(self.store.clock())).isoformat(),
                        'uncommitted_at': self.segmenter.frames[0][0].isoformat() if self.segmenter.frames else None})
                    self._checkpoint = at
            self.segmenter.flush()
            if self.segmenter.last_end:
                self.store._write_json(self.store.path('capture.json'), {'at': min(self.segmenter.last_end, instant(self.store.clock())).isoformat()})
            if self._lost:
                self.store.gap(self._lost, self.store.clock(), 'consumer_overflow')
        except Exception as exc:
            self.failed = type(exc).__name__
            logger.error(f'记录消费者失败: {self.failed}', module='Ambient')
            try:
                at = self.segmenter.last_end or instant(self.store.clock())
                self.store.gap(at, self.store.clock(), 'consumer_failed')
            except Exception:
                pass

    def stop(self):
        self.stream.unregister_reader(self)
        self.stopping.set()
        if self.thread:
            self.thread.join(timeout=10)
            if self.thread.is_alive():
                raise RuntimeError('ambient_consumer_stop_timeout')


class ASRWorker:
    """先有音频和 pending 记录再识别；失败、超时和进程中断均可恢复。"""

    def __init__(self, store, recognize, *, timeout=120):
        self.store, self.recognize = store, recognize
        self.timeout = timeout
        self.lock = asyncio.Lock()
        self.recovered = False
        self._inflight = None

    async def _recognize(self, pcm):
        if inspect.iscoroutinefunction(self.recognize):
            return await self.recognize(pcm)
        return await asyncio.to_thread(self.recognize, pcm)

    def _next(self, now):
        if not self.recovered:
            for day in self.store.days():
                for row in self.store.rows(day):
                    if row['state'] == 'processing':
                        self.store.update(day, row['id'], state='pending', error='process_restarted')
            self.recovered = True
        for day in self.store.days():
            for row in self.store.rows(day):
                if row['state'] in ('pending', 'failed') and row['next_attempt'] <= now:
                    return day, row
        return None

    async def tick(self):
        async with self.lock:
            # 线程超时后等待其真正退出，避免无限启动不可取消的识别线程。
            if self._inflight is not None:
                if not self._inflight.done():
                    return False
                try:
                    self._inflight.result()
                except (Exception, asyncio.CancelledError):
                    pass
                self._inflight = None
            now = instant(self.store.clock()).timestamp()
            selected = await asyncio.to_thread(self._next, now)
            if selected is None:
                return False
            day, row = selected
            identity, attempts = row['id'], row['attempts'] + 1
            await asyncio.to_thread(self.store.update, day, identity, state='processing', attempts=attempts)
            try:
                pcm = await asyncio.to_thread(self.store.audio, day, identity)
                task = asyncio.create_task(self._recognize(pcm))
                self._inflight = task
                result = await asyncio.wait_for(asyncio.shield(task), timeout=self.timeout)
                self._inflight = None
                if isinstance(result, str): result = {'text': result}
                if not isinstance(result, dict) or not isinstance(result.get('text'), str) or not isinstance(result.get('raw_text', result['text']), str):
                    raise ValueError('invalid_asr_result')
                speaker = 'unknown'
                if isinstance(result.get('speaker_key'), str):
                    # 不保存声纹；同日同聚类键得到稳定机器标签，重启不复用编号。
                    speaker = 'speaker-' + hashlib.sha256((day + result['speaker_key']).encode()).hexdigest()[:8]
                await asyncio.to_thread(self.store.update, day, identity, state='completed', text=result['text'][:20000],
                                        raw_asr=result.get('raw_text', result['text'])[:20000],
                                        speaker=speaker, uncertain=bool(result.get('uncertain', True)), error=None)
            except asyncio.CancelledError:
                await asyncio.to_thread(self.store.update, day, identity, state='pending', error='processing_cancelled')
                raise
            except Exception as exc:
                expired = isinstance(exc, ValueError) and str(exc) == 'record_audio_expired'
                await asyncio.to_thread(self.store.update, day, identity,
                                        state='expired' if expired else 'failed',
                                        error='audio_expired' if expired else type(exc).__name__,
                                        next_attempt=now + min(3600, 2 ** min(attempts, 11)))
            return True
