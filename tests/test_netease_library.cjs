'use strict';
const {test} = require('node:test');
const assert = require('node:assert/strict');
const {createLibrary} = require('../scripts/netease_music_library.cjs');
const ok = body => ({status: 200, body: {code: 200, ...body}});
const row = (id, kind='created') => ({id, name: `单${id}`, userId: kind==='created' ? 9 : 8,
  specialType: kind==='liked' ? 5 : 0, trackCount: 230, creator: {nickname: '合成用户'}, cookie: 'SECRET'});

test('先去重分类后分页，上游忽略limit也不漏收藏或重复创建', async () => {
 const api = {login_status: async()=>ok({data: {account:{id:9}}}),
  user_playlist: async()=>ok({playlist: [row(1,'collected'),row(2,'collected'),row(1),row(3,'liked'),row(4)],more:false})};
 const library=createLibrary(api,()=>({MUSIC_U:'SECRET'}));
 const created=await library('playlists',{scope:'created',limit:1,offset:0});
 assert.deepEqual(created.items.map(x=>x.id),['1']); assert.equal(created.more,true);
 const second=await library('playlists',{scope:'created',limit:1,offset:1});
 assert.deepEqual(second.items.map(x=>x.id),['4']); assert.equal(second.more,false);
 const all=await library('playlists',{scope:'all',limit:100});
 assert.equal(all.items.length,4); assert.equal(all.items.find(x=>x.id==='1').scope,'created');
 assert.equal(all.items.find(x=>x.id==='3').scope,'liked');
 assert.ok(!JSON.stringify(all).includes('SECRET')); assert.ok(!JSON.stringify(all).includes('user_id'));
});
test('私人登录过期返回401，公开查询可匿名且保留分页', async () => {
 const api={login_status:async()=>ok({data:{}}),cloudsearch:async args=>ok({result:{playlists:[row(1)],playlistCount:10}}),
  toplist:async()=>ok({list:[row(2)]})};
 const library=createLibrary(api,()=>undefined);
 await assert.rejects(library('playlists'),e=>e.status===401);
 const search=await library('playlist_search',{query:'合成',limit:3,offset:3});
 assert.equal(search.next_offset,4); assert.equal(search.more,true);
 assert.equal((await library('toplists')).items.length,1);
});
test('公开接口收到过期Cookie可重试匿名，私人接口不静默降级', async()=>{
 let attempts=[];
 const api={cloudsearch:async args=>{attempts.push(Boolean(args.cookie));return args.cookie?{body:{code:301}}:ok({result:{playlists:[]}});},
  login_status:async()=>({body:{code:301}})};
 const library=createLibrary(api,()=>({MUSIC_U:'SECRET'}));
 await library('playlist_search',{query:'合成'}); assert.deepEqual(attempts,[true,false]);
 await assert.rejects(library('playlists'),e=>e.status===401);
});
test('长歌单按页预检完整权限，试用/删除/不安全流跳过且不返回URL',async()=>{
 let calls=[];
 const api={playlist_detail:async()=>ok({playlist:row(1)}),
  playlist_track_all:async args=>{calls.push(args);return ok({songs:[1,2,3,4].map(id=>({id,name:`歌${id}`}))});},
  song_url_v1:async args=>ok({data:[{id:1,code:200,url:'https://cdn.test/private?token=SECRET'},
   {id:2,code:200,url:'https://cdn.test/a',freeTrialInfo:{}},{id:3,code:404},{id:4,code:200,url:'file:///bad'}]})};
 const library=createLibrary(api,()=>({MUSIC_U:'SECRET'}));
 const result=await library('playlist_tracks',{playlist_id:'1',offset:100,limit:100,ready:1});
 assert.equal(result.more,true); assert.equal(result.next_offset,200); assert.equal(calls[0].offset,100);
 assert.deepEqual(result.tracks.map(x=>x.playable),[true,false,false,false]);
 assert.equal(result.tracks[1].unavailable_reason,'trial_only'); assert.ok(!JSON.stringify(result).includes('SECRET'));
 const meta=await library('playlist_tracks',{playlist_id:'1',limit:0});assert.deepEqual(meta.tracks,[]);assert.equal(calls.length,1);
});
test('空歌单/错误/坏参数与分页停滞有明确结果',async()=>{
 const api={playlist_detail:async()=>ok({playlist:{...row(1),trackCount:0}}),
  playlist_track_all:async()=>ok({songs:[]}),login_status:async()=>ok({data:{account:{id:9}}}),
  user_playlist:async()=>ok({playlist:[row(1)],more:true})};
 const library=createLibrary(api,()=>({MUSIC_U:'SECRET'}));
 assert.deepEqual((await library('playlist_tracks',{playlist_id:'1'})).tracks,[]);
 await assert.rejects(library('playlist_tracks',{playlist_id:'x'}),e=>e.status===400);
 await assert.rejects(library('toplists',{limit:101}),e=>e.status===400);
 await assert.rejects(library('playlists'),e=>e.message==='netease_pagination_stalled');
});
