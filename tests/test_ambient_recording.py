"""常驻记录公开边界的全静默验收，音频仅使用内存合成数据。"""

import asyncio
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from core.services.ambient.store import RecordStore, day_of
from core.services.ambient.recorder import Segmenter, AmbientRecorder, ASRWorker
from core.services.ambient.reports import ReportWorker, SESSION, compact_source, dedupe_compacted
from core.services.ambient.tools import RecordTools, record_intent
from core.services.audio.stream import GlobalStream

BASE = datetime(2026, 10, 29, 15, 59, 59, tzinfo=timezone.utc)
PCM = b'\x01\x00' * 512


class AmbientTest(unittest.IsolatedAsyncioTestCase):
    def test_compact_source_keeps_raw_ids_outside_request_and_merges_adjacent_rows(self):
        rows = [
            {'id': 'a'*32, 'observed_at': BASE.isoformat(), 'text': '宝宝醒了',
             'speaker': 'unknown', 'uncertain': True, 'state': 'completed'},
            {'id': 'b'*32, 'observed_at': (BASE + timedelta(seconds=1)).isoformat(), 'text': '要喝奶吗',
             'speaker': 'unknown', 'uncertain': True, 'state': 'completed'},
            {'id': 'c'*32, 'observed_at': (BASE + timedelta(seconds=10)).isoformat(), 'text': '',
             'speaker': 'unknown', 'uncertain': True, 'state': 'completed'},
        ]
        compacted, omitted = compact_source(rows)
        self.assertEqual(omitted, 1)
        self.assertEqual(len(compacted), 1)
        self.assertEqual(compacted[0]['segments'], 2)
        self.assertEqual(compacted[0]['id'], 'a'*32)
        self.assertEqual(compacted[0]['last_id'], 'b'*32)
        self.assertIn('宝宝醒了 要喝奶吗', compacted[0]['text'])

    async def test_report_uses_compact_batch_then_final_summary(self):
        first = self.store.add_segment(PCM, BASE, segment_id='1'*32)
        # BASE is 23:59:59 in Asia/Shanghai; keep both records in one
        # natural day so the compaction test exercises adjacency rather than
        # the day partition boundary.
        second = self.store.add_segment(PCM, BASE + timedelta(seconds=.5), segment_id='2'*32)
        day = first['day']
        self.store.update(day, first['id'], state='completed', text='宝宝醒了')
        self.store.update(day, second['id'], state='completed', text='要喝奶吗')
        calls = []

        async def analyze(messages, session):
            calls.append(messages)
            if len(calls) == 1:
                payload = json.loads(messages[-1]['content'])
                self.assertEqual(len(payload['records']), 1)
                self.assertEqual(payload['records'][0]['segments'], 2)
                return '压缩事实：宝宝醒来并讨论喝奶。'
            payload = json.loads(messages[-1]['content'])
            self.assertEqual(payload['batch_summaries'], ['压缩事实：宝宝醒来并讨论喝奶。'])
            self.assertNotIn('records', payload)
            return '日报：宝宝醒来并讨论喝奶。'

        worker = ReportWorker(self.store, analyze, single_stage_max_records=0)
        self.now = BASE + timedelta(hours=1)
        self.assertTrue(await worker.tick())
        self.assertEqual(len(calls), 2)
        report = self.store.report(day)
        self.assertEqual(report['text'], '日报：宝宝醒来并讨论喝奶。')
        self.assertEqual(report['evidence']['compacted_records'], 1)
        self.assertEqual(report['evidence']['batches'], 1)

    def test_dedupe_compacted_only_removes_short_adjacent_exact_duplicates(self):
        rows = [
            {'id': 'a'*32, 'at': BASE.isoformat(), 'last_at': BASE.isoformat(),
             'last_id': 'a'*32, 'text': '系统播报：现在是八点。', 'segments': 1,
             'speaker': 'unknown', 'uncertain': True, 'state': 'completed'},
            {'id': 'b'*32, 'at': (BASE + timedelta(seconds=2)).isoformat(),
             'last_at': (BASE + timedelta(seconds=2)).isoformat(), 'last_id': 'b'*32,
             'text': '系统播报现在是八点', 'segments': 1, 'speaker': 'unknown',
             'uncertain': True, 'state': 'completed'},
            {'id': 'c'*32, 'at': (BASE + timedelta(seconds=20)).isoformat(),
             'last_at': (BASE + timedelta(seconds=20)).isoformat(), 'last_id': 'c'*32,
             'text': '系统播报现在是八点', 'segments': 1, 'speaker': 'unknown',
             'uncertain': True, 'state': 'completed'},
        ]
        result, removed = dedupe_compacted(rows)
        self.assertEqual(len(result), 2)
        self.assertEqual(removed, 1)
        self.assertEqual(result[0]['last_id'], 'b'*32)

    async def test_small_report_uses_one_final_request(self):
        row = self.store.add_segment(PCM, BASE, segment_id='3'*32)
        self.store.update(row['day'], row['id'], state='completed', text='今天有阳光')
        calls = []

        async def analyze(messages, session):
            calls.append(json.loads(messages[-1]['content']))
            self.assertIn('records', calls[-1])
            self.assertNotIn('batch_summaries', calls[-1])
            return '日报：今天有阳光。'

        self.now = BASE + timedelta(hours=1)
        self.assertTrue(await ReportWorker(self.store, analyze).tick())
        self.assertEqual(len(calls), 1)
        self.assertTrue(self.store.report(row['day'])['evidence']['single_stage'])

    async def test_report_reuses_unchanged_batch_summaries(self):
        from unittest.mock import patch
        anchor = BASE - timedelta(hours=1)
        rows = []
        for index in range(6):
            row = self.store.add_segment(PCM, anchor + timedelta(seconds=index * 10),
                                         segment_id=f'{index + 10:032x}')
            self.store.update(row['day'], row['id'], state='completed', text=f'第{index}条事实')
            rows.append(row)
        calls = []

        async def analyze(messages, session):
            payload = json.loads(messages[-1]['content'])
            calls.append(payload)
            if 'records' in payload and 'batch_summaries' not in payload:
                return '批次摘要：' + payload['records'][0]['text']
            if 'batch_summaries' in payload:
                return '日报：' + str(len(payload['batch_summaries']))
            return '日报：小数据'

        self.now = BASE + timedelta(hours=1)
        with patch('core.services.ambient.reports.BATCH_INPUT_CHARS', 500):
            worker = ReportWorker(self.store, analyze, single_stage_max_records=0)
            self.assertTrue(await worker.tick())
            first_calls = len(calls)
            new = self.store.add_segment(PCM, anchor + timedelta(seconds=70), segment_id='f'*32)
            self.store.update(new['day'], new['id'], state='completed', text='新增事实')
            self.assertTrue(await worker.tick())
        self.assertGreater(first_calls, 2)
        self.assertEqual(len(calls), first_calls + 2)
        self.assertGreaterEqual(self.store.report(rows[0]['day'])['evidence']['reused_batches'], 1)

    async def test_native_analysis_session_continues_after_rotation_and_restart(self):
        from aiohttp import web
        from aiohttp.test_utils import TestServer
        from core.services.ambient.runtime import HermesAnalyzer
        requests = []
        async def respond(request):
            requests.append(dict(request.headers))
            return web.json_response({'choices':[{'message':{'content':'只根据本次合成事实生成的日报'}}]},
                headers={'X-Hermes-Session-Id':'ambient-compressed'})
        app = web.Application()
        app.router.add_post('/v1/chat/completions', respond)
        server = TestServer(app)
        await server.start_server()
        try:
            messages = [{'role':'user','content':'合成事实'}]
            analyzer = HermesAnalyzer(str(server.make_url('/v1')),'test-only','hermes')
            analyzer.store = self.store
            await analyzer(messages, SESSION)
            restarted = HermesAnalyzer(str(server.make_url('/v1')),'test-only','hermes')
            restarted.store = RecordStore(self.tmp.name)
            await restarted(messages, SESSION)
            self.assertEqual(requests[0]['X-Hermes-Session-Id'], SESSION)
            self.assertEqual(requests[1]['X-Hermes-Session-Id'],'ambient-compressed')
            self.assertEqual(requests[0]['X-Hermes-Session-Key'],requests[1]['X-Hermes-Session-Key'])
        finally:
            await server.close()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.now = BASE
        self.store = RecordStore(self.tmp.name, clock=lambda: self.now)

    async def test_segment_transcribe_correct_report_and_readonly_query(self):
        values = iter([False, True, True, False, False])
        segmenter = Segmenter(self.store, lambda _: next(values), pre_frames=1, silence_frames=2)
        for i in range(5):
            segmenter.feed(PCM, BASE + timedelta(seconds=.032*i))
        day = day_of(BASE)
        rows = self.store.rows(day)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['state'], 'pending')
        self.assertEqual(len(self.store.audio(day, rows[0]['id'])), 5*len(PCM))
        async def recognize(pcm):
            return {'raw_text': '明天关灯', 'text': '明天关灯', 'speaker_key': 'cluster-a'}
        await ASRWorker(self.store, recognize).tick()
        row = self.store.rows(day)[0]
        self.store.correct(day, row['id'], text='明天讨论关灯', speaker='妈妈')
        self.assertEqual(self.store.context(day, row['id'])['raw_asr'], '明天关灯')
        calls = []
        async def analyze(messages, session):
            calls.append((messages, session))
            return '有人讨论明天是否关灯。'
        self.now = BASE + timedelta(hours=1)
        worker = ReportWorker(self.store, analyze, single_stage_max_records=0)
        self.assertTrue(await worker.tick())
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0][1], SESSION)
        self.assertEqual(calls[1][1], SESSION)
        self.assertEqual(self.store.report(day)['version'], 1)
        tools = RecordTools(self.store)
        result = await tools.invoke('record_query', {'day': day, 'keyword': '讨论'}, '昨天聊了什么')
        self.assertEqual(result['records'][0]['speaker'], '妈妈')
        self.assertNotIn('audio', json.dumps(result))
        self.store.correct(day, row['id'], text='周五讨论关灯')
        self.assertTrue(self.store.report(day)['stale'])
        self.assertIn('尚未生成', tools.spoken('猜测', self.store.report(day)))
        await worker.tick()
        self.assertEqual(self.store.report(day)['version'], 2)
        self.assertEqual(self.store.report(day, 1)['text'], '有人讨论明天是否关灯。')

    async def test_durable_segment_transaction_recovery_and_idempotence(self):
        identity = 'a'*32
        original = self.store._rows_write
        with patch.object(self.store, '_rows_write', side_effect=OSError('crash')):
            with self.assertRaises(OSError): self.store.add_segment(PCM, BASE, segment_id=identity)
        restarted = RecordStore(self.tmp.name)
        self.assertEqual(len(restarted.rows(day_of(BASE))), 1)
        restarted.add_segment(PCM, BASE, segment_id=identity)
        self.assertEqual(len(restarted.rows(day_of(BASE))), 1)
        with self.assertRaises(ValueError): restarted.add_segment(PCM*2, BASE, segment_id=identity)
        self.assertFalse(list(Path(self.tmp.name, 'transactions').iterdir()))

    async def test_asr_failure_retry_restart_expiry_and_stable_speaker(self):
        first = self.store.add_segment(PCM, BASE)
        day = first['day']
        self.store.update(day, first['id'], state='processing')
        async def failed(_): raise ConnectionError('private response')
        await ASRWorker(self.store, failed).tick()
        self.assertEqual(self.store.context(day, first['id'])['error'], 'ConnectionError')
        self.now += timedelta(seconds=10)
        async def success(_): return {'text': '会议', 'speaker_key': 'same'}
        await ASRWorker(self.store, success).tick()
        speaker = self.store.context(day, first['id'])['speaker']
        second = self.store.add_segment(PCM, BASE + timedelta(seconds=.1))
        await ASRWorker(self.store, success).tick()
        self.assertEqual(self.store.context(second['day'], second['id'])['speaker'], speaker)
        third = self.store.add_segment(PCM, BASE + timedelta(seconds=.2))
        self.now += timedelta(days=8)
        self.store.cleanup()
        await ASRWorker(self.store, success).tick()
        self.assertEqual(self.store.context(day, third['id'])['state'], 'expired')

    async def test_timeout_does_not_launch_unbounded_asr_or_commit_late_result(self):
        self.store.add_segment(PCM, BASE)
        event = asyncio.Event()
        calls = []
        async def delayed(_):
            calls.append(1)
            await event.wait()
            return 'late text'
        worker = ASRWorker(self.store, delayed, timeout=.01)
        await worker.tick()
        self.now += timedelta(seconds=10)
        self.assertFalse(await worker.tick())
        self.assertEqual(len(calls), 1)
        event.set()
        await asyncio.sleep(.01)
        self.assertEqual(self.store.rows(day_of(BASE))[0]['text'], '')
        await worker.tick()
        self.assertEqual(self.store.rows(day_of(BASE))[0]['text'], 'late text')

    async def test_midnight_gap_and_independent_stream_consumer(self):
        segmenter = Segmenter(self.store, lambda _: True)
        for i in range(40): segmenter.feed(PCM, BASE + timedelta(seconds=.032*i))
        segmenter.flush()
        self.assertEqual(len(self.store.days()), 2)
        self.store.gap(BASE, BASE+timedelta(seconds=2), 'disconnect')
        self.assertEqual(len(self.store.gaps('2026-10-30')), 1)
        observed = []
        class Other:
            id = 'ambient-test-reader'
            def input(self, pcm): observed.append(pcm)
        other = Other()
        GlobalStream.register_reader(other)
        recorder = AmbientRecorder(self.store, lambda _: True)
        try:
            recorder.start(GlobalStream)
            GlobalStream.input(PCM)
            recorder.stop()
            self.assertEqual(observed, [PCM])
            self.assertIn(other.id, GlobalStream.readers)
            self.assertNotIn(recorder.id, GlobalStream.readers)
        finally:
            GlobalStream.unregister_reader(other)

    async def test_oldest_report_backoff_recovery_and_revision_race(self):
        days = []
        for offset in range(3):
            row = self.store.add_segment(PCM, BASE+timedelta(days=offset))
            days.append(row['day'])
            self.store.save_job(row['day'], {'state': 'processing', 'attempts': 0, 'next_attempt': 0})
        self.now += timedelta(days=4)
        async def failed(*_): raise ConnectionError()
        worker = ReportWorker(self.store, failed)
        await worker.tick()
        self.assertTrue(all(self.store.job(day)['state'] == 'pending' for day in days))
        self.assertFalse(await worker.tick())
        async def race(*_):
            row = self.store.rows(days[0])[0]
            self.store.correct(days[0], row['id'], text='late correction')
            return 'old report'
        self.now += timedelta(seconds=10)
        await ReportWorker(self.store, race).tick()
        self.assertEqual(self.store.report(days[0])['state'], 'pending')

    async def test_retention_filters_permissions_and_malformed_files(self):
        row = self.store.add_segment(PCM, BASE)
        day = row['day']
        self.store.update(day, row['id'], text='会议', state='completed')
        self.store.save_report(day, '待过期的日报', self.store.revision(day), {'kind':'mock'})
        tools = RecordTools(self.store)
        for name, args, text in (
            ('record_query', {'day': day}, '你好'),
            ('record_query', {'day': '../private'}, '昨天聊了什么'),
            ('record_query', {'day': day, 'path': '/etc/passwd'}, '昨天聊了什么'),
            ('xiaoai_command', {'day': day}, '昨天聊了什么'),
            ('record_query', {'day': day, 'limit': True}, '昨天聊了什么'),
        ):
            with self.assertRaises(ValueError): await tools.invoke(name, args, text)
        with self.assertRaises(ValueError): self.store.path('..', 'secret')
        Path(self.tmp.name, 'outside').symlink_to('/tmp')
        with self.assertRaises(ValueError): self.store.path('outside', 'secret')
        self.now += timedelta(days=7)
        self.assertEqual(self.store.cleanup()['audio'], 1)
        self.assertEqual(self.store.query(day)['records'][0]['text'], '会议')
        self.now += timedelta(days=358)
        self.assertEqual(self.store.cleanup()['days'], 1)
        self.assertTrue(self.store.query(day)['missing'])
        self.store._atomic(self.store.path('days', day, 'segments.jsonl'), b'{bad\n')
        with self.assertRaisesRegex(ValueError, 'record_file_corrupt'): self.store.query(day)

    async def test_record_intent_is_explicit_and_blocks_all_mutations(self):
        from core.services.conversation_tools import ConversationTools
        for text in ('我们来讨论电影', '我和妈妈聊了电影，你觉得怎么样', '你好', '帮我关灯'):
            self.assertFalse(record_intent(text))
        for text in ('今天聊了什么', '昨天做了哪些决定', '查昨天的对话', '看看聊天记录', '日报怎么样'):
            self.assertTrue(record_intent(text))
        class Forbidden:
            def __getattr__(self, name): raise AssertionError('device access forbidden')
        tools = ConversationTools(Forbidden(), 'agent:xiaoai-doubao:default', records=RecordTools(self.store), user_text='今天聊了什么')
        self.assertEqual({x['function']['name'] for x in tools.definitions}, {'record_query', 'record_report', 'record_context', 'record_status'})
        with self.assertRaises(ValueError):
            await tools.invoke('bad', 'xiaoai_command', '{"command":"关灯","playback":"short"}')
        result = await tools.invoke('read', 'record_query', json.dumps({'day': day_of(BASE)}))
        self.assertTrue(result['data']['missing'])
        self.assertIn('没有找到', tools.feedback('昨天大家决定关灯'))

    async def test_runtime_silence_day_and_restart_gaps(self):
        from core.services.ambient.runtime import AmbientRuntime
        outputs = []
        before = GlobalStream.on_output_data
        GlobalStream.on_output_data = lambda data: outputs.append(data)
        async def recognize(_): return '合成记录'
        async def analyze(*_): return '合成日报'
        runtime = AmbientRuntime(self.store, lambda _: False, recognize, analyze)
        try:
            runtime.start(GlobalStream)
            GlobalStream.input(PCM)
            await asyncio.sleep(.05)
            runtime.stop()
            self.assertIn(day_of(BASE), self.store.days())
            self.assertEqual(self.store.rows(day_of(BASE)), [])
            self.now += timedelta(seconds=10)
            second = AmbientRecorder(self.store, lambda _: True)
            second.start(GlobalStream)
            second.input(PCM)
            second.stop()
            self.assertTrue(any(gap['reason']=='capture_restarted' for day in self.store.days() for gap in self.store.gaps(day)))
            self.assertEqual(outputs, [])
        finally:
            GlobalStream.on_output_data = before
            if not runtime.stopped: runtime.stop()

    async def test_queue_overflow_is_durable_and_does_not_block_input(self):
        recorder = AmbientRecorder(self.store, lambda _: True, queue_size=1)
        recorder.input(PCM)
        self.now += timedelta(seconds=.1)
        recorder.input(PCM)
        self.now += timedelta(seconds=.1)
        recorder.start(GlobalStream)
        await asyncio.sleep(.05)
        recorder.input(PCM)
        recorder.stop()
        self.assertTrue(any(row['reason']=='consumer_overflow' for day in self.store.days() for row in self.store.gaps(day)))

    async def test_recovery_keeps_a_published_report_version_and_marks_uncommitted_audio_gap(self):
        row = self.store.add_segment(PCM, BASE)
        self.store.save_report(row['day'], '已发布日报', self.store.revision(row['day']), {'kind':'mock'})
        self.store.save_job(row['day'], {'state':'processing','attempts':0,'next_attempt':0})
        async def forbidden(*_): raise AssertionError('published report must not repeat')
        self.now += timedelta(days=1)
        await ReportWorker(self.store,forbidden).tick()
        self.assertEqual(self.store.report(row['day'])['version'],1)
        self.assertEqual(self.store.job(row['day'])['state'],'completed')
        self.store._write_json(self.store.path('capture.json'), {'at':(BASE+timedelta(seconds=40)).isoformat(), 'uncommitted_at':BASE.isoformat()})
        recorder=AmbientRecorder(self.store,lambda _:False)
        recorder.start(GlobalStream)
        recorder.stop()
        self.assertEqual(self.store.gaps(day_of(BASE))[0]['start'],BASE.isoformat())

    async def test_disconnected_input_marks_an_ongoing_gap_before_any_reconnect(self):
        recorder=AmbientRecorder(self.store,lambda _:True)
        recorder.start(GlobalStream)
        recorder.input(PCM)
        await asyncio.sleep(.05)
        self.now += timedelta(seconds=6)
        await asyncio.sleep(.15)
        recorder.stop()
        gaps=[gap for day in self.store.days() for gap in self.store.gaps(day)]
        self.assertTrue(any(gap['reason']=='audio_interrupted' for gap in gaps))
        self.assertTrue(any(gap['reason']=='capture_not_started' for gap in gaps))
        self.assertEqual(sum(len(self.store.rows(day)) for day in self.store.days()),1)

    async def test_year_file_scan_is_bounded_and_no_index(self):
        for offset in range(365):
            self.store.add_segment(PCM, BASE - timedelta(days=offset))
        started = time.monotonic()
        self.assertEqual(len(self.store.days()), 365)
        self.assertEqual(len(self.store.query(day_of(BASE))['records']), 1)
        self.assertLess(time.monotonic()-started, 5)
        self.assertFalse(list(Path(self.tmp.name).rglob('*.db')))


if __name__ == '__main__': unittest.main()
