# 小爱豆包静默验收

最新真实发声、卧室台灯及会话核查结果见[2026-10-31自动验收](automated-acceptance.md)。下文静默阶段限制与待验项属于当时快照。

## 当前状态：2026-10-31 原生 Hermes 直连

用户修正后的实现以 ADR-0005 为准。生产 Bridge 已切换到现有 Hermes 原生 `/v1/chat/completions`；Hermes 镜像 `1panel/hermes-agent:2026.5.16` 和进程均未修改、未重启。独立 `xiaoai-hermes-text` 容器及其专用镜像已删除，旧代理源码与测试也已移除。下方各日期段落是当时的历史证据，不代表当前部署。

真实静默验收通过：两轮对话保留测试校验词；`X-Hermes-Session-Id` 对应的原生数据库含 12 条消息及工具轨迹；Hermes 自行调用 `skills_list`、`skill_view`、`terminal`，经项目 skill 执行 `tool_list` 和 `ha_entities`。两次 CLI 均 exit_code=0，Bridge 均返回 success=true。最终回复的中文声音参数可解析。未鉴权工具请求返回 401。未播放声音，未提交音箱动作或 HA 写操作。

统一私有变量仍在服务器 `source/.env.services`；已删除 Compose 中重复的旧环境覆盖，防止旧适配器地址盖过统一配置。Bridge 与原有 Hermes 共用 Docker 网络，9092 仅容器内可达；项目 skill 和必要的派生运行变量已安装到现有 Hermes 数据目录。HA 保持只读，常驻记录保持关闭。

最终 Bridge 镜像为 `xiaoai-ai:hermes-native-20261031-r2`，健康检查 200，部署的会话保存源码与本地 SHA256 一致。最终再次从原生 Hermes 调用 skill，成功读取四个 HA 只读工具定义。原生 Hermes 和 HA 启动时间分别仍为 2026-10-28、2026-10-17。此次切换前的原生直连配置保存在服务器 release 目录下的 `rollback-native-direct/`。

本次另修复聊天数据库写入的取消等待：短暂等待锁后检查取消，取消后不提交迟到对话。超时回归统计请求耗时，避免将受 CPU 配额影响的 Python 冷启动误算为请求超时。最终服务器隔离回归 203 项，200 通过、3 项既有 OpenClaw 实测跳过；重建容器后的会话、操作和记录恢复通过，测试期间三个生产容器未重启。产物为服务器 `/tmp/xiaoai-hermes-native-validation.FInMdo/artifacts`。服务器配置密钥逐值比对仓库文件，未发现泄漏；语法与 `git diff --check` 通过。

仍待真人验收：豆包唤醒、Vivi 播报听感、打断、远场与回声。真实 HA 写入、规则、提醒及 Recorder365 合并均未执行。原生 Hermes 的人格/全局 profile 沿用现有配置，本地 `profiles/` 仅为语音通道说明；不声称已额外创建原生 Agent profile。

## 历史验收记录

2026-10-29 的写操作与音频验收全部使用 Mock；2026-10-30 新增真实 Hermes/HA 只读适配。没有执行真实 HA 写操作、Hermes 工具调用、豆包合成、音箱播放或真人声学验收。

隔离入口：`docker-compose.doubao-validation.yml`。依赖镜像为服务器现有的 `xiaoai-native-wake:validation`；源码只读挂载，产物独立绑定。设置 `VALIDATION_SOURCE` 与 `VALIDATION_ARTIFACTS` 后运行该 Compose，产物目录须允许 UID 65534 写入。容器为非 root、无网络、无 capabilities、只读根目录、无 Docker socket 或生产目录、无生产凭据。隔离探针先验证无启用的非回环网卡/路由，并实测生产端口与公网均不可连接，才运行套件。内核可见但 DOWN 的隧道设备不等于可用网络。

服务器独立目录 `/tmp/xiaoai-doubao-validation-20261029/`：`source/` 只读源码；`artifacts/summary.json`、`unittest.log`、`recovery-result.json` 为可复查产物。第一轮发现依赖镜像继承启动开关使两项测试失败，入口已清理相关环境变量，重跑通过。

141 项测试，138 通过，3 项真实服务测试跳过。第二次新容器 hostname 为 `83d8b6b07a32`，恢复了首次容器 `6d7c0bf12d38` 的会话、历史、审计及日志；在途操作变成 `unknown/process_restarted`，未重放。

