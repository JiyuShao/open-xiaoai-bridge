// 只读音乐库边界：凭据与取流地址始终留在 API 服务内。
'use strict';
class LibraryError extends Error {
  constructor(code, status = 503) { super(code); this.status = status; }
}
const number = (value, fallback, max) => {
  const result = Number(value ?? fallback);
  if (!Number.isSafeInteger(result) || result < 0 || result > max) throw new LibraryError('invalid_page', 400);
  return result;
};
const text = value => String(value || '').slice(0, 256);
const playlist = (row, scope) => ({id: String(row.id), name: text(row.name),
  creator: text(row.creator?.nickname), track_count: Number(row.trackCount) || 0, scope});
const track = song => ({id: String(song.id), title: text(song.name),
  artists: (song.ar || song.artists || []).map(a => ({id: String(a.id), name: text(a.name)})),
  album: {id: String((song.al || song.album || {}).id || ''), name: text((song.al || song.album || {}).name)},
  duration: Math.floor((song.dt || song.duration || 0) / 1000)});
function createLibrary(api, readCookie) {
  const cookie = () => { try { return readCookie(); } catch { return undefined; } };
  async function call(method, args) {
    let response;
    try {
      let timer;
      try {
        response = await Promise.race([api[method](args), new Promise((_, reject) => {
          timer = setTimeout(() => reject(new LibraryError('netease_timeout')), 20000);
          timer.unref?.();
        })]);
      } finally { clearTimeout(timer); }
    }
    catch (error) {
      if (error instanceof LibraryError) throw error;
      const code = error?.body?.code || error?.status;
      throw new LibraryError(code === 301 || code === 401 ? 'netease_login_expired' : 'netease_service_unavailable', code === 301 || code === 401 ? 401 : 503);
    }
    const body = response.body || {};
    const code = body.code ?? body.data?.code ?? response.status;
    if (code !== 200) throw new LibraryError(code === 301 || code === 401 ? 'netease_login_expired' : 'netease_unavailable', code === 301 || code === 401 ? 401 : code === 404 ? 404 : 503);
    return body;
  }
  async function publicCall(method, args) {
    try { return await call(method, args); }
    catch (error) {
      if (error.status !== 401 || !args.cookie) throw error;
      return await call(method, {...args, cookie: undefined});
    }
  }
  async function library(action, args = {}) {
    const limit = number(args.limit, 20, 100), offset = number(args.offset, 0, 100000);
    const currentCookie = cookie();
    const slice = (rows, total = rows.length) => ({items: rows.slice(offset, offset + limit), total, offset, limit,
      more: limit > 0 && offset + limit < total, next_offset: limit > 0 && offset + limit < total ? offset + limit : null});
    if (action === 'playlists') {
      const scope = args.scope || 'all';
      if (!['all', 'created', 'collected', 'liked'].includes(scope)) throw new LibraryError('invalid_scope', 400);
      if (!currentCookie) throw new LibraryError('netease_login_expired', 401);
      const status = await call('login_status', {cookie: currentCookie});
      const uid = status.data?.account?.id || status.data?.profile?.userId;
      if (!uid) throw new LibraryError('netease_login_expired', 401);
      // 上游可能忽略 limit；先按 ID 去重、分类，再对分类结果分页。
      const seen = new Map();
      let rawOffset = 0;
      for (let page = 0; page < 100; page++) {
        const result = await call('user_playlist', {uid, limit: 100, offset: rawOffset, cookie: currentCookie});
        const rows = result.playlist || [];
        const before = seen.size;
        for (const row of rows) {
          if (!row?.id) continue;
          const kind = Number(row.specialType) === 5 ? 'liked' : String(row.userId) === String(uid) ? 'created' : 'collected';
          const old = seen.get(String(row.id));
          if (!old || (old.scope === 'collected' && kind !== 'collected')) seen.set(String(row.id), playlist(row, kind));
        }
        if (!result.more) return slice([...seen.values()].filter(row => scope === 'all' || row.scope === scope));
        if (!rows.length || before === seen.size) throw new LibraryError('netease_pagination_stalled');
        rawOffset += rows.length;
      }
      throw new LibraryError('netease_library_too_large');
    }
    if (action === 'playlist_search') {
      if (typeof args.query !== 'string' || !args.query.trim() || args.query.length > 256) throw new LibraryError('invalid_query', 400);
      const body = await publicCall('cloudsearch', {keywords: args.query.trim(), type: 1000, limit, offset, cookie: currentCookie});
      const rows = (body.result?.playlists || []).slice(0, limit).map(row => playlist(row, 'public'));
      const total = body.result?.playlistCount || 0;
      return {items: rows, total, offset, limit, more: offset + rows.length < total && rows.length > 0,
        next_offset: offset + rows.length < total && rows.length > 0 ? offset + rows.length : null};
    }
    if (action === 'toplists') {
      const body = await publicCall('toplist', {cookie: currentCookie});
      return slice((body.list || []).map(row => playlist(row, 'toplist')));
    }
    if (!['playlist_tracks', 'toplist_tracks'].includes(action) || !/^[1-9][0-9]{0,19}$/.test(args.playlist_id || '')) throw new LibraryError('invalid_playlist', 400);
    const id = args.playlist_id;
    const detail = await publicCall('playlist_detail', {id, s: 0, cookie: currentCookie});
    if (!detail.playlist) throw new LibraryError('netease_playlist_not_found', 404);
    const total = Number(detail.playlist.trackCount) || 0;
    let tracks = [];
    if (limit) {
      const result = await publicCall('playlist_track_all', {id, limit, offset, cookie: currentCookie});
      tracks = (result.songs || []).slice(0, limit).map(track);
      // URL 仅用于检查完整播放权限；不下载音频，也不把 URL 返回上层。
      if (String(args.ready) === '1') {
        for (let i = 0; i < tracks.length; i += 50) {
          const streams = await call('song_url_v1', {id: tracks.slice(i, i + 50).map(row => row.id).join(','), level: 'standard', cookie: currentCookie});
          const byId = new Map((streams.data || []).map(row => [String(row.id), row]));
          for (const row of tracks.slice(i, i + 50)) {
            const stream = byId.get(row.id);
            let safe = false;
            try {
              const url = new URL(stream?.url);
              safe = ['http:', 'https:'].includes(url.protocol) && !url.username && !url.password;
            } catch {}
            row.playable = Boolean(safe && stream.code === 200 && !stream.freeTrialInfo);
            if (!row.playable) row.unavailable_reason = stream?.freeTrialInfo ? 'trial_only' : 'unavailable';
          }
        }
      }
    }
    const more = limit > 0 && offset + limit < total;
    return {...playlist(detail.playlist, action === 'toplist_tracks' ? 'toplist' : undefined),
      tracks, total, offset, limit, more, next_offset: more ? offset + limit : null};
  }
  return library;
}
function registerLibrary(app, api, readCookie) {
  const library = createLibrary(api, readCookie);
  for (const [route, action] of [['playlists','playlists'], ['playlists/search','playlist_search'],
      ['playlists/:id','playlist_tracks'], ['toplists','toplists'], ['toplists/:id','toplist_tracks']]) {
    app.get('/bridge/music/' + route, async (req, res) => {
      try { res.json(await library(action, {...req.query, playlist_id: req.params.id})); }
      catch (error) { res.status(error instanceof LibraryError ? error.status : 503).json({error: error instanceof LibraryError ? error.message : 'netease_service_unavailable'}); }
    });
  }
}
module.exports = {createLibrary, registerLibrary, LibraryError};
