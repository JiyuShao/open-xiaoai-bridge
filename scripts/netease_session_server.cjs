// 在 Enhanced API 外补充服务器会话保存；凭据不写日志、不返回给调用者。
'use strict';

const fs = require('node:fs');
const crypto = require('node:crypto');
const path = require('node:path');

function loginCookie(cookies) {
  // 只保存账号鉴权所需字段，忽略 Set-Cookie 属性和其他网站 Cookie。
  if (!cookies || typeof cookies.MUSIC_U !== 'string' || !cookies.MUSIC_U) return null;
  return Object.fromEntries(['MUSIC_U', '__csrf'].filter(k =>
    typeof cookies[k] === 'string' && cookies[k] &&
    cookies[k].length < 16384 && !/[\r\n;]/.test(cookies[k])
  ).map(k => [k, cookies[k]]));
}

async function start() {
  const apiRoot = '/usr/local/lib/node_modules/@neteasecloudmusicapienhanced/api';
  const api = require(apiRoot);
  await require(apiRoot + '/generateConfig')();
  const app = await api.serveNcmApi({ port: process.env.PORT || 3000, checkVersion: false });
  const root = '/app/data';
  const file = path.join(root, 'session.json');
  const tokenFile = path.join(root, 'adapter-token');
  if (!fs.existsSync(tokenFile)) fs.writeFileSync(tokenFile, crypto.randomBytes(32).toString('hex'), {mode: 0o600, flag: 'wx'});
  const adapterToken = fs.readFileSync(tokenFile, 'utf8').trim();
  const secret = crypto.randomBytes(32);
  const proof = (cookie, expires) => crypto.createHmac('sha256', secret)
    .update(JSON.stringify(cookie) + ':' + expires).digest('hex');
  const authenticated = async cookie => {
    if (!cookie?.MUSIC_U) return false;
    try {
      const response = await api.login_status({cookie});
      return Boolean(response.body?.data?.account?.id);
    } catch { return false; }
  };

  app.get('/bridge/session', (req, res) => {
    res.set('Cache-Control', 'no-store');
    res.set('Content-Security-Policy', "default-src 'none'; form-action 'self'; frame-ancestors 'none'");
    const cookie = loginCookie(req.cookies);
    if (!cookie?.MUSIC_U) return res.status(409).send('当前浏览器没有登录 Cookie。请在同一个浏览器完成扫码登录。');
    const expires = Date.now() + 5 * 60 * 1000;
    res.type('html').send('<!doctype html><meta charset="utf-8"><title>保存网易云登录</title>' +
      '<h1>保存网易云登录到服务器</h1><p>仅保存在该应用 data/session.json，权限 600。不显示账号或 Cookie。</p>' +
      '<form method="post" action="/bridge/session/save"><input type="hidden" name="expires" value="' + expires +
      '"><input type="hidden" name="proof" value="' + proof(cookie, expires) +
      '"><button>保存登录到服务器</button></form>');
  });

  app.post('/bridge/session/save', async (req, res) => {
    res.set('Cache-Control', 'no-store');
    const origin = req.headers.origin;
    if (!origin || origin !== req.protocol + '://' + req.headers.host) return res.sendStatus(403);
    const cookie = loginCookie(req.cookies);
    const expires = Number(req.body?.expires);
    const supplied = String(req.body?.proof || '');
    if (!cookie?.MUSIC_U || !Number.isSafeInteger(expires) || expires < Date.now() ||
        expires > Date.now() + 5 * 60 * 1000 || !/^[a-f0-9]{64}$/.test(supplied) ||
        !crypto.timingSafeEqual(Buffer.from(supplied), Buffer.from(proof(cookie, expires)))) return res.sendStatus(403);
    if (!await authenticated(cookie)) return res.status(401).send('登录已失效，请重新扫码。');
    try {
      const temporary = file + '.' + crypto.randomUUID();
      fs.writeFileSync(temporary, JSON.stringify({cookie}), {mode: 0o600, flag: 'wx'});
      fs.renameSync(temporary, file);
      return res.type('html').send('<!doctype html><meta charset="utf-8"><title>登录已保存</title><h1>登录已保存到服务器</h1><p>可以关闭此页面。账号与 Cookie 未显示。</p>');
    } catch { return res.status(503).send('服务器保存失败，登录信息未输出。'); }
  });

  app.get('/bridge/session/status', async (_req, res) => {
    res.set('Cache-Control', 'no-store');
    try {
      const {cookie} = JSON.parse(fs.readFileSync(file, 'utf8'));
      res.json({saved: true, authenticated: await authenticated(cookie)});
    } catch { res.json({saved: false, authenticated: false}); }
  });

  // 服务器间鉴权与浏览器登录分离；Cookie 永不返回给 MA/HA/模型。
  app.use('/bridge/music', (req, res, next) => {
    res.set('Cache-Control', 'no-store');
    const supplied = Buffer.from(req.headers.authorization || '');
    const expected = Buffer.from('Bearer ' + adapterToken);
    if (supplied.length !== expected.length || !crypto.timingSafeEqual(supplied, expected)) return res.sendStatus(401);
    next();
  });
  const session = () => {
    const cookie = loginCookie(JSON.parse(fs.readFileSync(file, 'utf8')).cookie);
    if (!cookie?.MUSIC_U) throw new Error('session_unavailable');
    return cookie;
  };
  app.get('/bridge/music/status', async (_req, res) => {
    try { res.json({authenticated: await authenticated(session())}); }
    catch { res.json({authenticated: false}); }
  });
  const track = song => ({
    id: String(song.id), title: String(song.name || '').slice(0, 256),
    artists: (song.ar || song.artists || []).map(a => ({id: String(a.id), name: String(a.name || '').slice(0, 256)})),
    album: {id: String((song.al || song.album || {}).id || ''), name: String((song.al || song.album || {}).name || '').slice(0, 256)},
    duration: Math.floor((song.dt || song.duration || 0) / 1000),
  });
  require('./netease_music_library.cjs').registerLibrary(app, api, () => {
    try { return session(); } catch { return undefined; }
  });
  app.get('/bridge/music/search', async (req, res) => {
    const query = req.query.query;
    if (typeof query !== 'string' || !query.trim() || query.length > 256) return res.sendStatus(400);
    try {
      const response = await api.cloudsearch({keywords: query.trim(), type: 1, limit: 20, cookie: (() => { try { return session(); } catch { return undefined; } })()});
      if (response.body?.code !== 200) return res.status(503).json({error: 'netease_search_unavailable'});
      res.json({results: (response.body.result?.songs || []).map(track)});
    } catch { res.status(503).json({error: 'netease_session_or_service_unavailable'}); }
  });
  app.get('/bridge/music/track/:id', async (req, res) => {
    if (!/^[1-9][0-9]{0,19}$/.test(req.params.id)) return res.sendStatus(400);
    try {
      const response = await api.song_detail({ids: req.params.id, cookie: session()});
      const song = response.body?.songs?.[0];
      if (!song) return res.sendStatus(404);
      res.json(track(song));
    } catch { res.status(503).json({error: 'netease_track_unavailable'}); }
  });
  app.get('/bridge/music/resolve/:id', async (req, res) => {
    if (!/^[1-9][0-9]{0,19}$/.test(req.params.id)) return res.sendStatus(400);
    try {
      const response = await api.song_url_v1({id: req.params.id, level: 'standard', cookie: session()});
      const stream = response.body?.data?.[0];
      // 尊重账号和版权权限；不把试听片段伪装成完整歌曲，不尝试解锁或替换音源。
      if (!stream?.url || stream.freeTrialInfo || stream.code !== 200) return res.status(403).json({error: 'netease_track_not_playable'});
      const url = new URL(stream.url);
      if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password) return res.sendStatus(502);
      res.json({url: url.href, type: stream.type || 'unknown'});
    } catch { res.status(503).json({error: 'netease_stream_unavailable'}); }
  });
  app.get('/bridge/music/album/:id', async (req, res) => {
    if (!/^[1-9][0-9]{0,19}$/.test(req.params.id)) return res.sendStatus(400);
    try {
      const response = await api.album({id: req.params.id, cookie: session()});
      const row = response.body?.album;
      if (!row) return res.sendStatus(404);
      res.json({id: String(row.id), name: String(row.name || '').slice(0, 256),
                artists: (row.artists || []).map(a => ({id: String(a.id), name: String(a.name || '').slice(0, 256)}))});
    } catch { res.status(503).json({error: 'netease_album_unavailable'}); }
  });
  app.get('/bridge/music/artist/:id', async (req, res) => {
    if (!/^[1-9][0-9]{0,19}$/.test(req.params.id)) return res.sendStatus(400);
    try {
      const response = await api.artists({id: req.params.id, cookie: session()});
      const row = response.body?.artist;
      if (!row) return res.sendStatus(404);
      res.json({id: String(row.id), name: String(row.name || '').slice(0, 256)});
    } catch { res.status(503).json({error: 'netease_artist_unavailable'}); }
  });
}

module.exports = {loginCookie};
if (require.main === module) start().catch(() => {
  console.error('[NeteaseSession] startup_failed');
  process.exitCode = 1;
});
