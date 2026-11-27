"""显式授权的卧室照明灯实测；生产 Bridge 保持只读，退出时强制关灯。"""

import argparse
import asyncio
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import uuid

import aiohttp

from core.services.home_assistant import HomeAssistantClient, HomeAssistantService
from core.utils.logger import logger


async def discover(client):
    """使用真实区域和设备注册信息，排除同为 light 的屏幕及指示灯。"""
    url = client.base_url.replace('http://', 'ws://').replace('https://', 'wss://') + '/api/websocket'
    async with aiohttp.ClientSession() as session:
        async with session.ws_connect(url, timeout=15) as ws:
            await ws.receive_json()
            await ws.send_json({'type':'auth','access_token':client._token})
            if (await ws.receive_json()).get('type') != 'auth_ok':
                raise RuntimeError('ha_registry_auth_failed')
            registry = {}
            for index, kind in enumerate(('area', 'device', 'entity'), 1):
                await ws.send_json({'id':index,'type':f'config/{kind}_registry/list'})
                response = await ws.receive_json()
                if not response.get('success'):
                    raise RuntimeError('ha_registry_unavailable')
                registry[kind] = response['result']
    areas = {row['area_id']:row['name'] for row in registry['area']}
    bedrooms = {key for key, name in areas.items() if any(word in name.lower() for word in ('卧室','主卧','次卧','客卧','bedroom'))}
    devices = {row['id']:row for row in registry['device']}
    candidates = []
    for entity in registry['entity']:
        device = devices.get(entity.get('device_id'), {})
        area = entity.get('area_id') or device.get('area_id')
        name = entity.get('name') or entity.get('original_name') or ''
        if (entity['entity_id'].startswith('light.') and area in bedrooms
                and not entity.get('disabled_by') and not entity.get('entity_category')
                and 'light' in (device.get('model') or '').lower()
                and not any(word in name.lower() for word in ('指示','屏幕','indicator','display'))):
            state = await client.state(entity['entity_id'])
            if state.get('state') in ('on','off') and not state.get('attributes',{}).get('assumed_state'):
                candidates.append((entity['entity_id'], areas[area]))
    if len(candidates) != 1:
        raise ValueError('expected_one_unambiguous_bedroom_lighting_entity')
    return candidates[0]


class ScopedClient(HomeAssistantClient):
    def __init__(self, base_url, token, entity_id, journal):
        super().__init__(base_url, token)
        self.entity_id, self.journal = entity_id, journal
        self.writes = 0

    async def _request(self, method, path, body=None, params=None):
        if method != 'GET':
            if (method != 'POST' or path not in ('/api/services/light/turn_on','/api/services/light/turn_off')
                    or body != {'entity_id':self.entity_id}):
                raise ValueError('outside_bedroom_light_authorization')
            self.writes += 1
            with self.journal.open('a') as output:
                output.write(json.dumps({'at':datetime.now(timezone.utc).isoformat(),'action':path.rsplit('/',1)[-1],
                    'entity_ref':hashlib.sha256(self.entity_id.encode()).hexdigest()[:10]})+'\n')
        return await super()._request(method, path, body, params)


async def observed(client, entity_id, expected):
    for _ in range(40):
        state = await client.state(entity_id)
        if state.get('state') == expected and not state.get('attributes',{}).get('assumed_state'):
            return True
        await asyncio.sleep(.25)
    return False


