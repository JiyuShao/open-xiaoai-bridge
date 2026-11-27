"""隔离容器中的静默套件入口，只运行Mock测试，不接受真实服务凭据。"""

import argparse
import asyncio
import socket
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import subprocess
import sys

from scripts.assert_silent_isolation import check
from core.utils.logger import logger


async def recovery(output):
    from core.services.chat_sessions import ChatSessions
    from core.services.operation_records import OperationRecords
    sessions=ChatSessions(str(output/'recovery-sessions.db'))
    operations=OperationRecords(str(output/'recovery-operations.db'))
    marker=output/'recovery.json'
    current=await sessions.load('isolated-recovery')
    from core.services.ambient.store import RecordStore
    ambient = RecordStore(output/'ambient-recording')
    if not marker.exists():
        await sessions.save(current,[{'role':'user','content':'mock input'},{'role':'assistant','content':'mock output'}])
        await operations.create_pending('unknown-recovery','isolated-recovery','never replay',{'operation':'mock-only'})
        row = ambient.add_segment(b'\0\0' * 512, datetime.now(timezone.utc)-timedelta(days=1))
        ambient.update(row['day'],row['id'],state='processing')
        ambient.save_job(row['day'], {'state':'processing','attempts':0,'next_attempt':0})
        state={'remote_key':current.remote_key,'first_container':socket.gethostname(),
               'ambient_day':row['day'],'ambient_id':row['id']}
        marker.write_text(json.dumps(state))
        return {'stage':'created','container':socket.gethostname()}
    state=json.loads(marker.read_text())
    if current.remote_key != state['remote_key'] or len(current.messages)!=2:
        raise RuntimeError('会话绑定卷恢复失败')
    record=await operations.get('unknown-recovery')
    if record is None or record.status!='unknown' or record.error!='process_restarted':
        raise RuntimeError('未知操作恢复失败')
    if not (output/'unittest.log').is_file():
        raise RuntimeError('上次测试产物未保留')
    if socket.gethostname()==state['first_container']:
        raise RuntimeError('必须重建独立容器验证恢复')
    from core.services.ambient.recorder import ASRWorker
    from core.services.ambient.reports import ReportWorker
    async def recognize(_): return '隔离容器恢复转写'
    async def analyze(*_): return '隔离容器恢复日报'
    await ASRWorker(ambient,recognize).tick()
    await ReportWorker(ambient,analyze).tick()
    rows=ambient.rows(state['ambient_day'])
    if len(rows)!=1 or rows[0]['id']!=state['ambient_id'] or rows[0]['text']!='隔离容器恢复转写':
        raise RuntimeError('常驻记录跨容器恢复失败')
    if ambient.report(state['ambient_day'])['state']!='completed':
        raise RuntimeError('日报跨容器恢复失败')
    return {'stage':'passed','first_container':state['first_container'],
            'container':socket.gethostname(),'operation_replayed':False,'session_restored':True,'artifacts_restored':True,
            'ambient_audio_restored':True,'ambient_asr_resumed':True,'ambient_report_resumed':True}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--recovery-only',action='store_true')
    args=parser.parse_args()
    args.output.mkdir(parents=True,exist_ok=True)
    isolation=check()
    restored=asyncio.run(recovery(args.output))
    if args.recovery_only:
        (args.output/'recovery-result.json').write_text(json.dumps(restored,indent=2))
        logger.info(json.dumps(restored),module='SilentSuite')
        return 0
    # 依赖镜像的生产启动开关不能影响隔离测试；每项测试自行声明模式。
    test_env={key:value for key,value in os.environ.items() if key not in (
        'NATIVE_WAKE_ENABLE','WAKE_MODE','OPENAI_ENABLE','OPENCLAW_ENABLE','QWENPAW_ENABLE','XIAOZHI_ENABLE')}
    # Some legacy boundary fixtures intentionally reload ``core.*`` modules
    # inside a test.  Running discovery in one interpreter lets those module
    # identities leak into later tests and makes otherwise valid mocks point
    # at stale classes.  Run each test module in its own child process so the
    # result reflects the production process boundary rather than test order.
    test_env = {**test_env, 'OPENCLAW_LIVE_TEST': '0'}
    tests_path = str(Path('tests').resolve())
    existing_pythonpath = test_env.get('PYTHONPATH', '')
    test_env['PYTHONPATH'] = os.pathsep.join(
        item for item in (tests_path, existing_pythonpath) if item
    )
    modules = sorted(
        path.stem for path in Path('tests').glob('test_*.py')
        if path.is_file()
    )
    chunks = []
    module_results = []
    success = True
    for module in modules:
        result = subprocess.run(
            [sys.executable, '-m', 'unittest', f'tests.{module}', '-v'],
            env=test_env, text=True, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, timeout=240,
        )
        chunks.append(f'===== {module} (exit {result.returncode}) =====\n{result.stdout}')
        # A few files are manual smoke-test scripts kept under tests/; the
        # unittest loader correctly reports "NO TESTS RAN" for them (5).
        # They are intentionally excluded from the automated count.
        skipped = result.returncode == 5 and 'NO TESTS RAN' in result.stdout
        module_results.append({
            'module': module,
            'returncode': result.returncode,
            'skipped': skipped,
        })
        success = success and (result.returncode == 0 or skipped)
    unittest_output = '\n'.join(chunks)
    (args.output/'unittest.log').write_text(unittest_output)
    summary={'time':datetime.now(timezone.utc).isoformat(),'evidence':'server-mock',
             'success':success,'modules':module_results,
             'isolation':isolation,'recovery':restored,
             'real_hermes':'not-run','real_tts':'not-run','real_speaker':'not-run',
             'production_changes':False}
    (args.output/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2))
    logger.info(json.dumps(summary),module='SilentSuite')
    return 0 if success else 1


if __name__=='__main__':
    raise SystemExit(main())
