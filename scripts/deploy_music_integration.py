"""音乐发布的服务器内配置步骤；只输出阶段结果，凭据留在私有文件内。"""
import argparse
import asyncio
import json
import os
from pathlib import Path
import re
import shutil
import shlex

import aiohttp


TARGET = 'media_player.xiaoai_bridge_lx06'


def private_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n')
    path.chmod(0o600)


async def run(args):
    release = Path(args.release)
    env = Path(args.services_env)
    values = {}
    for line in env.read_text().splitlines():
        key, separator, value = line.partition('=')
        if separator and re.fullmatch(r'[A-Z_][A-Z0-9_]*', key.strip()):
            values[key.strip()] = ' '.join(shlex.split(value, comments=True))
    if not all(values.get(k) for k in ('OPEN_XIAOAI_TOKEN', 'HA_BASE_URL', 'HA_TOKEN')):
        raise RuntimeError('runtime_credentials_missing')
    if args.phase == 'prepare':
        release.chmod(0o700)
        old = json.loads(Path(args.previous_compose).read_text())
        private_json(release / 'docker-compose.before.json', old)
        old['services']['bridge']['image'] = 'xiaoai-ai:music-20261104'
        ports = old['services']['bridge'].setdefault('ports', [])
        if not any(str(item.get('published')) == '9092' for item in ports):
            ports.append({'mode': 'ingress', 'host_ip': '192.168.1.2',
                          'target': 9092, 'published': '9092', 'protocol': 'tcp'})
        private_json(release / 'docker-compose.json', old)
        backup = release / 'rollback'
        backup.mkdir(mode=0o700, exist_ok=True)
        if not (backup / 'env.services').exists():
            shutil.copy2(env, backup / 'env.services')
            (backup / 'env.services').chmod(0o600)
        print(json.dumps({'prepared': True, 'production_changed': False}))
        return
    if args.phase == 'install':
        target = Path(args.ha_config) / 'custom_components/xiaoai_bridge'
        backup = release / 'rollback/xiaoai_bridge'
        if target.exists() and not backup.exists():
            shutil.copytree(target, backup)
        target.parent.mkdir(exist_ok=True)
        shutil.copytree(release / 'ha/custom_components/xiaoai_bridge', target, dirs_exist_ok=True)
        original = env.read_text()
        updated = re.sub(r'^MUSIC_ENABLE=.*$', 'MUSIC_ENABLE=1', original, flags=re.M)
        if updated == original and not re.search(r'^MUSIC_ENABLE=', original, flags=re.M):
            updated = original.rstrip() + '\nMUSIC_ENABLE=1\n'
        temporary = env.with_suffix('.music-tmp')
        temporary.write_text(updated)
        temporary.chmod(0o600)
        os.replace(temporary, env)
        print(json.dumps({'installed': True, 'restart_required': True}))
        return

    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=35)) as session:
        async def ha(method, path, body=None, *, missing_ok=False):
            async with session.request(method, values['HA_BASE_URL'].rstrip('/') + path, json=body,
                        headers={'Authorization': 'Bearer ' + values['HA_TOKEN']}, allow_redirects=False) as response:
                if missing_ok and response.status == 404:
                    return None
                if response.status >= 300:
                    raise RuntimeError('ha_request_failed')
                return await response.json()
        async def ma(command, **kwargs):
            async with session.post('http://music-assistant:8095/api', json={
                    'message_id': 'music-deploy', 'command': command, 'args': kwargs}, allow_redirects=False) as response:
                if response.status != 200:
                    raise RuntimeError('ma_request_failed')
                return await response.json()
        async def bridge(path, body=None):
            base = values.get('OPENXIAOAI_BASE_URL', 'http://xiaoai-ai:9092').rstrip('/')
            async with session.request('POST' if body is not None else 'GET', base + path, json=body,
                        headers={'Authorization': 'Bearer ' + values['OPEN_XIAOAI_TOKEN']}, allow_redirects=False) as response:
                if response.status != 200:
                    raise RuntimeError('bridge_request_failed')
                return await response.json()
        if args.phase == 'preflight':
            entries = await ha('GET', '/api/config/config_entries/entry')
            target = await ha('GET', '/api/states/' + TARGET, missing_ok=True)
            configs = await ma('config/providers')
            players_config = next((config for config in configs if config['domain'] == 'hass_players'), None)
            if players_config:
                current = await ma('config/providers/get', instance_id=players_config['instance_id'])
                if current.get('values', {}).get('players', {}).get('value') != [TARGET]:
                    raise RuntimeError('existing_ha_players_provider_requires_review')
            results = await ma('music/search', search_query='夜曲', media_types=['track'], limit=3)
            tracks = [track for track in results.get('tracks', [])
                      if track.get('uri', '').startswith('netease_bridge://track/')]
            health = await bridge('/api/health')
            report = {'ha_admin_api_accessible': True, 'target_entity_exists': target is not None,
                      'existing_bridge_entries': sum(entry['domain'] == 'xiaoai_bridge' for entry in entries),
                      'ma_ha_plugin_present': any(config['domain'] == 'hass' for config in configs),
                      'ma_player_provider_present': players_config is not None,
                      'netease_search_results': len(tracks), 'bridge_health_accessible': isinstance(health, dict),
                      'write_calls': 0, 'playback_calls': 0}
            private_json(release / 'preflight-report.json', report)
            if not tracks:
                raise RuntimeError('netease_search_unavailable')
            if target is not None and not report['existing_bridge_entries']:
                raise RuntimeError('target_entity_already_in_use')
            print(json.dumps(report))
        elif args.phase == 'configure':
            entries = await ha('GET', '/api/config/config_entries/entry')
            existing = next((entry for entry in entries if entry['domain'] == 'xiaoai_bridge'), None)
            if existing is None:
                flow = await ha('POST', '/api/config/config_entries/flow', {'handler': 'xiaoai_bridge', 'show_advanced_options': False})
                result = await ha('POST', '/api/config/config_entries/flow/' + flow['flow_id'], {
                    'bridge_url': 'http://192.168.1.2:9092', 'token': values['OPEN_XIAOAI_TOKEN'],
                    'entity_id': TARGET, 'music_assistant_url': 'http://192.168.1.2:8095'})
                if result.get('type') != 'create_entry':
                    raise RuntimeError('ha_entry_creation_failed')
                private_json(release / 'ha-entry.json', {'created': True, 'entry_id': result['result']['entry_id']})
            configs = await ma('config/providers')
            for domain, configuration in (
                ('hass', {'url': values['HA_BASE_URL'], 'token': values['HA_TOKEN'], 'verify_ssl': True,
                          'power_controls': [], 'mute_controls': [], 'volume_controls': []}),
                ('hass_players', {'players': [TARGET]}),
            ):
                match = next((config for config in configs if config['domain'] == domain), None)
                if match and domain == 'hass_players':
                    existing_config = await ma('config/providers/get', instance_id=match['instance_id'])
                    if existing_config.get('values', {}).get('players', {}).get('value') != [TARGET]:
                        raise RuntimeError('existing_ha_players_provider_requires_review')
                if match:
                    # 复用已有 HA Plugin，不替换它的鉴权或控制配置。
                    continue
                await ma('config/providers/save', provider_domain=domain, values=configuration)
            print(json.dumps({'ha_integration_configured': True, 'ma_target': TARGET, 'playback_calls': 0}))
        elif args.phase == 'verify':
            state = await ha('GET', '/api/states/' + TARGET)
            results = await bridge('/api/music/search', {'query': '夜曲'})
            device = await bridge('/api/music/device/status')
            player = await ma('players/get', player_id=TARGET)
            report = {'ha_entity': state['entity_id'], 'ha_state': state['state'],
                      'search_results': len(results.get('results', [])),
                      'device_status': device.get('data', {}).get('status'),
                      'ma_player_available': bool(player and player.get('available')), 'playback_calls': 0}
            private_json(release / 'silent-production-report.json', report)
            if not report['search_results'] or not report['ma_player_available']:
                raise RuntimeError('music_not_ready')
            print(json.dumps(report))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('phase', choices=['prepare', 'preflight', 'install', 'configure', 'verify'])
    parser.add_argument('--release', required=True)
    parser.add_argument('--services-env', required=True)
    parser.add_argument('--previous-compose')
    parser.add_argument('--ha-config')
    try:
        asyncio.run(run(parser.parse_args()))
    except Exception as exc:
        print(json.dumps({'deployment': 'failed', 'error_type': type(exc).__name__}))
        raise SystemExit(1)
