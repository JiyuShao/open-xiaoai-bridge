"""按上海自然日持久化片段、修正、缺口与日报；不读取任意文件。"""

from datetime import date, datetime, timedelta, timezone
import hashlib
import base64
import io
import json
import os
from pathlib import Path
import re
import tempfile
import threading
import uuid
import wave
from zoneinfo import ZoneInfo

SHANGHAI = ZoneInfo('Asia/Shanghai')
_DAY = re.compile(r'\d{4}-\d{2}-\d{2}\Z')
_ID = re.compile(r'[a-f0-9]{32}\Z')


def instant(value=None):
    if value is None:
        return datetime.now(timezone.utc)
    if isinstance(value, str):
        value = datetime.fromisoformat(value)
    if not isinstance(value, datetime):
        raise ValueError('invalid_record_time')
    if value.tzinfo is None:
        raise ValueError('ambient_time_requires_timezone')
    return value.astimezone(timezone.utc)


def day_of(value):
    return instant(value).astimezone(SHANGHAI).date().isoformat()


def day_value(value):
    if not isinstance(value, str) or not _DAY.fullmatch(value):
        raise ValueError('invalid_record_day')
    return date.fromisoformat(value).isoformat()


class RecordStore:
    """单进程服务拥有记录根目录，所有写入用私有原子文件替换。"""

    def __init__(self, root, *, clock=lambda: datetime.now(timezone.utc)):
        candidate = Path(root).absolute()
        # 包含根目录本身的符号链接也不允许，防止重定向到凭据目录。
        if candidate.is_symlink():
            raise ValueError('record_root_symlink')
        self.root = candidate.resolve()
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.clock = clock
        self.lock = threading.RLock()
        self.recover()

    def recover(self):
        """音频与元数据用可重放事务连接，崩溃后仍能进入 ASR 队列。"""
        # 原子替换前崩溃留下的临时文件没有成为事实，清理这些私有残留。
        for entry in self.root.rglob('.pending-*'):
            if re.fullmatch(r'\.pending-[a-z0-9_]{8}', entry.name):
                self.path(*entry.relative_to(self.root).parts).unlink()
        directory = self.path('transactions')
        if not directory.exists():
            return
        with self.lock:
            for entry in sorted(directory.iterdir()):
                if not re.fullmatch(r'[a-f0-9]{32}\.json', entry.name):
                    raise ValueError('unexpected_record_transaction')
                tx = self._json(self.path('transactions', entry.name))
                row = tx['row']
                day = day_value(row['day'])
                if not _ID.fullmatch(row['id']) or entry.stem != row['id']:
                    raise ValueError('record_file_corrupt')
                self._commit_segment(row, base64.b64decode(tx['wav'], validate=True))
                entry.unlink()

    def _commit_segment(self, row, wav):
        day, identity = row['day'], row['id']
        rows = self.rows(day)
        existing = next((r for r in rows if r['id'] == identity), None)
        if existing and existing['audio_digest'] != row['audio_digest']:
            raise ValueError('segment_id_conflict')
        self._atomic(self.path('audio', day, identity + '.wav'), wav)
        if existing is None:
            self._rows_write(day, rows + [row])
        self._stale(day)

    def path(self, *parts):
        if any(not isinstance(p, str) or p in ('.', '..') or '/' in p or '\\' in p for p in parts):
            raise ValueError('record_path_not_allowed')
        path = self.root.joinpath(*parts)
        if not path.is_relative_to(self.root) or any(p.is_symlink() for p in (path, *path.parents) if p.is_relative_to(self.root)):
            raise ValueError('record_path_not_allowed')
        return path

    def _atomic(self, path, data):
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.path(*path.relative_to(self.root).parts)
        fd, temp = tempfile.mkstemp(prefix='.pending-', dir=path.parent)
        try:
            with os.fdopen(fd, 'wb') as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temp, path)
            directory = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        finally:
            if os.path.exists(temp):
                os.unlink(temp)

    def _json(self, path, default=None):
        if not path.exists():
            return default
        try:
            return json.loads(path.read_text())
        except (ValueError, UnicodeError):
            raise ValueError('record_file_corrupt') from None

    def _write_json(self, path, value):
        self._atomic(path, (json.dumps(value, ensure_ascii=False) + '\n').encode())

    def days(self):
        base = self.path('days')
        if not base.exists():
            return []
        return sorted(day_value(p.name) for p in base.iterdir() if _DAY.fullmatch(p.name) and self.path('days', p.name).is_dir())

    def rows(self, day):
        path = self.path('days', day_value(day), 'segments.jsonl')
        if not path.exists():
            return []
        try:
            rows = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
            for row in rows:
                if not isinstance(row, dict) or not _ID.fullmatch(row.get('id', '')) or row.get('day') != day:
                    raise ValueError()
                instant(row['observed_at'])
                if (row.get('state') not in ('pending', 'processing', 'completed', 'failed', 'expired')
                        or not isinstance(row.get('text'), str) or not isinstance(row.get('speaker'), str)
                        or not isinstance(row.get('corrections'), list)
                        or any(not isinstance(c, dict) or c.get('source') != 'human'
                               or any(k in c and not isinstance(c[k], str) for k in ('text', 'speaker')) for c in row['corrections'])):
                    raise ValueError()
            return rows
        except (ValueError, KeyError, TypeError, UnicodeError):
            raise ValueError('record_file_corrupt') from None

    def _rows_write(self, day, rows):
        data = ''.join(json.dumps(row, ensure_ascii=False) + '\n' for row in rows).encode()
        self._atomic(self.path('days', day, 'segments.jsonl'), data)

    def snapshot(self, day):
        with self.lock:
            rows, gaps = self.rows(day), self.gaps(day)
            facts = [{k: row.get(k) for k in ('id', 'observed_at', 'state', 'text', 'speaker', 'uncertain', 'corrections')} for row in rows]
            revision = hashlib.sha256(json.dumps([facts, gaps], sort_keys=True, ensure_ascii=False).encode()).hexdigest()
            return rows, gaps, revision

    def revision(self, day):
        return self.snapshot(day)[2]

    def _stale(self, day):
        job = self.job(day)
        job.update(state='pending', next_attempt=0, stale=True)
        self.save_job(day, job)

    def add_segment(self, pcm, observed_at, *, sample_rate=16000, segment_id=None, speaker='unknown', uncertain=True):
        observed = instant(observed_at)
        if sample_rate != 16000 or not pcm or len(pcm) % 2:
            raise ValueError('invalid_record_audio')
        identity = segment_id or uuid.uuid4().hex
        if not isinstance(identity, str) or not _ID.fullmatch(identity):
            raise ValueError('invalid_segment_id')
        day = day_of(observed)
        with self.lock:
            rows = self.rows(day)
            for row in rows:
                if row['id'] == identity:
                    if row.get('audio_digest') != hashlib.sha256(pcm).hexdigest():
                        raise ValueError('segment_id_conflict')
                    return row
            output = io.BytesIO()
            with wave.open(output, 'wb') as wav:
                wav.setnchannels(1); wav.setsampwidth(2); wav.setframerate(sample_rate); wav.writeframes(pcm)
            row = {'id': identity, 'day': day, 'observed_at': observed.isoformat(),
                   'duration': len(pcm) / (2 * sample_rate), 'audio_digest': hashlib.sha256(pcm).hexdigest(),
                   'state': 'pending', 'attempts': 0, 'next_attempt': 0, 'text': '',
                   'speaker': str(speaker)[:80], 'uncertain': bool(uncertain), 'corrections': []}
            journal = self.path('transactions', identity + '.json')
            self._write_json(journal, {'row': row, 'wav': base64.b64encode(output.getvalue()).decode('ascii')})
            self._commit_segment(row, output.getvalue())
            journal.unlink()
            return row

    def update(self, day, identity, **fields):
        with self.lock:
            rows = self.rows(day)
            row = next((r for r in rows if r['id'] == identity), None)
            if row is None:
                raise ValueError('record_not_found')
            if set(fields) - {'state', 'attempts', 'next_attempt', 'text', 'raw_asr', 'speaker', 'uncertain', 'error', 'corrections'}:
                raise ValueError('invalid_record_update')
            row.update(fields)
            self._rows_write(day, rows)
            if set(fields) & {'state', 'text', 'speaker', 'uncertain', 'corrections'}:
                self._stale(day)
            return row

    def correct(self, day, identity, *, text=None, speaker=None):
        if text is None and speaker is None:
            raise ValueError('empty_correction')
        if (text is not None and (not isinstance(text, str) or len(text) > 20000)) or (speaker is not None and (not isinstance(speaker, str) or len(speaker) > 80)):
            raise ValueError('invalid_correction')
        with self.lock:
            row = self.context(day, identity)
            corrections = row['corrections'] + [{'at': instant(self.clock()).isoformat(), 'source': 'human',
                                                **({'text': text} if text is not None else {}),
                                                **({'speaker': speaker} if speaker is not None else {})}]
            return self.update(day, identity, corrections=corrections)

    @staticmethod
    def effective(row):
        result = dict(row)
        for correction in row.get('corrections', []):
            for key in ('text', 'speaker'):
                if key in correction:
                    result[key] = correction[key]
        return result

    def context(self, day, identity):
        if not isinstance(identity, str) or not _ID.fullmatch(identity):
            raise ValueError('invalid_segment_id')
        for row in self.rows(day):
            if row['id'] == identity:
                return row
        raise ValueError('record_not_found')

    def audio(self, day, identity):
        row = self.context(day, identity)
        path = self.path('audio', day_value(day), identity + '.wav')
        if not path.exists():
            raise ValueError('record_audio_expired')
        with wave.open(str(path), 'rb') as wav:
            if wav.getframerate() != 16000 or wav.getnchannels() != 1 or wav.getsampwidth() != 2:
                raise ValueError('record_audio_corrupt')
            return wav.readframes(wav.getnframes())

    def gap(self, start, end, reason):
        start, end = instant(start), instant(end)
        if end < start:
            raise ValueError('invalid_gap_range')
        # 跨日缺口按自然日切分，查询任一天都能看见覆盖不完整。
        with self.lock:
            cursor = start
            while cursor <= end:
                day = day_of(cursor)
                boundary = (datetime.combine(date.fromisoformat(day) + timedelta(days=1), datetime.min.time(), SHANGHAI)).astimezone(timezone.utc)
                stop = min(end, boundary)
                rows = self.gaps(day)
                reason = str(reason)[:80]
                if rows and rows[-1]['reason'] == reason and instant(rows[-1]['end']) >= cursor and instant(rows[-1]['start']) <= stop:
                    rows[-1]['end'] = max(stop, instant(rows[-1]['end'])).isoformat()
                    rows[-1]['start'] = min(cursor, instant(rows[-1]['start'])).isoformat()
                else:
                    rows.append({'start': cursor.isoformat(), 'end': stop.isoformat(), 'reason': reason})
                self._write_json(self.path('days', day, 'gaps.json'), rows)
                self._stale(day)
                if stop == end:
                    break
                cursor = boundary

    def gaps(self, day):
        rows = self._json(self.path('days', day_value(day), 'gaps.json'), [])
        if not isinstance(rows, list) or any(not isinstance(row, dict) or not all(key in row for key in ('start', 'end', 'reason')) for row in rows):
            raise ValueError('record_file_corrupt')
        for row in rows:
            instant(row['start']); instant(row['end'])
        return rows

    def query(self, day, *, keyword='', speaker=None, start=None, end=None, limit=100):
        if not isinstance(limit, int) or not 1 <= limit <= 1000 or not isinstance(keyword, str) or len(keyword) > 200:
            raise ValueError('invalid_record_query')
        start = instant(start) if start else None
        end = instant(end) if end else None
        if start and end and end < start:
            raise ValueError('invalid_record_range')
        rows = []
        for raw in self.rows(day):
            row = self.effective(raw)
            at = instant(row['observed_at'])
            if keyword not in row['text'] or (speaker is not None and row['speaker'] != speaker) or (start and at < start) or (end and at > end):
                continue
            rows.append({k: row[k] for k in ('id', 'observed_at', 'duration', 'state', 'text', 'speaker', 'uncertain')})
        return {'day': day, 'records': rows[:limit], 'truncated': len(rows) > limit,
                'gaps': self.gaps(day), 'job': self.job(day), 'missing': not self.path('days', day_value(day)).exists()}

    def job(self, day):
        job = self._json(self.path('days', day_value(day), 'report.job.json'), {'state': 'pending', 'attempts': 0, 'next_attempt': 0})
        if not isinstance(job, dict) or job.get('state') not in ('pending', 'processing', 'completed') or type(job.get('attempts')) is not int or not isinstance(job.get('next_attempt'), (int, float)):
            raise ValueError('record_file_corrupt')
        return job

    def save_job(self, day, job):
        self._write_json(self.path('days', day_value(day), 'report.job.json'), job)

    def analysis_session(self, key):
        """恢复独立分析会话；记忆 Key 与可旋转的 transcript ID 分开保存。"""
        value = self._json(self.path('hermes-session.json'))
        if value is None:
            return key
        if not isinstance(value, dict) or value.get('key') != key:
            raise ValueError('analysis_session_binding_invalid')
        return self._session_id(value.get('remote_id'))

    @staticmethod
    def _session_id(value):
        if not isinstance(value, str) or not 1 <= len(value) <= 256 or any(c in value for c in '\r\n\x00'):
            raise ValueError('analysis_session_binding_invalid')
        return value

    def save_analysis_session(self, key, remote_id):
        self._write_json(self.path('hermes-session.json'), {'key':key, 'remote_id':self._session_id(remote_id)})

    def report(self, day, version=None):
        day_value(day)
        meta = self._json(self.path('days', day, 'report.json'))
        if meta is None:
            return {'state': 'pending', 'day': day, 'message': '日报尚未生成，不推测内容'}
        if not isinstance(meta, dict) or type(meta.get('version')) is not int or meta['version'] < 1:
            raise ValueError('record_file_corrupt')
        selected = meta['version'] if version is None else version
        if type(selected) is not int or not 1 <= selected <= meta['version']:
            raise ValueError('invalid_report_version')
        report = self._json(self.path('days', day, 'reports', f'{selected}.json'))
        if not isinstance(report, dict) or report.get('version') != selected or not isinstance(report.get('text'), str):
            raise ValueError('record_file_corrupt')
        return {**report, 'state': self.job(day)['state'], 'stale': self.job(day).get('stale', False)}

    def save_report(self, day, text, revision, evidence):
        with self.lock:
            # 分析过程中事实变化时，不把旧输入的日报标记为最新有效结果。
            if self.revision(day) != revision:
                self._stale(day)
                return False
            previous = self._json(self.path('days', day, 'report.json'), {'version': 0})
            version = previous['version'] + 1
            result = {'day': day, 'version': version, 'text': text, 'revision': revision,
                      'generated_at': instant(self.clock()).isoformat(), 'evidence': evidence}
            self._write_json(self.path('days', day, 'reports', f'{version}.json'), result)
            self._atomic(self.path('days', day, 'reports', f'{version}.md'), (text + '\n').encode())
            self._write_json(self.path('days', day, 'report.json'), result)
            self.save_job(day, {'state': 'completed', 'attempts': 0, 'next_attempt': 0, 'stale': False})
            return True

    def cleanup(self):
        now = instant(self.clock())
        removed = {'audio': 0, 'days': 0}
        with self.lock:
            for day in self.days():
                rows = self.rows(day)
                for row in rows:
                    if now - instant(row['observed_at']) >= timedelta(days=7):
                        path = self.path('audio', day, row['id'] + '.wav')
                        if path.exists():
                            path.unlink(); removed['audio'] += 1
                if (now.astimezone(SHANGHAI).date() - date.fromisoformat(day)).days >= 365:
                    # 只删除本服务拥有的已知文件；未知文件或符号链接会使清理失败。
                    base = self.path('days', day)
                    reports = self.path('days', day, 'reports')
                    if reports.exists():
                        for p in reports.iterdir():
                            if not re.fullmatch(r'[1-9]\d*\.(json|md)', p.name):
                                raise ValueError('unexpected_record_file')
                            self.path('days', day, 'reports', p.name).unlink()
                        reports.rmdir()
                    for name in ('segments.jsonl', 'gaps.json', 'report.job.json', 'report.json'):
                        path = self.path('days', day, name)
                        if path.exists(): path.unlink()
                    base.rmdir(); removed['days'] += 1
                directory = self.path('audio', day)
                if directory.exists() and not any(directory.iterdir()): directory.rmdir()
        return removed
