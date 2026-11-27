# 歌单、榜单与队列

先用 `tool_list` 确认当前服务器已部署的工具；参数以实际返回 schema 为准。
所有音乐默认经 Bridge → HA → Music Assistant 编排。MA 不可用或账号无权限时报告失败，等待用户指示，不自动切换原生音源。

## 单曲与播放请求

按用户的曲名、歌手和版本用 `music_search` 搜索，将返回的 `track_id` 原样传给
`music_play`。核对原唱、翻唱和伴奏版本，有歧义先让用户选择。
“随便放点音乐”依据上下文或已知偏好选曲，无偏好时选一首适合场景的音乐。
`enqueue=replace/play` 替换并播放；`add/next` 只入队，立即切歌使用 `music_next`。
上一首、暂停、继续、停止分别用 `music_previous/pause/resume/stop`。
语音轮中的继续、上一首和下一首也等待回复结束后提交，并交出当前对话；
暂停、停止及只入队请求不启动音乐。工具失败时说明实际错误，不自动换成原生指令。
语音轮返回 `prepared` 时仅说“准备播放”，由 Bridge 在最终反馈后提交；
独立文字请求可能直接提交，按实际返回状态反馈。

## 查找与选择

1. 用户未指定公开来源时，用 `music_playlist_find {"query":"歌单名称"}`。
   它先匹配当前账号歌单，无匹配才搜索公开歌单；返回 `unique_match`、`needs_selection`
   或 `no_match`。`needs_selection` 时读名称及创建者，请用户选择，收到明确选择再播放。
   “我喜欢的歌单”“我喜欢的音乐”“喜欢的歌单”是当前账号的特殊 `liked` 分类，直接读取该分类，
   不把这些词当作公开歌单关键词搜索。用户问“我喜欢的歌单里有什么歌”时，
   先用 `music_playlists {"scope":"liked"}`，再将返回的 `playlist_id` 传给
   `music_playlist_tracks`。查看内容只调用读取工具，不触发播放。
2. 明确搜索其他公开歌单时用 `music_playlist_search`；`offset` 可翻页，每页最多三个候选。
   原样保留返回的 `number` 和 `playlist_id` 对应关系，当前选择请求不重新搜索或重排编号。
   多个明确候选先澄清，不能把第一个候选当作用户选择。查询结果变化时重新确认。
3. 用户要查看个人歌单时用 `music_playlists`，scope 为 `created/collected/liked/all`；
   根据 `more/next_offset` 继续分页。语音每轮最多介绍三个候选，剩余结果待用户要求。
   网易云收藏与 MA 收藏分离，读取不会复制到 MA 收藏或修改网易云歌单。
4. 榜单用 `music_toplists`；榜单歌曲用 `music_toplist_tracks {"toplist_id":"返回ID"}`。
   榜单名称、歌曲和顺序均来自工具；未指定哪个榜单时先询问。不可自行编造排名。
   普通歌单歌曲用 `music_playlist_tracks`。两者均支持 offset/limit 分页。
5. 登录失效时提示重新登录；用户明确要公开搜索/榜单时仍可尝试公开工具。
   权限不足、服务错误或没有可播放内容时反馈结果，等待用户指示，不切换音源。

## 播放与控制

明确选择歌单或榜单后，用 `music_playlist_play {"playlist_id":"返回ID","enqueue":"replace"}`。
默认替换队列、按序播放一次，并重置旧随机/循环；明确要求追加用 add，下一首播放用 next。
服务端先分页检查完整播放权限，再分批入队；试听、下架、无权限的歌曲会跳过。
准备失败保留旧队列。准备期间的新控制请求可取消尚未提交的旧替换；已受理的部分
按实际 submitted_count/confirmation 反馈，不宣称整体取消或全单已在音箱播放。

`music_queue` 分页读取队列；`music_shuffle {"enabled":true}` 设置随机；
`music_repeat {"mode":"off|one|all"}` 设置不循环、单曲循环或列表循环。
模式变更和入队受理均是 MA 的回执，音箱播放状态另外从 `music_status.device` 读取。
不可播放与跳过情况集中简短反馈，避免逐首播报错误。连续取流失败由 MA 原生重试上限停止；
异常后查询状态并说明，避免后台持续重发。输出或播报只包含元数据、跳过统计和可确认状态。

原生 MA 界面也可浏览网易云分类及“下一页”文件夹；Hermes 统一使用上述 Bridge 工具。

## 音量与播放证据

使用 `tool_call music_status '{}'` 读取 `queue` 与 `device` 两组状态；
专用 CLI `music_status` 只查询设备，结果在 `data` 中。
MA 队列受理和实际音箱出声分开解释；设备状态未知不能当作已停播。
HA Bridge 播放器可能在底层媒体状态未知时显示 idle，应同时检查其
`xiaoai_media_status`，必要时通过 `ha_state` 交叉核对原 Xiaomi 播放器及观测时间。

绝对音量使用 `music_volume {"volume_level":0.2}`；相对音量使用
`music_volume_relative {"delta":0.05}`，负数表示调小，0.05 表示 5 个百分点。
音量影响音乐和助手播报；`volume_level` 为 0…1，缺失代表未知，不能解释成静音。
相对调整依赖实际读值，未知时会拒绝；`confirmation=verified` 才说已核实设置完成。
