"""在 MA 容器内验证真实源/队列/音频流；唯一播放器为临时虚拟接收器。"""
import asyncio
import json
import uuid
import aiohttp


progress = {'phase': 'start'}


async def main():
    base = 'http://127.0.0.1:8095'
    player = 'ma_xiaoai_validation_' + uuid.uuid4().hex[:10]
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=45)) as session:
        async def command(name, **args):
            progress['phase'] = name
            async with session.post(base + '/api', json={'message_id': uuid.uuid4().hex,
                                    'command': name, 'args': args}) as response:
                if response.status != 200:
                    raise RuntimeError('ma_command_failed:' + name)
                return await response.json()
        await command('builtin_player/register', player_name='小爱音乐静默测试（临时）', player_id=player)
        try:
            result = await command('music/search', search_query='夜曲', media_types=['track'], limit=3)
            tracks = [row['uri'] for row in result['tracks'] if row['uri'].startswith('netease_bridge://track/')]
            assert tracks
            await command('player_queues/play_media', queue_id=player, media=tracks[0], option='replace')
            for attempt in range(100):
                observed = await command('players/get', player_id=player)
                if observed.get('current_media'):
                    break
                await asyncio.sleep(.1)
            else:
                raise RuntimeError('ma_command_failed:prepare_virtual_media')
            await command('builtin_player/update_state', player_id=player,
                          state={'powered': True, 'playing': True, 'paused': False, 'position': 0, 'volume': 6, 'muted': False})
            # 只拉取字节并丢弃，不调用任何系统播放器，不注册 HA 实体。
            progress['phase'] = 'read_virtual_audio'
            async with session.get(base + '/builtin_player/flow/' + player + '.mp3') as audio:
                assert audio.status == 200
                audio_bytes = 0
                async with asyncio.timeout(40):
                    while audio_bytes < 8192:
                        chunk = await audio.content.read(8192)
                        if not chunk:
                            break
                        audio_bytes += len(chunk)
                assert audio_bytes > 2048  # 排除只有 ID3/WAV 头、实际没有音频帧的情况。
            before = await command('player_queues/get', queue_id=player)
            await command('player_queues/play_media', queue_id=player, media=tracks[-1], option='add')
            await command('player_queues/play_media', queue_id=player, media=tracks[0], option='next')
            after = await command('player_queues/get', queue_id=player)
            items = await command('player_queues/items', queue_id=player)
            assert len(items) == 3
            assert after['current_index'] == before['current_index']
            await command('player_queues/pause', queue_id=player)
            await command('player_queues/next', queue_id=player)
            await command('player_queues/previous', queue_id=player)
            await command('player_queues/stop', queue_id=player)
            print(json.dumps({'real_source': True, 'ma_stream_bytes': audio_bytes,
                              'queue_items': len(items), 'enqueue_did_not_skip': True,
                              'transport': 'MA builtin virtual receiver', 'speaker_calls': 0}))
        finally:
            failed_phase = progress['phase']
            await command('player_queues/clear', queue_id=player)
            await command('builtin_player/unregister', player_id=player)
            await command('config/players/remove', player_id=player)
            progress['phase'] = failed_phase


if __name__ == '__main__':
    try:
        asyncio.run(main())
    except Exception as exc:
        # 不输出上游正文、异常堆栈或临时播放地址。
        print(json.dumps({'validation': 'failed', 'error_type': type(exc).__name__, 'step': progress['phase']}))
        raise SystemExit(1)
