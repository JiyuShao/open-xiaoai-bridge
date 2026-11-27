"""合成一年文字文件的扫描基线；只在临时目录创建测试数据。"""

import argparse
import asyncio
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import tempfile
from time import perf_counter

from core.services.ambient.recorder import ASRWorker
from core.services.ambient.store import RecordStore, day_of
from core.utils.logger import logger


async def benchmark(days=365, segments_per_day=200):
    if not 1 <= days <= 365 or not 1 <= segments_per_day <= 2000:
        raise ValueError('invalid_benchmark_size')
    with tempfile.TemporaryDirectory(prefix='ambient-benchmark-') as root:
        store = RecordStore(root)
        now = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
        for offset in range(days):
            observed = now-timedelta(days=offset)
            day = day_of(observed)
            rows = []
            for index in range(segments_per_day):
                rows.append({'id': hashlib.sha256(f'{day}-{index}'.encode()).hexdigest()[:32], 'day': day,
                             'observed_at': (observed+timedelta(seconds=index)).isoformat(), 'duration': 1,
                             'state': 'completed', 'attempts': 1, 'next_attempt': 0, 'text': '合成会议讨论采购事项',
                             'raw_asr': '合成会议讨论采购事项', 'speaker': 'unknown', 'uncertain': True, 'corrections': []})
            store._rows_write(day, rows)
        timer = perf_counter()
        dates = store.days()
        discovery = (perf_counter()-timer)*1000
        timer = perf_counter()
        results = store.query(day_of(now), keyword='采购', limit=1000)
        query = (perf_counter()-timer)*1000
        async def forbidden(_): raise RuntimeError('completed_rows_must_not_run_asr')
        worker = ASRWorker(store, forbidden)
        timer = perf_counter()
        await worker.tick()
        recovery_scan = (perf_counter()-timer)*1000
        timer = perf_counter()
        await worker.tick()
        idle_scan = (perf_counter()-timer)*1000
        return {'evidence': 'synthetic-files', 'days': len(dates), 'segments': days*segments_per_day,
                'data_bytes': sum(path.stat().st_size for path in Path(root).rglob('*') if path.is_file()),
                'day_discovery_ms': round(discovery, 2), 'single_day_query_ms': round(query, 2),
                'recovery_scan_ms': round(recovery_scan, 2), 'idle_scan_ms': round(idle_scan, 2),
                'query_matches': len(results['records']), 'database_or_index': False, 'audio_played': False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    result = asyncio.run(benchmark())
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2)+'\n')
    logger.info('常驻记录合成文件基线已保存', module='AmbientBenchmark')


if __name__ == '__main__': main()
