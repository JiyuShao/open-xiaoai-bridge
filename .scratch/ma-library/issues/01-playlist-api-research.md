# 01: 核查网易云歌单与榜单读取接口

Status: completed

**What to build:** 在不改变生产配置的前提下，核查当前 `NeteaseCloudMusicApi@4.32.0` 登录会话可用的用户歌单、收藏歌单、“我喜欢的音乐”、公开歌单搜索、榜单列表和榜单详情接口，并记录响应字段、分页、登录失效和权限错误。

**Blocked by:** None

- [x] 只使用现有服务器登录会话或隔离测试会话，不输出 Cookie、Token 或原始播放 URL
- [x] 区分创建歌单、收藏歌单和“我喜欢的音乐”，去重规则可落地
- [x] 确认公开歌单搜索和榜单接口是否无需个人登录
- [x] 记录分页、排序、空结果、下架歌曲和权限错误语义
- [x] 输出供 Provider 使用的最小稳定数据模型与接口映射

验收：研究记录包含可复现的脱敏请求/响应样例和已知限制；不触发播放、不修改网易云内容、不改生产服务。

## 研究结果（2026-11-05）

使用服务器现有 `NeteaseCloudMusicApi@4.32.0` 登录会话，在网易云 API 容器内执行只读探针。
探针只输出状态、字段名和数量；未输出 Cookie、账号 ID、歌单名、原始播放地址或 Token，
未调用取流、播放、收藏或歌单写入接口。

| 需求 | API 方法 | 脱敏结果 | 结论 |
|---|---|---|---|
| 登录状态 | `login_status` | `code=200`，同时有 `account`、`profile` | 会话可用；用户 ID 由服务端内部取得 |
| 当前账号歌单 | `user_playlist(uid, limit, offset)` | 传入 limit=20 仍返回 57 条，`more=false`；单项含 `id/name/userId/subscribed/trackCount/specialType` | 上游可能忽略 limit；服务端先读完整歌单元数据、去重分类后再分页 |
| 歌单详情 | `playlist_detail(id)` | 返回 `playlist.trackIds`、可见 `tracks`、`trackCount`、`creator` | 只作为元数据和计数；歌曲分页使用下项 |
| 歌单歌曲 | `playlist_track_all(id, limit, offset)` | `code=200`，返回 `songs` 与 `privileges` | 请求 limit=5 实收5条；无 total/more；总数取详情 trackCount |
| 公开歌单搜索 | `cloudsearch(keywords, type=1000, limit, offset)` | `result.playlists`、`playlistCount` | 不依赖个人歌单分类；结果字段与账号歌单可统一 |
| 榜单列表 | `toplist()` | 65 条，单项含 `id/name/trackCount/updateFrequency` | 可列榜单，名称和排名以返回值为准 |
| 榜单歌曲 | `playlist_detail(id)` 或 `playlist_track_all` | 首个榜单探针返回 100 首及 `trackIds` | 榜单按歌单 ID 复用详情和分页接口 |
| “我喜欢的音乐” | `user_playlist` 中 `specialType=5` | 与普通创建歌单同一列表模型 | 不使用 `playlist_mylike`；该方法返回动态事件流，不是歌曲列表 |

分类规则：`specialType=5` 为“我喜欢的音乐”；`userId=当前用户` 且不是该特殊类型为
“我创建的”；其余为“我收藏的”。合并 `scope=all` 时按歌单 ID 去重，优先保留创建分类。
本次脱敏分类计数为 1 个“我喜欢的音乐”、17 个创建、39 个收藏，服务端账号未输出。
补充匿名探针确认：不带个人 Cookie 时，`cloudsearch(type=1000)` 返回 `code=200` 和公开歌单计数，
`toplist()` 返回 `code=200` 和 65 个榜单；个人歌单与歌曲详情仍使用已登录会话。
公开搜索返回的字段统一为 `id/name/creator/trackCount/subscribed`，不把完整歌曲一次塞入
Hermes。空页返回 `items=[]、more=false`；个人登录失效由库接口返回 `401`，服务异常返回 `503`；公开接口在 Cookie 失效时可匿名重试。
歌曲完整播放权限由 `song_url_v1` 的 `url/code/freeTrialInfo` 在服务端判断，公开输出只有
`playable` 与 `unavailable_reason`；实际 `resolve` 仍以 `403` 拒绝无完整播放权限。

上游接口排序保持返回顺序；榜单顺序与歌曲顺序不由模型重排。个人元数据全量读取仅用于稳定分类分页，
歌曲仍按页读取；上游分页重复或停滞会显式失败。

脱敏复现样例（ID 和标题均为合成数据，凭据由服务端内部读取）：

```text
GET /bridge/music/playlists?scope=created&limit=20&offset=20
GET /bridge/music/playlists/search?query=纯音乐&limit=3&offset=0
GET /bridge/music/playlists/101?limit=100&offset=100&ready=1
```

```json
{"tracks":[{"id":"102","title":"合成歌曲","playable":false,"unavailable_reason":"trial_only"}],"offset":100,"limit":100,"total":230,"more":true,"next_offset":200}
```

真实版权不足、下架及失效登录没有通过改动账号来制造；这些分支以合成响应验证。
`ready=1` 只请求权限/流地址元数据，不下载音频；URL 在服务端丢弃。

Provider 最小模型：歌单 `playlist_id、name、owner、track_count、scope`；歌曲沿用现有
`track_id=netease_bridge://track/<id>` 与标题、歌手、专辑元数据。原始 URL 只在服务端取流。

## Comments

设计依据：`.scratch/ma-library/spec.md`。