async def run(args):
    os.umask(0o077)
    args.output.mkdir(parents=True, exist_ok=True, mode=0o700)
    base = HomeAssistantClient(os.environ['HA_BASE_URL'], os.environ['HA_TOKEN'])
    entity_id, area = await discover(base)
    (args.output/'cleanup-target.private.json').write_text(json.dumps({'entity_id':entity_id}))
    client = ScopedClient(base.base_url, base._token, entity_id, args.output/'journal.jsonl')
    from main import setup_config
    setup_config()
    from core.ref import set_app
    from core.services.native_bridge import NativeBridgeService
    from core.services.operation_records import OperationRecords
    from core.services.api_server import APIServer
    from types import SimpleNamespace
    bridge = NativeBridgeService(OperationRecords(str(args.output/'operations.db')), lambda:None, evidence='real-ha-bedroom-light')
    home = HomeAssistantService(client, {entity_id:{'name':'卧室台灯','native':False}}, bridge)
    set_app(SimpleNamespace(native_bridge=bridge, home_assistant=home, conversation_tools={}, record_tools=None))
    api = APIServer(host='0.0.0.0', port=args.port)
    session_key = 'agent:xiaoai-doubao:auto-bedroom-' + uuid.uuid4().hex
    request_id = 'bedroom-' + uuid.uuid4().hex
    result = {'evidence':'native-hermes-skill-bridge-real-ha','area':area,
              'entity_ref':hashlib.sha256(entity_id.encode()).hexdigest()[:10], 'audio_played':False}
    touched = False
    try:
        await api.start()
        # 先记清理义务：即使模型请求超时或响应丢失，也必须关灯。
        touched = True
        from core.openai import OpenAIManager
        from core.services.chat_sessions import ChatSessions
        OpenAIManager.initialize_from_config(enabled=True)
        OpenAIManager._history_store = ChatSessions(str(args.output/'chat.db'))
        OpenAIManager._session_key = session_key
        OpenAIManager._timeout = 240
        OpenAIManager._system_prompt = (
            '这是已授权的自动验收，只操作明确指定的一盏卧室台灯，不播报、不调用音箱、不创建自动化或提醒、不修改长期记忆。'
            '加载原生xiaoai-bridge skill，使用其中tool_call device_control，route必须home_assistant。'
            f'本次每条CLI命令前加 OPENXIAOAI_BASE_URL=http://xiaoai-ai:{args.port}，仅本次命令使用测试Bridge。'
            f'session-key用{session_key}，request-id用{request_id}。'
            '只执行一次开灯动作，返回后结束；测试程序负责最后关灯。')
        reply, _ = await OpenAIManager._request_chat_completion(f'请通过HA打开卧室台灯，实体为{entity_id}，只用项目skill的device_control。不要使用其他接口或自行关灯。')
        saved = await OpenAIManager._history_store.load(session_key)
        result.update(hermes_reply=bool(reply), native_session_id=saved.remote_key,
                      on_observed=await observed(client,entity_id,'on'))
        if not result['on_observed'] or client.writes != 1:
            raise RuntimeError('expected_exactly_one_observed_light_on')
        headers = {'Authorization':'Bearer '+os.environ['OPEN_XIAOAI_TOKEN']}
        body = {'arguments':{'entity_id':entity_id,'action':'turn_on','route':'home_assistant'},
                'request_id':request_id,'session_key':session_key,'user_text':'通过HA打开卧室台灯'}
        async with aiohttp.ClientSession(headers=headers) as session:
            async with session.post(f'http://127.0.0.1:{args.port}/api/tools/device_control',json=body) as response:
                duplicate = await response.json()
                result['duplicate_suppressed'] = (response.status==200 and client.writes==1
                    and duplicate.get('result',{}).get('data',{}).get('duplicate_count')==1)
            body['arguments']['action'] = 'turn_off'
            async with session.post(f'http://127.0.0.1:{args.port}/api/tools/device_control',json=body) as response:
                result['conflicting_request_rejected'] = response.status==400 and client.writes==1
        result['passed'] = all(result.get(key) for key in ('hermes_reply','on_observed','duplicate_suppressed','conflicting_request_rejected'))
    except BaseException as exc:
        result.update(passed=False, error=type(exc).__name__)
        if isinstance(exc, (KeyboardInterrupt, SystemExit, asyncio.CancelledError)):
            raise
    finally:
        if touched:
            result['off_observed'] = False
            for _ in range(3):
                try:
                    await asyncio.shield(client.call_service(entity_id,'turn_off',{}))
                    if await asyncio.shield(observed(client,entity_id,'off')):
                        result['off_observed'] = True
                        break
                except Exception:
                    pass
            result['passed'] = result.get('passed',False) and result['off_observed']
        await api.stop()
        # 会话ID仅在私有产物中保存，公开结果不暴露家庭实体和对话正文。
        (args.output/'result.private.json').write_text(json.dumps(result,ensure_ascii=False,indent=2))
        public = {key:value for key,value in result.items() if key!='native_session_id'}
        (args.output/'result.json').write_text(json.dumps(public,ensure_ascii=False,indent=2))
        logger.info(json.dumps(public,ensure_ascii=False), module='LiveBedroom')
    return 0 if result.get('passed') else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--allow-bedroom-light-write', action='store_true', required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--port', type=int, default=9095)
    args = parser.parse_args()
    return asyncio.run(run(args))


if __name__ == '__main__':
    raise SystemExit(main())
