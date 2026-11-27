# 小爱音箱音乐链路

网易云音乐源和 Music Assistant 已接通；Bridge/HA 已完成生产切换和静默验证。当前没有向真实音箱提交音乐播放。

## 数据流

```text
Hermes → Bridge 音乐工具 → HA 音乐编排入口 → MA 原生队列
  → MA 自带 hass_players → media_player.xiaoai_bridge_lx06
  → Bridge /api/music/device/* → LX06

MA netease_bridge 音乐源 → 独立网易云 API → 网易云账号允许播放的歌曲
```

Music Assistant 2.6.0 没有内置网易云音乐源。本项目通过只读目录挂载加载
`music_assistant/providers/netease_bridge/`，复用原版 MA 镜像、自带队列、转码和
`hass_players`。Hermes 镜像、官方 Xiaomi 集成、原 Xiaomi 实体和音箱固件均不修改。

Bridge 的高层音乐接口只提交 MA 队列，HA 实体只调用 `/api/music/device/*`。
设备回调不会再次入队。搜索仅返回 `netease_bridge://track/<id>` 与歌名、歌手、专辑，
模型、工具记录和持久化操作库不保存临时播放地址。

`replace/play` 立即播放；`add/next` 只入队，独立 `music_next` 才切歌。
语音对话中立即播放先准备，最终反馈成功后才提交；反馈取消会留下未提交审计。
独立 HTTP 工具调用直接提交，不等待不存在的语音反馈。音乐唤醒暂停后，退出会话
先清理播报和恢复采音，再最多恢复一次；恢复失败不自动重放。MA 根据原队列位置恢复音频。

临时 URL 在 MA 服务端按需解析；401/403/404/410 时最多重新解析一次。
已经发出音频后出错不从头重放。账号无完整播放权限或只有试听时明确拒绝，保持原音源。
MA 受理命令只记为 `accepted`；Bridge 设备状态回读失败或未知协议为 `unknown`。
HA 集成在连接可用但媒体状态未知时显示可用的 `idle`，并附加
`xiaoai_media_status=unknown`，避免 MA 原生 `hass_players` 将播放器误判为 unavailable。

歌单扩展沿用同一链路：网易云会话服务只读返回个人歌单分类、公开歌单搜索、榜单和分页歌曲；
MA Provider 将其映射为 `Playlist` 与 `Track`，Bridge 再通过 HA 的窄接口暴露给 Hermes。
歌单替换在语音反馈结束后提交，整单失败会保留旧队列。随机和 `off/one/all` 循环模式由
MA 队列控制器处理。查询只返回元数据和不透明 URI，未向 Hermes 或 HA 传递 Cookie、适配密钥
或原始播放 URL。

## 目录与凭据

独立应用均采用 `apps/<app>/<instance>/`：

- `/mnt/data/docker/1panel/1panel/apps/music-assistant/music-assistant/`
- `/mnt/data/docker/1panel/1panel/apps/netease-cloud-music-api/netease-cloud-music-api/`
- 候选 Bridge 发布包：`/mnt/data/docker/1panel/1panel/apps/xiaoai-ai/xiaoai-ai/releases/music-20261104/`

网易云会话仅在其应用 `data/session.json`，目录 700、文件 600、UID/GID 1000。
扫码页只在浏览器登录；用户授权后通过同站表单保存服务器会话。2026-11-04 保存、
容器重启和重建后，`/bridge/session/status` 均确认 `saved=true, authenticated=true`。
Cookie 不进入 MA、HA、Hermes、Bridge 或 Git。

MA 到网易云 API 使用自动生成的专用适配密钥：网易云 `data/adapter-token`（600），
MA 中使用 `secure_string` 保存；MA 数据目录 700。无需人工增加 Bridge 密钥变量。
MA 的 HA Plugin 使用现有 HA 鉴权配置，播放器只选择新增 LX06 实体。

Bridge 复用统一私有 `.env.services` 中的 HA 地址和 Token；唯一音乐开关是
`MUSIC_ENABLE`，默认 `0`。HA 集成保存 Bridge 连接信息和 MA 地址。

