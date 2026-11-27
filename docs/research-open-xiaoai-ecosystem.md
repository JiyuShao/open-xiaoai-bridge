# Open-XiaoAI 生态与官方项目边界

检索日期：2026-10-28。以下来自实时读取的项目 README、源码、Git 子模块配置与 GitHub 提交 API；属于文档和源码核实，未运行上游项目、未连接音箱。这里的“官方”指开源项目维护者，与小米官方无关。

## 三个仓库如何分工

| 仓库 | 定位与组件边界 | 运行方式及已核实状态 |
| --- | --- | --- |
| `idootop/open-xiaoai` | 原始 Open-XiaoAI 项目。包含补丁/刷机文档、音箱端 Rust Client，以及 KWS、小智、MiGPT、Gemini Live、立体声等服务端示例。[O1][O2] | 先刷补丁开启 SSH，音箱运行 Client，电脑或 NAS 运行一个相应 Server 示例。README 限定教程适用于 LX06、OH2P；顶部明确宣布停止维护。[O1] |
| `coderzc/open-xiaoai` | 包含 Client、公共 Rust 能力和示例的项目版本；其 README 推荐独立 Bridge，并称其为本项目的“官方扩展”。`examples/bridge` 实际是指向独立 Bridge 仓库的 Git 子模块，不是另一个完整实现。[C1][C2] | 仍按“音箱 Client＋外部 Server”运行；Client 文档增加共享 Token 鉴权、更新和自启说明。[C3] |
| `coderzc/open-xiaoai-bridge` | 独立维护的 **Server 应用**。README 明确“仅包含服务端”，从 Open-XiaoAI 的 `examples/xiaozhi` 演进；集成小智、OpenClaw、OpenAI 兼容服务、QwenPaw、VAD/KWS、ASR/TTS、连续对话、唤醒路由及 HTTP API。[B1] | 先单独在音箱安装 Client；Server 推荐 Docker Compose，也可 `uv + Rust` 本地编译。WebSocket 默认 4399，HTTP API 默认 9092，各后端通过环境变量启用。[B1][B2] |

它们不是三个互斥的“大模型方案”。Open-XiaoAI 提供设备接入和示例基础，Bridge 提供更完整的服务端编排，实际大模型可以在另一个服务中。Bridge 的 `native/Cargo.toml` 直接依赖 `coderzc/open-xiaoai` 的 Rust crate，表明它还在复用底层能力。[B3]

## 音箱与服务器的实际边界

Rust Client 文档明确列出四项职责：双向通信、上传麦克风音频、转发识别结果/播放状态等事件、执行服务器下发的脚本和播放命令；也明确说 Client 不实现具体业务逻辑。Rust 通过 binding 被 Python 和 Node.js 服务端复用。[C3][O2]

Bridge 的 Rust Server 监听 WebSocket 4399；收到 `record` 流后调用 Python `on_input_data`，收到事件调用 Python `on_event`，设备命令通过共享 RPC 实现。它不是把大模型直接装进音箱。[B2]

原始小智示例是一个 Python Server：支持自定义词、连续对话和打断；README 提供 Docker 镜像 `idootop/open-xiaoai-xiaozhi` 与 `uv` 编译运行，也支持 `--mode xiaozhi` 使用电脑麦克风和扬声器。其问答明确，正文语音识别效果取决于所连接的小智服务器识别方案。[O3]

## 当前上游 Bridge 的语音与模型选择

Bridge README 区分 `local_asr` 与 `xiaoai_asr`：前者用服务器 VAD 和本地离线 ASR，再发送文字给后端；后者唤醒小爱并接管最终原生 ASR 文字。前者需本地 ASR 模型；后者仅需 VAD/KWS。小智模式则通过小智协议对接实时音频服务。[B1]

Bridge README 列出的 OpenAI、Ollama、LM Studio 等兼容服务属于外部推理入口；“支持接入”不代表 Bridge 自带或部署了对应模型。TTS 也可以使用小爱原生、豆包、OpenAI 兼容协议或 Mac 的 MLX-Audio 服务。[B1]

上述是上游功能说明，不能覆盖本仓库本地 `NATIVE_WAKE_ENABLE=1` 的独立模式约束；也不能据此推断已有全天录音、说话人聚类或自然日日报。实际部署和拟新增功能应分别核实。

## 哔哩哔哩检索与可参考的玩法

2026-10-28 使用 B 站站内搜索“小爱音箱 大模型 开源”，并从项目 README 和相关视频推荐中发现以下页面。逐一打开核实了标题、作者、发布日期和简介；未逐段观看视频，也未安装、测试这些项目。视频简介中的功能属于作者陈述，不代表本仓库或当前部署已具备这些功能。

