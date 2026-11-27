# 06: 生产部署歌单、榜单和音量扩展

Status: ready-for-human
Deployment: deployed; readonly checks passed; physical playback acceptance pending

**What to build:** 在前置实现和静默验收通过、用户单独授权后，将扩展部署到服务器的 Bridge、MA、HA 和网易云 Provider，并完成只读预检及低风险控制验收。

**Blocked by:** 05

- [x] 发布前备份 Bridge/MA/HA Compose、环境配置和 Provider 目录，保留回退版本
- [x] 预检网易云会话、适配密钥、Provider 加载和目标实体；不输出任何秘密
- [x] 先执行只读生产检查：个人歌单、公开歌单、榜单、当前队列、设备状态和实际音量
- [x] 确认查询结果、MA 受理和设备回读分别记录；查询阶段播放调用为 0
- [ ] 获得用户明确授权后，低音量验证一首歌单的替换、暂停、继续、下一首和音量回读
- [x] 准备固定旧镜像及配置的回退脚本；切换命令失败自动回退，不清理网易云会话（本轮未触发回退）
- [x] 更新部署证据、已知限制和回退步骤

验收：只读预检和低音量控制结果可审计；旧版本可回退；不得把 MA 受理或队列状态描述成音箱已实际播放。

## Comments

生产切换需要用户单独授权；本 ticket 创建不代表已授权部署或播放。

## 本期交付补充

发布必须一并包含网易云 API 的 `netease_music_library.cjs`、新 Provider、HA 集成、Bridge
及主 skill 的 `references/music.md`；无需新增分散的凭据配置。先构建候选并校验新模块存在，
保留旧版本；本 ticket 的部署和只读预检已完成，真机控制验收待安排。只读预检核查 MA 扩展 API 注册、分页、个人/公开库和实际音量，
随后再按独立授权进行物理音箱验收。MA 网页直接整单播放保留原生语义。

## 2026-11-05 生产发布授权

用户明确要求“部署吧”，授权本轮服务构建、重启及只读预检。保持现有目录规范，保留回退，不执行真实播放、切歌或音量调整。

## 生产部署证据

发布目录：`/mnt/data/docker/1panel/1panel/apps/xiaoai-ai/xiaoai-ai/releases/ma-library-20261105/`。

- Bridge 镜像：`xiaoai-ai:ma-library-20261105`，基于当前 `device-status-20261105`，仅覆盖五个音乐相关 Python 模块；保留生产非音乐设备路由和音频实现。
- 网易云 API：`netease-cloud-music-api:ma-library-20261105`，包含 session-server 和新 library 模块；登录会话及适配密钥未修改，权限仍为 600。
- MA 仍为 `ghcr.io/music-assistant/server:2.6.0`，HA 仍为 `homeassistant/home-assistant:2026.9.4`，只同步各自插件并重启；Hermes 仍为 `1panel/hermes-agent:2026.5.16`，只同步实际挂载目录中的主 skill，无重启。
- 新候选镜像断网执行 48 项音乐测试通过；开发阶段完整测试证据见 05。
- 同一断网环境对旧/新镜像分别执行 25 项原生接口和对话测试：均为 21 项通过，4 项既有 TTS 测试替身不兼容，失败项完全一致；未将这 4 项计入通过数，本轮未替换 TTS 实现。证据为 `legacy-comparison-*.log`。
- 生产只读检查：13 个相关工具可见；个人库与自建/收藏/喜欢分组可读，两页无重复；公开候选 3 个；榜单和歌曲分页可读；MA 原生扩展、HA 目标实体及 MA 播放器可用。
- HA/MA 最终均为 idle，重启前的一项队列已恢复且指纹一致；实际音量仍为 0.3。媒体硬件状态仍返回 unknown，不能据此声称已物理播放。
- MA 初始化时遇到 HA 重启窗口，原生重试后自动恢复；最终检查通过，五个容器均 running、异常重启次数为 0。
- 真实 Hermes 容器通过 CLI 查询新工具与实际音量成功，三个主 skill 文件的 SHA-256 与仓库一致。
- 播放、队列写入、音量写入及取流调用均为 0；未验证真实歌单替换、暂停/继续、切歌和音量设置。

服务器证据：`candidate-music-tests.log`、`before.json`、`readonly-report.json`、`deployment-summary.json`、`release-manifest.json`。配置和备份位于权限 700 的发布目录，凭据不进入本地文档。

回退：在服务器执行 `sh <发布目录>/xiaoai-ma-library-rollback.sh`，恢复旧 Provider、HA 集成、Hermes skill 和原镜像；不覆盖现有登录会话、统一环境配置和数据库。该脚本会重启相关服务，只应在获授权的维护窗口执行。

本 ticket 保持 ready-for-human，仅剩需要用户参与的低音量物理控制验收；生产部署无需再次执行。

## 2026-11-06 别名修复

复现确认：`music_playlist_find` 将“我喜欢的歌单”按普通名称搜索，因个人库未命中而返回公开候选，Hermes 无法唯一确定目标。新增 liked 特殊别名映射（我喜欢的歌单、我喜欢的音乐、我喜欢的歌、喜欢的歌单、喜欢的音乐），直接读取 liked 分类。回归测试先失败后通过；生产只读验证返回 personal/unique_match，并成功读取歌曲元数据，未触发播放。Bridge 已切换到 `xiaoai-ai:ma-library-20261106`。
