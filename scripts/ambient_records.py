"""停服后的记录管理员工具；人工修正保留原始转写，不用于 Agent 工具。"""

import argparse

from core.services.ambient.store import RecordStore
from core.services.ambient.reports import ReportWorker


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', default='/data/ambient-recording')
    sub = parser.add_subparsers(dest='action', required=True)
    correction = sub.add_parser('correct')
    correction.add_argument('--day', required=True)
    correction.add_argument('--segment-id', required=True)
    correction.add_argument('--text')
    correction.add_argument('--speaker')
    retry = sub.add_parser('retry-report')
    retry.add_argument('--day', required=True)
    args = parser.parse_args()
    store = RecordStore(args.root)
    if args.action == 'correct':
        store.correct(args.day, args.segment_id, text=args.text, speaker=args.speaker)
    else:
        ReportWorker(store, None).request(args.day)
    from core.utils.logger import logger
    logger.info('记录已更新；下次启动后将重新生成日报', module='AmbientAdmin')


if __name__ == '__main__': main()