部署网易云 API 时将仓库 `docker-compose.netease-cloud-music-api.yml` 复制为服务器
`docker-compose.yml`，`Dockerfile.netease-cloud-music-api` 复制为 `Dockerfile`，保留
`scripts/netease_session_server.cjs` 相对路径。MA Compose 保留 `providers/netease_bridge` 相对路径；
固定 MA 2.6.0，升级前须重新核对挂载的 Python 包路径及接口。

## 已验证范围

2026-11-04：

- 网易云真实搜索 20 条结果、完整歌曲 URL 解析与少量字节读取；未鉴权调用返回 401。
- 原生 MA 搜索返回真实歌曲标识；通过临时内置虚拟播放器实际转码并读取 8403 字节音频。
  队列替换、追加、插入下一首得到 3 首，追加/插入保持当前索引；暂停、切歌、停止命令已调用。
  这些是虚拟播放器命令验证，不是 LX06 实际控制验收；临时播放器已移除。
- 音乐专项、HTTP 鉴权、编排/设备入口分离、去重、超时、取消审计和恢复顺序共 28 项本地测试通过。
- 候选 Bridge 镜像断网测试：22 项通过，1 项 HA 运行时测试在 Bridge 镜像中按预期跳过。
- HA 原生镜像在无家庭配置、断网容器中加载真实实体并通过回环 HTTP 验证各控制入口。
- 补充通过真实 HA 配置流程预检：固定实体创建、其他目标拒绝、重复安装拒绝及 REST
  返回格式均符合发布脚本预期；集成已声明 HTTP 依赖，避免安装顺序导致路由注册失败。
- 原生唤醒、HA、对话、TTS、退出和设备回归共 83 项通过。

测试工具：`scripts/verify_music_assistant_silent.py` 仅使用临时 MA 内置播放器，
消费的音频直接丢弃；不注册 HA 播放器、不连接音箱。
`tests/test_music_ha_runtime.py` 和 `tests/test_netease_ma_runtime.py` 分别在原生 HA/MA 镜像执行。
本地 HTTP 替身只绑定回环地址。

## 生产切换

已部署镜像 `xiaoai-ai:music-20261104`，并保留候选 Compose、旧 Compose 和私有环境备份。
`scripts/deploy_music_integration.py` 分阶段完成：

1. `prepare`：生成候选 Compose 和回退备份；已执行。
   `preflight`：只读核对 HA 管理接口权限、目标实体冲突、MA 配置与真实源、旧 Bridge 健康。
   2026-11-04 已通过：目标实体和音乐集成均不存在，MA 尚无 HA Provider，真实搜索 3 条；
   预检报告保存在候选目录 `preflight-report.json`，服务配置写入及播放调用均为 0。
2. `install`：已安装 HA 自定义集成，并仅在现有统一私有环境文件启用 `MUSIC_ENABLE=1`。
3. 已重启 HA 发现新集成，并用候选 Compose 重建 Bridge；为 HA→Bridge 增加宿主机
   `192.168.1.2:9092` 映射。
4. `configure`：已创建固定 LX06 实体，连接 MA 自带 HA Plugin 与 hass_players。
   若发现已有 HA 播放器 Provider 则停止供人工审阅，避免覆盖已有播放器选择。
5. 执行 `verify` 只读搜索、实体、播放器与设备状态检查；最终报告：
   `ha_state=idle`、`search_results=20`、`ma_player_available=true`、`device_status=unknown`、
   `playback_calls=0`。

## Hermes 主 skill 与音量

2026-11-05 已将两个运行期补充 skill `xiaoai-bridge-operations`、
`home-audio-control` 合并到仓库 `skills/xiaoai-bridge/`，同步到 Hermes **实际容器**
`1Panel-hermes-agent-mu2o` 的 `/opt/data/skills/smart-home/xiaoai-bridge/`。
对应宿主机目录为
`/mnt/data/docker/1panel/1panel/apps/hermes-agent/hermes-agent/data/skills/smart-home/xiaoai-bridge/`；
宿主机 `/opt/data/skills/` 并非该容器的挂载源，旧记录中的同步结论已纠正。