| 方向 | 已核实的视频、作者与日期 | 简介中的内容与参考价值 |
| --- | --- | --- |
| Bridge 连续对话、多 Agent | [太爽了！小爱同学能连续使唤龙虾了🦞 - 小爱音箱接入 OpenClaw 第二弹](https://www.bilibili.com/video/BV1UQQSBHEvg/)，zcbilibilia，2026-03-23 | Bridge README 推荐，视频简介指向 `coderzc/open-xiaoai-bridge`，描述一次唤醒后的连续指挥、按名字路由 Agent、原生小爱打断和音色复刻。最接近本仓库的上游能力。 |
| Bridge 单轮指挥 | [终于让小爱同学指挥上OpenClaw 🦞了](https://www.bilibili.com/video/BV1DHcBz1Ex7/)，zcbilibilia，2026-03-12 | 作者简介指向 Bridge 仓库，演示语音交给 OpenClaw 执行任务后语音回复。可与第二弹比较交互变化。 |
| Hermes 家庭助手 | [小爱音箱 + hermes agent，让真正的 AI管家 进入你家](https://www.bilibili.com/video/BV1hhao6cEfq/)，larktun，2026-09-30 | 作者介绍设备管理、行程规划和个人助手，提供项目 [OwnDing/open-xiaoai](https://github.com/OwnDing/open-xiaoai)。本次核实视频简介，未审查该分支实现，不把这些效果当作已验证能力。 |
| NAS 本地音乐 | [让小爱同学播放本地音乐，开源软件 Songloft 安装教程](https://www.bilibili.com/video/BV1AbpR6HEgF/)，智能家居66，2026-10-12 | 简介描述自建音乐平台、播放 NAS 本地歌曲，声称支持 Docker、二进制和 Home Assistant 部署。适合探索独立于 AI 对话的日常音箱用途；本次未核实项目仓库和兼容性。 |
| 大模型与 Home Assistant | [小爱音箱接入大模型和homeassistant超级升级版！](https://www.bilibili.com/video/BV1i1j9zuEE3/)，AIOTVR，2025-05-27 | 简介提供 [zhouyoukang/MIGPT-EASY](https://github.com/zhouyoukang/MIGPT-EASY)。可参考语音、模型和智能家居联动方向；本次未审查其控制机制、权限或适配条件。 |
| 免 Root 的另一条路线 | [手把手保姆级教程！小爱音箱接入 AI 大模型 支持连续对话](https://www.bilibili.com/video/BV1kKQ6YQEFg/)，后厂村路灯，2025-03-14 | 标题注明无需 Root，简介指向 [idootop/mi-gpt](https://github.com/idootop/mi-gpt)，需要小米账号和 AI 服务配置，连续对话支持取决于型号。不能从此推断它能提供全天原始麦克风流。 |
| 自定义唤醒词 | [小爱同学启动～˶╹ꇴ╹˶！](https://www.bilibili.com/video/BV1YfVUz5EMj/)，对我的心脏有害，2025-05-10 | Open-XiaoAI README 推荐，简介指向 `idootop/open-xiaoai`，可参考多种词语唤醒的交互演示。 |

面向当前已改造的 LX06，优先参考 Bridge 连续对话与 Hermes 方向；本地音乐是另一种独立用途。以上已核实的简介都不能证明具有全天转写、说话人聚类和自然日归档；这些仍是本项目另行规划的功能。

## 版本与来源

本次 GitHub API 查询到的 `main` 提交：

- Bridge：`a1f77a888f601c1536a14494d30c959cbf7a54e4`，2026-10-10。[B4]
- coderzc Open-XiaoAI：`14e1034ba75698be7d3f331b9822b7043deaf032`，2026-04-01。[C4]
- idootop Open-XiaoAI：`bc3396c64e2a435f354eb5cb12a203981f1fe422`，2026-04-04，提交说明为新增归档公告。[O4]

coderzc 根 README 链接的 `examples/bridge/README.md` 本次直接读取返回 404；已进一步核实 `.gitmodules`，原因是这里挂接独立仓库子模块。阅读和运行指引应使用独立 Bridge README。[C2][B1]

- [B1：Bridge README](https://github.com/coderzc/open-xiaoai-bridge/blob/a1f77a888f601c1536a14494d30c959cbf7a54e4/README.md)
- [B2：Bridge Rust Server](https://github.com/coderzc/open-xiaoai-bridge/blob/a1f77a888f601c1536a14494d30c959cbf7a54e4/native/src/server.rs)
- [B3：Bridge Rust 依赖](https://github.com/coderzc/open-xiaoai-bridge/blob/a1f77a888f601c1536a14494d30c959cbf7a54e4/native/Cargo.toml)
- [B4：Bridge main 提交](https://github.com/coderzc/open-xiaoai-bridge/commit/a1f77a888f601c1536a14494d30c959cbf7a54e4)
- [C1：coderzc Open-XiaoAI README](https://github.com/coderzc/open-xiaoai/blob/14e1034ba75698be7d3f331b9822b7043deaf032/README.md)
- [C2：coderzc Open-XiaoAI 子模块配置](https://github.com/coderzc/open-xiaoai/blob/14e1034ba75698be7d3f331b9822b7043deaf032/.gitmodules)
- [C3：coderzc Rust Client 文档](https://github.com/coderzc/open-xiaoai/blob/14e1034ba75698be7d3f331b9822b7043deaf032/packages/client-rust/README.md)
- [C4：coderzc Open-XiaoAI main 提交](https://github.com/coderzc/open-xiaoai/commit/14e1034ba75698be7d3f331b9822b7043deaf032)
- [O1：idootop Open-XiaoAI README](https://github.com/idootop/open-xiaoai/blob/bc3396c64e2a435f354eb5cb12a203981f1fe422/README.md)
- [O2：idootop Rust Client 文档](https://github.com/idootop/open-xiaoai/blob/bc3396c64e2a435f354eb5cb12a203981f1fe422/packages/client-rust/README.md)
- [O3：idootop 小智 Server 示例](https://github.com/idootop/open-xiaoai/blob/bc3396c64e2a435f354eb5cb12a203981f1fe422/examples/xiaozhi/README.md)
- [O4：idootop 归档公告提交](https://github.com/idootop/open-xiaoai/commit/bc3396c64e2a435f354eb5cb12a203981f1fe422)