`tests/silent_client.py` 只应答并记录设备 shell/录音/播放命令和 PCM 字节数，绝不执行。文件音频入口使用真实对话协调逻辑和显式 Mock 数值模型、Hermes/TTS HTTP 协议。尚未验证 Rust WebSocket 与真实 Client 的整链协议，也未验证真实识别准确率、音色听感、远场或回声。Mock 的“完成”仅表示替身状态已观测。

生产容器 `xiaoai-ai`、现有 HA 和 Hermes 不做部署、重启、配置修改或连接切换。真实接线另行进行；缺少凭据不影响 Mock 阶段交付。

## HA 扩展最终验收

本地最终套件 167 项：164 通过、3 项真实服务跳过。新增服务与脚本 11 个模块 mypy 通过；既有全项目类型问题不计为本次已修复。

覆盖唯一原生/HA选路、模型不能绕过高风险确认、实体权限和凭据脱敏、状态回读、历史统计与午夜边界、365天Recorder方案、场景/自动化提案和修改/删除确认、已确认自动化提醒事件、多动作独立去重、定时任务与错过/重启恢复。文件音频8轮案例串联开灯→历史→场景提案→下一轮确认→提醒提案→下一轮确认→场景执行→“不用了”退出，同一默认session；VAD/ASR使用显式模型替身，不能作为识别准确率证据。

Standards/Spec 两轴审查最终无未解决项。已修复审查发现的强制HA绕过、原生高风险绕过、原生决策缺审计、失效实体/错误状态规则、每日任务重启丢后续计划、跨轮提案ID不可获得、自动化多提醒误去重和午夜统计越界。当前session每次新提案会取代旧待确认项，模型不能用模糊确认执行旧提案。

可重复构建测试包：

```sh
python -m scripts.build_silent_bundle --output /tmp/xiaoai-doubao-mock.tar.gz
```

此包包括启动回归需要的公开 config 和 Dockerfile，排除模型、私有环境文件、运行库和身份数据。服务器独立目录为 `/tmp/xiaoai-doubao-final-20261029/`，不覆盖生产项目目录。中间失败包含打包漏掉测试配置和Dockerfile，均属未完整测试素材，最终结果以目录内最新 summary.json 与 unittest.log 为准，不隐藏失败记录或把失败计为通过。

真实写接线仍待后续：Hermes profile安装与工具权限、实际模型记忆/声音元数据、HA配置API兼容性与自动化触发、Recorder365应用与真实容量基线、豆包真实合成、Rust WebSocket真实Client、音箱/声学/听感。当前 Mock 写操作完成不代表这些项目已通过；未执行生产部署、HA配置写入、设备命令、播放或push。

2026-10-30：服务器只读探针显示 Hermes `/health` 为 200，`/v1/models` 为 401（API Key 已启用）；HA `/api/` 为 401（Token 已启用）。新增 `scripts/verify_live_readonly.py`：配置运行时凭据后，可读取真实 Hermes 健康/模型接口和 HA 实体、服务、状态、历史；`--chat-text` 仅发送无工具连通性消息。生产读写凭据未输出，写工具和音频仍保持 Mock。

最终服务器完整套件同为167项（164通过、3跳过），summary.success=true；容器d4811acdcd3d，2026-10-29 13:14:26 UTC完成。额外12项启动测试通过，覆盖HA错误配置在设备监听前失败。

最终重建恢复容器 `361e4ba0efc1` 通过，会话与产物保留、未知操作不重放。服务器 `artifacts/recorder-plan/` 留存 Recorder 方案与 Mock 基线：5764行、样本库348160字节、查询6.42–7.35毫秒、测试目录可用磁盘8237137920字节。这些仅是隔离Mock样本和测试盘数据，真实HA数据库/生产盘均未测量、配置未应用。

生产前后 StartedAt 完全一致：xiaoai-ai 为2026-10-27，HA为2026-10-17，Hermes为2026-10-28；测试后均未重启。生产容器状态快照位于同一独立目录的 production-before.txt / production-after.txt。Mock测试容器均使用 --rm 自动移除，产物仍保留。


## 2026-10-31 剩余开发与静默验收

已完成专用 Hermes 文字适配和 ambient-recording 的七张软件任务，补齐恢复、权限与运行说明。生产仍是原生模式，常驻记录默认关闭；本轮没有部署新 Bridge、切换生产 Hermes 地址或应用 HA Recorder 策略。