现在所有音乐请求（含“随便放点音乐”）默认由主 skill 使用 Bridge → HA → MA，
只有用户明确指定原生小爱时才切换路径。MA 失败不自动改走原生。
同时修正旧补充 skill 中的 HA 特征位、队列模式及播放证据规则。
会话身份知识保留在原 `hermes-session-routing`，其旧音乐引用已改为主 skill。

重复 skill 已移出 skills 发现目录；原文件、相关记忆及会话 skill 的备份位于容器私有目录
`/opt/data/backups/xiaoai-skill-merge-20261105T035616Z/`。
只更正了记忆中两条旧音乐/skill 规则；主 skill 所有者已设为 Hermes 用户，便于后续维护。
Hermes 原生发现器确认只剩主入口，本地与容器内三个文件的 SHA-256 一致。
此次无需服务重启，Hermes 原生镜像及人格配置保持原样。

歌单/榜单扩展已于 2026-11-05 经用户授权同步生产 Bridge、HA、MA 和主 skill，并通过只读验收。
`.scratch/ma-library/issues/06-production-rollout.md` 保持 `ready-for-human`，只剩真机控制验收。

在主 skill 目录查询当前音量：

```bash
./tools/xiaoai-bridge music_status
```

此命令 GET 已有的鉴权端点 `/api/music/device/status`，底层只执行设备状态查询。
返回 `data.volume_level` 范围 0…1；缺失表示未知。媒体状态未知时音量仍可能有效。
设置复用已存在的 `tool_call music_volume`，参数如 `{"volume_level":0.2}`（20%），
经 MA → HA → Bridge → `mphelper volume_set` 设置；受理后重新查询核实。
“大一点/小一点”先读当前值，默认调整 5 个百分点。该音量影响音箱实际输出。

本次 18 项本地音乐 HTTP/服务/设备查询测试通过，包括新 CLI 的鉴权、音量读取及零播放/
零队列修改检查。设备查询测试在本地用原生扩展替身加载，未连接设备。
生产只读查询返回 `status=unknown, volume_level=0.3`（当时音量 30%）。
未发送真实播放、音量设置或重启命令；真实音量设置仍待有声验收。

## 只读设备诊断

主 skill 还提供 `xiaoai_device_status`，复用 Bridge 已有固定只读诊断接口，查询型号、
固件摘要、麦克风、LED 和 Client 状态。它不会产生音箱声音或改变设备状态；权限和返回
结果仍受 Bridge 鉴权控制。

涉及生产重启和真实音箱动作的授权要求见根 AGENTS.md。实际 LX06 播放、暂停、继续、
切歌、音量与唤醒后恢复仍需低音量验收，静默验证不能代替它们。

回退时恢复 `MUSIC_ENABLE=0` 并使用发布包 `docker-compose.before.json` 启动原镜像，
停用新增 HA 集成即可。保留网易云/MA 独立数据目录，不修改或删除原 Xiaomi 实体。

## 歌单与音量扩展（已部署，只读验收通过）

2026-11-05：Bridge 新增个人歌单、公开歌单、榜单、分页队列、随机/循环和相对音量工具。
整单先按页检查完整播放权限，成功后每批最多100首提交；准备失败保留旧队列，新控制可以取消
尚未提交的准备。HA 元数据准备并发5、时限8秒，避免客户端超时后迟到替换队列。
个人歌单通过 MA 浏览和原生扩展接口读取，关闭会把歌单自动标成 MA 收藏的同步声明。

`tool_call music_status '{}'` 返回 queue/device 两组状态；CLI `music_status` 继续只读设备状态。
`music_volume_relative` 默认调大5个百分点，delta=-0.05 调小；实际读值未知则拒绝。
设置后服务端有限次回读，verified 才表示匹配，accepted_only 表示已提交但未确认。

本期用户已确认：受保护的整单播放入口为 Bridge/Hermes；MA 网页直接播放保留原生语义。
新代码和新 skill 已同步生产，部署及物理验收边界见 `.scratch/ma-library/issues/06-production-rollout.md`。
测试与只读实测证据见 [静默验收](../.scratch/ma-library/issues/05-silent-validation.md)。

