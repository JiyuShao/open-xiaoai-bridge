"""由 MainApp 托管的常驻记录生命周期；不引用音箱控制或 TTS。"""

import asyncio
import os

import aiohttp

from core.services.ambient.recorder import AmbientRecorder, ASRWorker, LocalVAD
from core.services.ambient.reports import ReportWorker
from core.services.ambient.store import RecordStore
from core.services.ambient.tools import RecordTools
from core.utils.logger import logger


class HermesAnalyzer:
    def __init__(self, base_url, api_key, model, *, store=None):
        if not base_url or not api_key:
            raise ValueError('ambient_hermes_configuration_required')
        self.base_url, self.api_key, self.model = base_url.rstrip('/'), api_key, model
        self.store = store
        self.remote_id = None
        self.lock = asyncio.Lock()

    async def __call__(self, messages, session_key):
        async with self.lock:
            remote_id = await asyncio.to_thread(self.store.analysis_session, session_key) if self.store else self.remote_id or session_key
            headers = {'Authorization': 'Bearer ' + self.api_key, 'X-Hermes-Session-Key': session_key,
                       'X-Hermes-Session-Id': remote_id}
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=120)) as session:
                async with session.post(self.base_url + '/chat/completions',
                         json={'model': self.model, 'messages': messages, 'stream': False},
                         headers=headers, allow_redirects=False) as response:
                    if response.status != 200:
                        raise RuntimeError('ambient_hermes_unavailable')
                    body = await response.json()
                    remote_id = response.headers.get('X-Hermes-Session-Id', remote_id)
            choice = body['choices'][0]
            message = choice['message']
            if choice.get('finish_reason') == 'error' or message.get('tool_calls') or not isinstance(message.get('content'), str) or not message['content'].strip():
                raise ValueError('ambient_text_only_required')
            if self.store:
                await asyncio.to_thread(self.store.save_analysis_session, session_key, remote_id)
            self.remote_id = remote_id
            return message['content']


class AmbientRuntime:
    def __init__(self, store, vad, recognize, analyze, *, evidence='mock'):
        self.store = store
        self.recorder = AmbientRecorder(store, vad)
        self.asr = ASRWorker(store, recognize)
        self.reports = ReportWorker(store, analyze, evidence=evidence)
        self.tools = RecordTools(store)
        self.started = False
        self.stopped = False

    @classmethod
    def from_config(cls, config):
        if config.get_app_config('asr.model', 'sense_voice') == 'doubao':
            raise ValueError('ambient_requires_local_asr')
        from core.services.audio.asr.sherpa import SherpaASR
        SherpaASR._ensure_loaded()
        vad = LocalVAD()
        base = os.environ.get('HERMES_BASE_URL', '')
        store = RecordStore('/data/ambient-recording')
        analyze = HermesAnalyzer(base, os.environ.get('HERMES_API_KEY', ''), os.environ.get('HERMES_MODEL', 'hermes-agent'), store=store)
        # 只提供一个正式挂载位置；测试通过构造函数注入临时存储。
        return cls(store, vad, SherpaASR.asr_result, analyze, evidence='hermes-live')

    def start(self, stream):
        self.recorder.start(stream)
        self.started = True

    def check(self):
        if self.recorder.failed:
            raise RuntimeError('ambient_recorder_failed')

    async def run(self):
        async def processing(worker, interval):
            while not self.stopped:
                try:
                    worked = await worker.tick()
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    logger.error(f'记录任务失败: {type(exc).__name__}', module='Ambient')
                    worked = False
                await asyncio.sleep(interval if worked else max(interval, 5))

        async def retention():
            while not self.stopped:
                try:
                    await asyncio.to_thread(self.store.cleanup)
                except Exception as exc:
                    logger.error(f'记录清理失败: {type(exc).__name__}', module='Ambient')
                await asyncio.sleep(3600)

        tasks = [asyncio.create_task(processing(self.asr, .2)),
                 asyncio.create_task(processing(self.reports, 30)), asyncio.create_task(retention())]
        try:
            await asyncio.gather(*tasks)
        finally:
            for task in tasks: task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    def stop(self):
        self.stopped = True
        if self.started:
            self.recorder.stop()
