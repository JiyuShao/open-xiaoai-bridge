"""原生 Hermes 直连：保留服务端 Agent 和工具轨迹，音箱传输全用替身。"""

import json
from pathlib import Path
import unittest
from unittest.mock import patch

from tests.test_native_wake import application


class HermesNativeTest(unittest.IsolatedAsyncioTestCase):
    async def test_dialect_survives_omitted_metadata_and_one_turn_override(self):
        # 真实故障的元数据序列：第一轮给方言但没给范围，后续 voice={}。
        with application(mixed=True) as (app, _, transport):
            from core.openai import OpenAIManager
            from core.services.tts.router import TTSRouter

            config = app.config.get_app_config('openai')
            config['history_path'] = str(app.config.get_config_path().parent / 'dialect.db')
            OpenAIManager.initialize_from_config(enabled=True)
            voices = iter([
                {'explicit_dialect': 'sichuan'},
                {},
                {'explicit_language': 'en', 'session_preference': False},
                {},
                {'explicit_language': 'zh-cn', 'session_preference': True},
                {},
            ])

            class Response:
                status = 200
                headers = {}
                async def __aenter__(self): return self
                async def __aexit__(self, *_): pass
                async def json(self, **_):
                    return {'choices': [{'message': {'content': json.dumps({
                        'reply': '合成测试回复', 'voice': next(voices),
                    })}}]}

            class Session:
                def __init__(self, **_): pass
                async def __aenter__(self): return self
                async def __aexit__(self, *_): pass
                def post(self, *_args, **_kwargs): return Response()

            recorded = []
            with patch('aiohttp.ClientSession', Session):
                for text in ('接下来用四川话聊天', '今天适合做什么',
                             '这一次用英语', '继续聊', '接下来恢复普通话', '继续聊'):
                    reply, voice = await OpenAIManager.chat_turn(text)
                    await TTSRouter.play(
                        reply, configured_provider='doubao', tts_speaker=None,
                        voice_directive=voice, output_mode='record',
                        request_sink=recorded.append,
                    )

            self.assertEqual(
                [item.get('explicit_dialect') for item in recorded],
                ['sichuan', 'sichuan', None, 'sichuan', None, None],
            )
            self.assertEqual(recorded[2]['explicit_language'], 'en')
            self.assertEqual(recorded[5]['explicit_language'], 'zh-cn')
            await OpenAIManager.start_new_session()
            self.assertNotIn(OpenAIManager._session_key, OpenAIManager._session_voice_directives)
            transport.assert_not_awaited()

    async def test_native_agent_failure_is_not_saved_as_a_successful_reply(self):
        with application(mixed=True) as (app, _, transport):
            from core.openai import OpenAIManager
            config = app.config.get_app_config('openai')
            config['history_path'] = str(app.config.get_config_path().parent/'failed-native.db')
            OpenAIManager.initialize_from_config(enabled=True)
            store = OpenAIManager._history_store
            original = await store.load(OpenAIManager._session_key)
            class Response:
                status = 200
                headers = {'X-Hermes-Session-Id':'failed-session'}
                async def __aenter__(self): return self
                async def __aexit__(self, *_): pass
                async def json(self, **_):
                    return {'choices':[{'finish_reason':'error','message':{'content':'合成的后端失败文字'}}]}
            class Session:
                def __init__(self, **_): pass
                async def __aenter__(self): return self
                async def __aexit__(self, *_): pass
                def post(self, *_args, **_kwargs): return Response()
            with patch('aiohttp.ClientSession', Session):
                with self.assertRaises(RuntimeError):
                    await OpenAIManager._request_chat_completion('合成的失败请求')
            recovered = await store.load(OpenAIManager._session_key)
            self.assertEqual(recovered.messages,[])
            self.assertEqual(recovered.remote_key,original.remote_key)
            transport.assert_not_awaited()

    async def test_native_owns_tools_and_transcript_with_persistent_session_rotation(self):
        with application(mixed=True) as (app, _, transport):
            from core.openai import OpenAIManager
            config = app.config.get_app_config('openai')
            config.update(history_path=str(app.config.get_config_path().parent/'native-chat.db'), api_key='test-api-key')
            OpenAIManager.initialize_from_config(enabled=True)
            store = OpenAIManager._history_store
            saved = await store.load(OpenAIManager._session_key)
            await store.save(saved, [{'role':'user','content':'旧聊天副本'}, {'role':'assistant','content':'旧回复'}])
            requests = []
            class UnusedClientTools:
                @property
                def definitions(self): raise AssertionError('native Hermes owns tools')
                def feedback(self, text): return text
            class Response:
                status = 200
                headers = {'X-Hermes-Session-Id':'native-compressed-session'}
                async def __aenter__(self): return self
                async def __aexit__(self, *_): pass
                async def json(self, **_):
                    return {'choices':[{'message':{'content':json.dumps({
                        'reply':'你好', 'voice':{'explicit_language':'en','session_preference':True}
                    })}}]}
            class Session:
                def __init__(self, **_): pass
                async def __aenter__(self): return self
                async def __aexit__(self, *_): pass
                def post(self, url, **kwargs):
                    requests.append((url, json.loads(json.dumps(kwargs))))
                    return Response()
                def get(self, *_args, **_kwargs): raise AssertionError('no capability adapter')
            with patch('aiohttp.ClientSession', Session):
                reply, voice = await OpenAIManager._request_chat_completion('你好', UnusedClientTools())
                self.assertEqual(reply, '你好')
                self.assertEqual(voice.explicit_language, 'en')
                await OpenAIManager._request_chat_completion('继续')
            first, second = requests[0][1], requests[1][1]
            self.assertNotIn('tools', first['json'])
            self.assertNotIn('tool_choice', first['json'])
            self.assertNotIn('model_options', first['json'])
            self.assertNotIn('reasoning_effort', first['json'])
            self.assertEqual([m['content'] for m in first['json']['messages'] if m['role']!='system'], ['你好'])
            self.assertEqual(first['headers']['X-Hermes-Session-Id'], saved.remote_key)
            self.assertEqual(second['headers']['X-Hermes-Session-Id'], 'native-compressed-session')
            self.assertEqual(second['headers']['X-Hermes-Session-Key'], OpenAIManager._session_key)
            self.assertEqual(second['headers']['Authorization'], 'Bearer test-api-key')
            restored = await store.load(OpenAIManager._session_key)
            self.assertEqual(restored.remote_key, 'native-compressed-session')
            self.assertEqual(len(restored.messages), 6)
            transport.assert_not_awaited()

    async def test_native_plain_text_and_voice_envelopes_are_both_supported(self):
        with application(mixed=True):
            from core.openai import OpenAIManager
            OpenAIManager._protocol = 'hermes_native'
            def result(text):
                return OpenAIManager._extract_response_details({'choices':[{'message':{'content':text}}]})
            self.assertEqual(result('普通中文回复'), ('普通中文回复', None))
            text, voice = result('```json\n{"reply":"早上好","voice":{"explicit_dialect":"sichuan"}}\n```')
            self.assertEqual(text, '早上好')
            self.assertEqual(voice.explicit_dialect, 'sichuan')

    async def test_remote_session_update_does_not_overwrite_a_reset_conversation(self):
        import tempfile
        from core.services.chat_sessions import ChatSessions
        with tempfile.TemporaryDirectory() as root:
            store = ChatSessions(str(Path(root)/'sessions.db'))
            old = await store.load('agent:xiaoai-doubao:default')
            await store.reset(old.key)
            with self.assertRaises(RuntimeError):
                await store.save(old, [{'role':'assistant','content':'过期回复'}], remote_key='late-server-session')
            fresh = await store.load(old.key)
            self.assertNotEqual(fresh.remote_key, 'late-server-session')
            self.assertEqual(fresh.messages, [])


if __name__ == '__main__': unittest.main()
