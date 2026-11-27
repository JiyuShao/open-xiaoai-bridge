# 基于 Open-XiaoAI Bridge 的玩法调研

调研日期：2026-10-27。范围是当前仓库 `coderzc/open-xiaoai-bridge` 的上游实现、上游 issue/PR 和本地已合入代码；只记录能在一手来源中核实的玩法。当前项目的一期是“理想同学”唤醒后继续走原生小爱，因此优先级按是否保留原生能力排序。

## 先给结论

最适合当前 LX06 的顺序是：

1. **独立通知 profile**：用 API 播放天气、门铃、服务器告警或本地音频；不改音箱固件，但当前严格原生 profile 会拒绝 `API_SERVER_ENABLE`，需要单独配置或先调整运行边界。
2. **按唤醒词路由多个 Agent**：例如“理想同学”继续原生小爱，另一个词进入 OpenClaw；需要开启对应后端，不属于当前原生唤醒模式的零改配置。
3. **Home Assistant 语音控制**：上游有未合并的 Home Assistant 专用 PR，可作为后续方向；不能把该 PR 当作已发布能力。
4. **不同 Agent 使用不同音色、克隆音色或本地 MLX-Audio**：适合服务器和隐私要求明确后再做，涉及额外 TTS 配置/服务。
5. **连续对话或音乐自动切歌**：功能有现成接口，但会接管音频状态，和“原生功能全部保留”存在交互风险，应单独验收。

## 玩法清单

