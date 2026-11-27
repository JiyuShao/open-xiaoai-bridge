# OwnDing/open-xiaoai 功能核验记录

调研日期：2026-10-29

目标仓库：[OwnDing/open-xiaoai](https://github.com/OwnDing/open-xiaoai)。本记录只把能够追溯到上游源码或文档的结论作为事实；“能否直接用于当前设备”还要结合 LX06 固件、Client 版本和当前 Bridge profile 做真机验证。

## 当前可确认的定位

OwnDing 仓库属于 Open-XiaoAI 生态中的 **音箱端 Client/服务端示例路线**，不能把它当成一个单独安装到音箱里的大模型。Open-XiaoAI 的 Client 文档明确将职责限定为：双向通信、上传麦克风音频、转发识别/播放事件，以及执行服务端下发的脚本和播放命令；业务逻辑运行在外部服务器。[1]

本项目已有生态核验记录指出，原始 `idootop/open-xiaoai` 的示例包括自定义唤醒词、小智、MiGPT、Gemini Live 和立体声等方向，运行前提是刷入补丁、在音箱运行 Client，再由电脑/NAS 运行服务端。[2] OwnDing 仓库的具体新增功能必须以其 README、提交和代码为准，不能从视频标题直接推断。

## 与当前项目可以复用的能力

下列能力已经由本地 Open-XiaoAI Bridge 代码提供，若 OwnDing 仓库只是 Client/示例层的变体，可以沿用同一设备边界：

| 能力 | 复用方式 | 适合当前部署吗 |
| --- | --- | --- |
| 自定义唤醒词 | 音箱 Client 发送音频/事件，服务器端 KWS 决定路由 | 适合；当前“理想同学”已走原生唤醒 profile |
| 外部 AI 对话 | Bridge 接 OpenAI 兼容接口、OpenClaw、QwenPaw 或小智服务 | 适合，但需单独启用 agent profile，不能与严格原生 profile 的互斥开关混开 |
| 连续对话 | Bridge 的 VAD→ASR→Agent→TTS 控制器 | 适合实验；会接管一段音频会话 |
| HTTP 远程播报 | `/api/play/text`、`/api/play/url`、`/api/play/file` 等端点 | 适合做通知；需要 `API_SERVER_ENABLE=1` 的独立通知 profile |
| 原生小爱能力 | Client 只做设备接入，不替换系统原生 ASR/TTS/技能 | 当前一期目标就是保留原生路径；仍需真机验收具体技能 |

以上边界分别可在 Bridge README、API 实现和 Client README 中核对。[1][3][4]

## 不能直接从 OwnDing 仓库推断的事情

以下功能即使在 B 站演示中出现，也不能视为当前 Bridge 已经具备：全天原始音频留存、自然日纪要、说话人识别、自动摘要、远场多人的稳定分离、家庭设备执行结果回执。当前项目把这些列为独立的常驻记录规划，ASR、说话人聚类、队列和归档尚未全部实现。[5]

“Hermes 家庭管家”视频可作为玩法线索，但视频简介不是 API 或源码契约。要把它接入生产，至少需要确认：唤醒词路由、Hermes API 的请求格式、会话/记忆范围、TTS 回传方式、原生小爱命令的边界和音频打断策略。[6]

## 给当前 LX06 的建议

最容易落地的是把 OwnDing/类似 Hermes 项目当作 **外部 Agent 服务**，复用当前 Bridge 的自定义唤醒和 OpenAI 兼容入口：

1. 先保留现有 `NATIVE_WAKE_ENABLE=1` 的原生 profile，验证“理想同学”继续交给原生小爱。
2. 另建一个 agent profile，用第二个唤醒词路由到 Hermes/OpenAI 兼容接口，回复由 Bridge TTS 播放。
3. 先做天气、备忘、查询和 HTTP 通知等无副作用任务；涉及开灯、播放音乐等原生操作时，要求 Agent 明确区分“已提交”和“已完成”。
4. 只有在连续对话、重连、打断和原生技能边界验收通过后，才考虑合并 profile。

## 来源

1. [Open-XiaoAI Client 文档（coderzc fork）](https://github.com/coderzc/open-xiaoai/blob/14e1034ba75698be7d3f331b9822b7043deaf032/packages/client-rust/README.md)
2. [本地 Open-XiaoAI 生态核验记录](research-open-xiaoai-ecosystem.md)，其中 O1/O2/O3 指向原始项目的 README、Client 和小智示例。
3. [Open-XiaoAI Bridge README](https://github.com/coderzc/open-xiaoai-bridge/blob/a1f77a888f601c1536a14494d30c959cbf7a54e4/README.md)
4. [本地 API 与玩法核验记录](research-open-xiaoai-plays.md)
5. [常驻记录 spec](../.scratch/ambient-recording/spec.md)
6. [Hermes 家庭管家 B 站视频](https://www.bilibili.com/video/BV1hhao6cEfq/)，仅作线索，未将视频描述当作源码证据。

## 2026-10-29 浏览器核验补充

通过 GitHub 页面读取了 OwnDing `main` 分支的 README、`examples/xiaozhi/README.md` 和 `deploy/hermes/README.md`。仓库页面显示它是 `idootop/open-xiaoai` 的 Fork，当前 README 的定位是“小爱音箱 + 小智 + Hermes Agent + Home Assistant”；README 还列出了本地音乐、安卓电视控制、定时任务、语音教场景/联动、主动播报和设备历史等功能。[7][8][9]

能直接对应到代码/配置的功能包括：

- 小智桥接的连续对话、自定义中英文唤醒词、退出词、原生小爱音色 `native_xiaomi` 与 Sherpa 流式 TTS 切换。[8]
- 本地音乐目录索引和音箱播放，配置项为 `XIAOQI_MUSIC_DIR`，桥接 HTTP 端口为 4400；README 明确写明只在 OH2P 上验证过。[8]
- Hermes 作为 OpenAI 兼容入口，增加记忆、技能、联网搜索、Home Assistant 和 cron；Hermes profile 还包含 `home_rules`、`home_history` 和主动播报脚本。[9]
- Home Assistant 场景/联动需要先校验设备，再复述并确认保存；定时控制由 cron 执行；主动播报通过 `script.xiaoqi_announce` 走小爱音箱。[9]
- 安卓电视助手需要电视端 ADB/app_process 服务和独立 MCP 工具，支持开关机、应用、奇异果找片选集、播放控制、读屏和点击。[7]
- 播报中唤醒/打断需要 `client-2026.10.09` 或更新版本的 OwnDing Client 回传播放回采；文档明确只在 OH2P 验证，LX06 应先将 `barge_in.echo_reference` 设为 `False`。[8]

因此，OwnDing 的功能可以用，但不是把现有容器换一个镜像就自动得到全部能力。当前 LX06 生产环境更适合先复用现有 Bridge 的唤醒、连续对话、原生 TTS 和 HTTP 播报；本地音乐需要增加目录/端口及音乐模块，Hermes/HA 需要单独部署和配置，电视助手需要额外的电视端服务。OwnDing 的播放回采打断暂不应在 LX06 直接打开。[7][8][9]

7. [OwnDing README](https://github.com/OwnDing/open-xiaoai/blob/main/README.md)
8. [OwnDing 小爱桥接配置](https://github.com/OwnDing/open-xiaoai/blob/main/examples/xiaozhi/README.md)
9. [OwnDing Hermes 部署说明](https://github.com/OwnDing/open-xiaoai/blob/main/deploy/hermes/README.md)
