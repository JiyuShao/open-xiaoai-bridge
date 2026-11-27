// 在网易云 API 容器中运行：密钥只在服务器内传给 MA 的 secure_string 配置项。
'use strict';
const fs = require('node:fs');

async function main() {
  const base = process.env.MUSIC_ASSISTANT_URL || 'http://music-assistant:8095';
  async function command(name, args = {}) {
    const response = await fetch(base + '/api', {method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({message_id: 'bridge-setup', command: name, args}),
      signal: AbortSignal.timeout(45000)});
    if (!response.ok) throw new Error('ma_command_failed');
    return response.json();
  }
  const token = fs.readFileSync('/app/data/adapter-token', 'utf8').trim();
  const configs = await command('config/providers');
  const existing = configs.find(item => item.domain === 'netease_bridge');
  await command('config/providers/save', {
    provider_domain: 'netease_bridge', ...(existing ? {instance_id: existing.instance_id} : {}),
    values: {api_url: 'http://netease-cloud-music-api:3000', adapter_token: token},
  });
  await command('config/core/save', {domain: 'streams', values: {publish_ip: '192.168.1.2', publish_port: 8097}});
  const results = await command('music/search', {search_query: '夜曲', media_types: ['track'], limit: 3});
  const rows = (results.tracks || []).filter(item => item.provider === 'netease_bridge');
  if (!rows.length) throw new Error('no_provider_search_result');
  console.log(JSON.stringify({provider: 'netease_bridge', search_results: rows.length,
                            opaque_ids: rows.every(row => /^netease_bridge:\/\/track\/[0-9]+$/.test(row.uri))}));
}
main().catch(() => { console.error('music_assistant_setup_failed'); process.exitCode = 1; });
