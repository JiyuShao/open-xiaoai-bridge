# 05: 歌单与音量功能静默验收

Status: completed

**What to build:** 在隔离容器、Mock 服务和 MA 临时播放器中验证完整软件链路，禁止真实音箱发声和家庭设备动作。

**Blocked by:** 02, 03, 04

- [x] 覆盖自建、收藏、“我喜欢的音乐”、公开歌单和榜单查询
- [x] 覆盖分页、三候选限制、稳定编号和多候选澄清
- [x] 覆盖整单替换、追加、下一首、随机／单曲循环／列表循环
- [x] 覆盖不可播放歌曲跳过、全部不可播、连续取流失败及旧队列保留
- [x] 覆盖准备期间新请求取消旧替换
- [x] 覆盖 MA 状态与音箱状态冲突、实际音量回读未知、绝对和相对音量
- [x] 覆盖网易云登录失效、公开接口可用、服务超时和请求去重
- [x] 记录查询成功、命令受理和设备确认三个阶段，测试产物写入临时目录

验收：所有测试通过；播放调用只进入隔离播放器；HA、LX06 和生产网易云账号无副作用。

## 验收证据（2026-11-05）

验证仅覆盖本期 Bridge/Hermes 整单保护；MA 网页保留原生行为，范围已由用户明确确认。
Hermes 使用原生镜像和现有主 skill，未引入文字代理或派生镜像。

### 自动化测试

最终结果：Python 专项73项、Node 5项、原版 MA 7项、原版 HA 4项，合计89项通过；
无跳过、无失败（以上仅指这组专项运行，并非全仓全部测试）。Python/Node 语法检查和
`git diff --check` 同时通过。

| 测试层 | 命令/运行时 | 验证内容 |
| --- | --- | --- |
| 本地 Python | 下述 unittest 命令 | 歌单分类入口、个人优先/歧义澄清、分页和编号、隐私、顺序、取消、去重、音量与状态、HTTP 鉴权及会话边界 |
| Node | `node --test tests/test_netease_library.cjs` | 上游忽略 limit、分类去重后分页、匿名公开接口、失效登录、试听/下架、安全流预检、空数据与分页停滞 |
| 原版 MA | `ghcr.io/music-assistant/server:2.6.0`，`test_netease_ma_runtime.py` | 原生模型、扩展 API 参数注册/注销、浏览分页、收藏分离、原生队列/模式、失败上限、过期地址只刷新一次、整链路 |
| 原版 HA | `homeassistant/home-assistant:2026.9.4`，`test_music_ha_runtime.py` | 真实配置流、固定目标、媒体实体、音量清空、直接模式回读、无队列递归及分页 HTTP 视图 |

```bash
/tmp/xiaoai-test-venv/bin/python -m unittest tests.test_ma_library tests.test_music_service tests.test_music_contract tests.test_music_http tests.test_music_silent_acceptance tests.test_native_bridge_api tests.test_operation_conversation -q
node --test tests/test_netease_library.cjs
```

MA/HA 均为新建的 `--rm --network none` 容器，源码以只读挂载加载；不挂载任何家庭配置、
账号会话或生产私有环境。HTTP 仅在容器回环连接；源 API 与设备均为合成响应。
整链路测试执行当前 Bridge→真实 HTTP→HA 视图→适配器→真实 HTTP 测试分发器→原生
Provider/队列方法，最终音频/播放器出口使用内存替身；这不等于完整 MA 服务或真机有声验收。

205首合成歌单跳过1首不可播，204首按100/100/4分批入队，保留顺序；随机与循环重置只在
首批发生。准备失败不调用替换，新请求取消待提交准备；已提交部分不会冒充整单完成。
HA 端元数据准备并发限制5，8秒内未完成则拒绝且不提交队列，小于 Bridge→HA 的10秒时限；
另测新请求使旧准备失效。连续取流失败测试调用原版 MA 实现，5次加载失败后不向播放器发请求。

查询结果、命令受理与设备确认分开验证：歌曲查询不产生写操作；正常入队只为 accepted_only；
仅合成设备实际音量回读匹配时记录 verified。物理按键读值变化由合成设备验证，未按真实音箱按键。

### 真实服务只读检查

只输出数量和布尔值，没有输出账号 ID、标题、Cookie、Token 或播放地址：

```json
{"personal_count":20,"second_page_count":20,"created_count":17,"collected_count":20,"liked_count":1,"public_search_count":3,"charts_count":20,"track_page_count":5,"private_paging_disjoint":true,"public_without_login":true,"playback_calls":0,"resolve_calls":0}
```

这是只读查询验证，未调用真实取流、播放、切歌、音量、收藏或歌单写入接口。
登录失效、版权和异常分支通过合成响应验证，未改变真实账号以制造错误。

### 产物与发布边界

本机临时目录：

- `/tmp/xiaoai-ma-library-local-tests.log`
- `/tmp/xiaoai-ma-library-node-tests.log`
- `/tmp/xiaoai-ma-library-ma-runtime.log`
- `/tmp/xiaoai-ma-library-ha-runtime.log`
- `/tmp/xiaoai-ma-library-validation.tar.gz`（仅源码与合成测试）

服务器临时源码目录为 `/tmp/xiaoai-ma-library-validation/`；临时容器执行结束即删除。
没有重启、重建或切换生产 Bridge、HA、MA、网易云 API、Hermes，也没有向真实音箱发控制命令。
06 保持 `ready-for-human`；本次不构成部署或真机播放授权。