| 玩法 | 对当前原生模式的影响 | 需要做什么 | 证据与成熟度 |
|---|---|---|---|
| HTTP 通知和远程播报 | **不与当前严格原生 profile 同时启用**。它不改音箱固件，但 `NATIVE_WAKE_ENABLE` 当前会拒绝 `API_SERVER_ENABLE`；可用独立通知 profile | 设置 `API_SERVER_ENABLE=1`，用 `/api/play/text`、`/api/play/url`、`/api/play/file`；需要从局域网暴露端口时另做 ACL | 本地 [`docs/openxiaoai-voice-api.md`](openxiaoai-voice-api.md) 列出端点；上游 README 的 API Server 章节也给出 curl 示例（[README#api-server](https://github.com/coderzc/open-xiaoai-bridge/blob/main/README.md#-api-server)）。当前项目可先做天气/门铃/备份告警播报。 |
| 静默唤醒、打断和状态查询 | **同样需要通知 profile**。API 的 `silent`、`interrupt` 会影响音箱当前播放 | 调用 `POST /api/wakeup {"silent":true}`、`POST /api/interrupt`，用 `/api/status` 和 `/api/health` 做外部控制 | 本地 API 文档的“唤醒音箱/打断播放/状态”章节；对应实现和上游说明见 [README API 示例](https://github.com/coderzc/open-xiaoai-bridge/blob/main/README.md#-api-server)。适合作为家庭自动化的“只提醒不接管”接口。 |
| 唤醒词路由到多个 OpenClaw Agent | **部分兼容**。原生词可以留给原生小爱，额外词才进入 Agent；开启外部后端后由 Bridge 接管该会话 | 在 `before_wakeup` 中按文本调用 `app.set_openclaw_session_key(...)`，返回 `"openclaw"`；为每个 Agent 配置 `agent:<id>:<session>` | 本地 [`config.py`](../config.py) 已保留按词路由示例；上游 README 的“多 Agent 路由”明确说明无需重连即可切换 Session（[README#多-agent-路由](https://github.com/coderzc/open-xiaoai-bridge/blob/main/README.md#-多-agent-路由)）。代码能力成熟，但不应在 `NATIVE_WAKE_ENABLE=1` 的纯原生 profile 中同时打开。 |
| 一次性把指令交给 Agent 再播报 | **不兼容纯原生 profile**。该路径会拦截小爱当前指令并把回复交给 TTS | `before_wakeup` 调 `send_to_openclaw_and_play_reply()`，或调 `send_to_openclaw()` 让 Agent 通过 `xiaoai-tts` 主动播报 | 上游 README“单次对话”两种方式和本地 [`config.py`](../config.py) 示例（[README#交互方式](https://github.com/coderzc/open-xiaoai-bridge/blob/main/README.md#-交互方式)）。适合用额外唤醒词做“专用助手”，不应替换“理想同学”的原生路径。 |
| OpenClaw 连续对话 | **会接管一段会话**。支持 `local_asr` 或 `xiaoai_asr`，退出词后返回 | 配置 `openclaw.input_mode`、模型和退出词；准备 VAD/KWS/ASR 模型（`local_asr`）或只准备 VAD/KWS（`xiaoai_asr`） | 上游 README 的“连续对话”说明（[README#连续对话](https://github.com/coderzc/open-xiaoai-bridge/blob/main/README.md#-交互方式)）。这是已发布能力，但应和原生 profile 分开部署/验收。 |
| Home Assistant 语音控制 | **后续方向**。上游专用改动仍是开放 PR，不能当作当前稳定版本能力 | 等 PR 合并或移植其实现，再配置 Conversation API、KWS 和连续对话；先做模拟服务验证 | [PR #31](https://github.com/coderzc/open-xiaoai-bridge/pull/31) 的官方文件变更增加 `core/homeassistant.py`、`homeassistant_conversation.py` 和 `homeassistant.enabled`，同时移除其他后端；截至调研日 PR 状态为 open。它适合“开灯/关空调”方向，但与当前仓库并存需要评估合并边界。 |
| 多 Agent 多音色 | **不影响唤醒本身，但会替换回复音频** | 配置 `openclaw.agent_tts_speakers`；可选 `xiaoai`、豆包或其他 TTS provider | 上游 README 的“TTS 音色”章节说明按 `session_key` 的 Agent ID 选择音色（[README#openclaw-tts-音色](https://github.com/coderzc/open-xiaoai-bridge/blob/main/README.md#-openclaw-tts-音色)）；已合入的 [PR #28](https://github.com/coderzc/open-xiaoai-bridge/pull/28) 增加统一 TTS provider，状态 merged。 |
| 本地 MLX-Audio / VoiceDesign | **不改音箱固件，但会引入外部 TTS 链路** | 在 Apple Silicon 服务器运行 MLX-Audio，配置 `tts_provider="mlx_audio"`；用生成文件播放 | [PR #28](https://github.com/coderzc/open-xiaoai-bridge/pull/28) 描述 `mlx_audio`、VoiceDesign 和 CustomVoice，并保留小爱原生 TTS fallback。适合隐私和自定义音色实验；不是当前 LX06 原生唤醒必需项。 |
| 豆包音色克隆 | **不改唤醒路径，但有云服务和凭据** | 使用 `scripts/clone_voice.py`、配置火山引擎凭据和音色 ID，再将 provider 指向豆包 | 本地 [`scripts/clone_voice.py`](../scripts/clone_voice.py) 和 [`docs/doubao-clone-api.md`](doubao-clone-api.md)；上游 README 的 TTS 配置章节。需要单独管理样本、凭据和费用，不建议先于原生功能验收。 |
| 在线/替换 ASR | **会接管连续对话识别**。纯原生模式不需要它 | `asr.model` 可选本地 `sense_voice`、`paraformer`、`fire_red_asr` 或 `doubao`；在线 Doubao 需要服务凭据 | 本地 [`config.py`](../config.py) 的 ASR 配置；已合入的 [PR #13](https://github.com/coderzc/open-xiaoai-bridge/pull/13) 增加 Doubao ASR。适合在本地识别不稳定时 A/B 测试，不能直接证明远场唤醒率会提高。 |
| 播放队列/自动切歌 | **有明显交互风险**。唤醒会让底层音频进入 idle，外部监控可能误判“歌曲结束” | 通过 `speaker.get_playing()`、`speaker.stop_device_audio()` 和 `speaker.play()` 自行实现状态机；需增加唤醒中断标记 | 上游 [issue #29](https://github.com/coderzc/open-xiaoai-bridge/issues/29) 记录了 LX06 1.94.13 的真实问题：唤醒导致音乐中断，监控任务误触发下一首。它是有趣的玩法，但当前没有通用安全开关。 |

## 与当前项目的边界

- 当前 `NATIVE_WAKE_ENABLE=1` 的控制器明确要求关闭 `XIAOZHI_ENABLE`、`OPENCLAW_ENABLE`、`OPENAI_ENABLE`、`QWENPAW_ENABLE` 和 `API_SERVER_ENABLE`（见 [`core/native_wake.py`](../core/native_wake.py)）。因此“原生唤醒一期”和外部 Agent/HTTP API 玩法应使用不同配置 profile，不能把所有开关一起打开。
- “原生小爱保留”只意味着音箱端原生能力仍可用；一旦 `before_wakeup` 返回外部后端，当前这次会话就由该后端和其 TTS 控制。
- 上游 issue #12 专门询问刷机后原生能力是否保留（[issue #12](https://github.com/coderzc/open-xiaoai-bridge/issues/12)），说明这是需要真机验收的边界，不能仅凭 README 推断所有米家、音乐和自动化行为都无变化。
- 音箱重启后 Bridge 重连曾有开放问题（[issue #33](https://github.com/coderzc/open-xiaoai-bridge/issues/33)）；任何“无人值守通知”玩法都应先加入服务器和音箱重连监控。

## 推荐落地顺序

1. **只配置 HTTP 通知**：做一条本地 `curl /api/play/text` 的测试，再决定是否给 Home Assistant 或其他服务开放端口。
2. **建立 profile**：`native` 只保留“理想同学”→原生小爱；`agent` 才打开 OpenClaw/ASR/TTS。配置文件可复用，运行时不要混开互斥开关。
3. **增加第二个实验唤醒词**：用独立 Agent Session 做天气/总结等单次任务，测完再决定是否保留。
4. **最后做 HA、音色和自动切歌**：这些玩法会扩大外部依赖或改变音频状态，先用 Mock/局域网服务验收，再碰真机长时间运行。
