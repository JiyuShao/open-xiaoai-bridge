"""只读记录工具：只有明确记录查询才可见，不暴露音频或路径。"""

import asyncio
import re

from core.services.ambient.store import day_value

_INTENT = re.compile(
    r'(?:(?:今天|昨天|前天|上周|\d{4}-\d{2}-\d{2}).{0,20}(?:聊了什么|说了什么|讨论了什么|做了哪些决定|记录|对话|纪要|日报))'
    r'|(?:(?:查|回顾|检索|总结|看看|有没有|有什么).{0,20}(?:对话记录|聊天记录|谈话记录|日报|纪要|记录缺口|转写|记录状态))'
    r'|(?:对话记录|聊天记录|谈话记录|日报|纪要|记录缺口|转写|记录状态).{0,10}(?:如何|怎样|什么|吗|情况|怎么样)'
)


def record_intent(text):
    return isinstance(text, str) and bool(_INTENT.search(text))


class RecordTools:
    def __init__(self, store):
        self.store = store

    @property
    def definitions(self):
        schemas = (
            ('record_query', '查询明确指定自然日的谈话事实。普通聊天不得自动读取。',
             {'day': {'type': 'string'}, 'keyword': {'type': 'string'}, 'speaker': {'type': 'string'},
              'start': {'type': 'string'}, 'end': {'type': 'string'}, 'limit': {'type': 'integer', 'minimum': 1, 'maximum': 1000}}, ['day']),
            ('record_context', '按已知片段ID读取原始ASR、修正和上下文依据，不读取音频。',
             {'day': {'type': 'string'}, 'segment_id': {'type': 'string'}}, ['day', 'segment_id']),
            ('record_report', '读取日报最新或指定版本。pending/过期时须明确说明，不能猜测。',
             {'day': {'type': 'string'}, 'version': {'type': 'integer'}}, ['day']),
            ('record_status', '读取自然日的转写、日报和覆盖缺口状态。', {'day': {'type': 'string'}}, ['day']),
        )
        return [{'type': 'function', 'function': {'name': name, 'description': description,
                 'parameters': {'type': 'object', 'properties': properties, 'required': required, 'additionalProperties': False}}}
                for name, description, properties, required in schemas]

    async def invoke(self, name, args, user_text):
        if not record_intent(user_text):
            raise ValueError('explicit_record_query_required')
        schemas = {row['function']['name']: row['function']['parameters'] for row in self.definitions}
        schema = schemas.get(name)
        if not schema or not isinstance(args, dict) or set(args) - set(schema['properties']) or not set(schema['required']) <= set(args):
            raise ValueError('record_tool_not_allowed')
        for key, value in args.items():
            expected = schema['properties'][key]['type']
            if (expected == 'string' and not isinstance(value, str)) or (expected == 'integer' and type(value) is not int):
                raise ValueError('invalid_record_argument')
        day_value(args['day'])
        return await asyncio.to_thread(self._read, name, args)

    def _read(self, name, args):
        day = args['day']
        if name == 'record_query':
            return self.store.query(**args)
        if name == 'record_report':
            return self.store.report(day, args.get('version'))
        if name == 'record_context':
            row = self.store.context(day, args['segment_id'])
            effective = self.store.effective(row)
            result = {key: effective.get(key) for key in ('id', 'observed_at', 'text', 'raw_asr', 'speaker', 'uncertain', 'state', 'corrections')}
            rows = [{key: self.store.effective(item).get(key) for key in ('id', 'observed_at', 'text', 'speaker', 'uncertain', 'state')} for item in self.store.rows(day)]
            index = next(i for i, item in enumerate(rows) if item['id'] == row['id'])
            result['neighbors'] = rows[max(0, index-1):index+2]
            return result
        rows = self.store.rows(day)
        return {'day': day, 'segments': len(rows), 'states': {state: sum(row['state'] == state for row in rows) for state in ('pending', 'processing', 'completed', 'failed', 'expired')},
                'gaps': self.store.gaps(day), 'report': self.store.job(day), 'missing': day not in self.store.days()}

    @staticmethod
    def spoken(text, result):
        """模型答案仍去除内部标识与机器标签；错误使用确定性回执。"""
        if result.get('state') == 'unavailable':
            return '记录查询暂时失败，无法确认内容，请稍后再试。'
        if result.get('missing'):
            return '没有找到这一天的谈话记录，无法确认当时聊了什么。'
        if result.get('state') in ('pending', 'processing') or result.get('stale'):
            return '日报尚未生成，暂时无法根据日报回答。'
        if 'records' in result and not result['records']:
            return '没有找到符合条件的谈话片段。' + (' 这一天的记录存在缺口。' if result.get('gaps') else '')
        if result.get('records') and all(row.get('state') != 'completed' for row in result['records']):
            return '片段尚未完成转写，暂时无法确认谈话内容。'
        text = re.sub(r'\b[a-f0-9]{32}\b', '', str(text))
        text = re.sub(r'\b(?:speaker-[a-f0-9]+|unknown)\b', '某位参与者', text)
        text = re.sub(r'(?:/[^\s，。；]+)+', '', text)
        if any(row.get('state') != 'completed' for row in result.get('records', [])):
            text += ' 有些片段尚未完成转写，不能据此补全内容。'
        if result.get('gaps'):
            text += ' 这段记录存在缺口，可能不完整。'
        return text.strip()