本次 Bridge 和网易云 API 镜像分别为 `xiaoai-ai:ma-library-20261105`、
`netease-cloud-music-api:ma-library-20261105`。MA/HA 保持原镜像并更新插件；Hermes 保持原生镜像及运行进程，只更新主 skill。
候选镜像 48 项音乐测试通过；生产个人/公开歌单、榜单、分页、队列及实际音量读取通过。
HA 重启窗口导致 MA 暂时丢失播放器，原生重试后恢复，原队列指纹及音量与发布前一致。
最终 HA/MA 为 idle、音量回读 30%；硬件媒体状态仍 unknown，尚未执行真机控制验收。

当前 Bridge Compose、脱敏检查报告和私有回退备份位于：
`/mnt/data/docker/1panel/1panel/apps/xiaoai-ai/xiaoai-ai/releases/ma-library-20261105/`。
发布目录中的 `xiaoai-ma-library-rollback.sh` 恢复本轮之前的音乐能力版本；上文关闭
`MUSIC_ENABLE` 的步骤仅用于回退整个音乐一期，不适用于本次增量升级。
本轮没有播放、切歌、音量设置或取流调用。

## 2026-11-07 续播与切歌的语音交接修复

语音轮内的 `music_resume`、`music_next`、`music_previous` 与立即播放一致，
先返回 prepared，反馈结束后才提交并让出音箱；取消反馈只留下未提交记录，
重投原 ID 不播放。显式续播后消耗自动恢复权，避免对话退出时重复续播。
准备或提交明确失败时不保留成功交接标记。CLI 允许只读媒体状态为 unknown，
该状态与音量可读分别解释，不作为操作失败退出。

本地及服务器断网隔离容器均通过 72 项音乐、HTTP/CLI 和流式回复测试。
用户授权后，生产 Bridge 已切换到 `xiaoai-ai:music-handoff-20261107`；
运行代码哈希与测试版本一致，健康检查 speaker_ready=true，容器无异常重启。
Hermes 配套 CLI 与音乐参考说明已同步。验收仅查询健康、工具与设备状态，未主动播放。
部署目录为 `releases/music-handoff-20261107/`，其中 `compose.before.json` 为旧版回退配置，
`compose.candidate.json` 为当前配置；旧镜像 `xiaoai-ai:ma-library-20261106` 保留。

网易云单曲取流和整单准备均曾返回 -460，当前证据指向上游网络风险限制，
不是播放器离线。该限制未由本次交接修复解决，未自动重试、重新登录或切换原生音源。
纯音乐播放中的自定义唤醒仍需真实可播放音源验收；不能用此次静默测试宣称已通过。

## 2026-11-07 网易云 API Enhanced 升级

独立网易云 API 已从 `netease-cloud-music-api:ma-library-20261105` 切换到
`netease-cloud-music-api:enhanced-4.41.1-20261107`，包版本固定为
`@neteasecloudmusicapienhanced/api@4.41.1`。现有端口、网络、数据卷及安全配置保持一致；
登录会话与适配密钥的切换前后 SHA-256 一致，无需重新扫码。

候选镜像及生产服务均通过登录状态、401 鉴权、无效保存请求 403、扫码页面、
喜欢歌单预检、搜索和完整取流检查；本次取流未再出现此前的 `-460`，但不保证上游
风控永久解除。Bridge → HA → MA → 网易云的只读歌单、歌曲与搜索检查通过，
Bridge 健康检查 `speaker_ready=true`。Bridge、Hermes、MA 启动时间未变，
网易云容器运行且重启计数为 0。全程未提交播放或其他音箱控制。

服务器应用目录为
`/mnt/data/docker/1panel/1panel/apps/netease-cloud-music-api/netease-cloud-music-api/`。
当前配置为该目录的 `docker-compose.yml`；发布与私有备份位于
`releases/api-enhanced-4.41.1-20261107/`，旧镜像保留。需要回退时，将发布目录内
`rollback/docker-compose.yml` 恢复到应用目录，再执行
`docker compose -f docker-compose.yml up -d --no-build --no-deps netease-cloud-music-api`。
登录数据无需回退；`rollback/credentials.before.tar` 仅作为私有恢复备份保留。

生产镜像使用已完成兼容验证的同版本依赖快照组装，实际构建文件保存在发布目录的
`Dockerfile.verified`；仓库 Dockerfile 仍使用固定版本 npm 安装，后续重建需要 npm 网络可用。