| 证据 | 本次结果 | 实际边界 |
| --- | --- | --- |
| 本地回归 | 204 项，201 通过、3 跳过 | 跳过的是需显式 OPENCLAW_LIVE_TEST 的既有 OpenClaw 测试；当前产品的后端为 Hermes |
| 服务器回归 | 204 项，201 通过、3 跳过，约 39.5 秒 | 无网络、UID65534、零 capabilities、只读源码、无生产凭据或 Docker socket |
| 临时容器重建 | 聊天会话、未知操作审计、已保存音频、ASR 队列和日报均恢复 | 重建的只有测试容器；未知设备操作没有重放 |
| 真实 Hermes | 聊天、英语阶段偏好、一个 ha_state 提案均 HTTP200；合成记录日报 completed | 真实 AIAgent，临时私有 home，服务器工具集为空，封闭执行入口，不使用生产会话文件 |
| Hermes → Bridge → 真实 HA | 一次受控状态查询后返回文字，2 次 GET（含选择测试传感器），1 个工具结果 | 零写请求、零音箱调用；不等于已经接上生产语音入口 |
| 真实 HA 四个只读工具 | entities/state/services/history 均通过；24 小时历史统计约14ms | 临时选择一个温度传感器；四类控制/规则/定时/原生调用在传输前拒绝 |
| 真实 VAD + 本地 ASR | 合成语音分为1段，SenseVoice约1.36秒识别预期词；保留原始 ASR | 未导入音箱接口，不读取家庭录音；说话人 unknown，不声称可靠身份识别 |
| 真实 Vivi2 TTS | MP3/PCM合成及解码、0.8倍速、英语、cheerful情绪、四川话参数均通过 | 只检查返回音频和参数受理，未试听，不保证情绪/方言听感 |
| Rust | locked cargo check、macOS 扩展构建及新 ABI 真实合成/解码通过 | 仅调用无播放的 tts_stream_collect；MP3 22,509 字节→PCM 134,784 字节，PCM直通118,164字节；生产扩展未更新 |
| 隐私检查 | 已配置服务密钥与仓库文本逐值比对，无匹配 | 密钥仅经私有配置、stdin及内存使用，不写仓库和验收报告 |

常驻记录测试还覆盖跨自然日分段、音频事务崩溃重放、队列溢出、断流未重连时的缺口、未提交片段丢失的起点、ASR 超时/重试/过期、原始与人工修正层、旧日报补偿、发布后任务状态中断恢复、事实变化时拒绝旧分析、历史版本和保留清理。普通聊天不自动检索；明确记录查询的整轮只提供记录工具，历史里的关灯/提醒不会变成动作。假 TTS 捕获到的文字已去掉片段 ID、路径和机器标签。

一年文件基线在2CPU上用365天、73,000条合成文字记录测量：约23.8MB，日期发现46.13ms，单日关键词查询2.35ms，启动恢复扫描1,162.57ms，空闲扫描585.76ms。不依赖数据库或索引；空闲 ASR 每五秒检查，文件 I/O 在线程中执行。这是合成负载，不能推算全年家庭音频容量或识别准确率。

服务器 Mock 产物：`/tmp/xiaoai-development-validation.clihIa/artifacts`，含 unittest.log、summary.json、recovery-result.json、ambient-benchmark.json 和合成恢复数据。真实服务验收的脱敏结果在本次本机 `/tmp/xiaoai-hermes-live-result.json`、`/tmp/xiaoai-ha-software-result.json`、`/tmp/xiaoai-real-local-models-result.json`、`/tmp/xiaoai-tts-final-result.json`、`/tmp/xiaoai-rust-final-result.json`；报告仅保存计数、状态和时间，不保存 API key 或真实家庭转写。所有临时真实服务测试容器均已移除。

Rust 首次直接 `cargo build` 在 macOS 链接 Python 符号时失败；使用扩展模块所需的动态符号查找后构建成功：`CMAKE_POLICY_VERSION_MINIMUM=3.5 cargo rustc -p open_xiaoai_server --locked --offline -- -C link-arg=-undefined -C link-arg=dynamic_lookup`。Python3.12 直接加载本次 dylib，通过 API Key 完成 MP3 与 PCM 静默收集，首个PCM分别约611ms、470ms；没有启动 Rust 设备服务器或调用播放入口。最终只读核对三项生产容器均未重启，私有变量文件权限仍为600，无遗留 Hermes 静默测试容器。

仍未执行：生产 Bridge/Rust 联合更新、Hermes 适配器正式部署和地址切换、正式 HA 实体白名单及 Recorder365 合并、真实 HA 控制/规则/提醒、音箱播报/唤醒/打断/麦克风操作、家庭声学效果与实际听感。真机/写操作保留为后续验收，不以 Mock 勾选宣称真实完成。原生唤醒05的默认SSH凭据和来源ACL沿用用户此前选择；原生唤醒06的逐项发声对照也未补测。
