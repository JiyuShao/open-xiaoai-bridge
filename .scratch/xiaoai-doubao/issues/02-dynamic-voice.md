# 02: Vivi 自动播报与模型判断的阶段声音偏好

Status: ready-for-agent
Execution: production-deployed; dialect-stage-and-one-turn-override-and-mandarin-reset-and-subtle-emotion-audible-passed (2026-11-01)

**Parent:** [小爱豆包 spec](../spec.md)

**What to build:** 小爱豆包每轮自动输出回复及合适的声音要求，在静默环境生成测试音频或记录合成请求。Hermes 根据 session 上下文动态决定情绪、语种、方言与阶段偏好，不要求每轮调用播放工具。

**Blocked by:** 01 小爱豆包文字对话与默认会话。

依据：小爱豆包 spec、第二份 ADR。默认声线固定为 Vivi 2.0（`zh_female_vv_uranus_bigtts`）；语气默认亲切自然，用户明确要求优先。只做当前 session 的阶段偏好，不建立长期声音画像。所有音频只保存或交给测试接收器，不能播放，降级路径亦如此。

- [x] 明确并验证现有 Hermes 通道返回回复文字及本轮声音要求的方式：兼容 `message.voice`、`message.metadata.voice` 和顶层 `voice`，不强制真实 Hermes 已支持该 schema。
- [x] 普通回复沿用共享 TTS 路由，无需 Agent 每轮调用播放 skill，声音元数据不会进入朗读文本。
- [x] 流式、非流式和 Python/Rust 路径传递声音要求；Rust 请求不再把语种固定为中文，默认仍为 `zh`。
- [x] 按 TTS 2.0 协议传递 `context_texts`、语种和明确方言；Vivi 继续使用自然语言语气指令，情绪字段保持可选。
- [x] 支持当前进程 session 阶段偏好；Hermes 回复中的声音要求默认延续，`session_preference=false` 才仅覆盖当句，新会话清除；直接播报接口仍默认单句。
- [x] 参数类型、长度、方言白名单及异常模型输出得到校验或安全回退，不重发业务操作。
- [x] TTS 凭据仍只从私有配置读取；凭据缺失时文字 Mock 可运行且不回显秘密。
- [x] 覆盖普通话、英语、四川话输出与情绪控制请求；当前完成请求体和 Mock 参数测试，真实合成到文件仍待凭据。
- [x] Vivi 不可用时通过同一测试接收器验证原生音色降级与原因记录，不调用真实原生 TTS。
- [x] 模型判断效果、真实合成、音色听感分别列明证据及待测项。

## Comments

2026-10-29：新增 `VoiceDirective` 校验边界，支持单句语音要求和当前 session 阶段偏好；OpenAI 兼容回复只读取可选元数据，不把它拼入朗读文本。统一 TTS Router、豆包 Python payload、Rust 流式/非流式/静默收集接口已透传 `context_text`、`explicit_language`、`explicit_dialect`、`emotion`。新增 `tts_output_mode="record"`，静默测试只记录合成请求，不访问凭据、网络、音箱或降级播放；记录失败也不会回退到原生播报；Vivi 作为缺省音色。定向测试 22 项通过，完整离线回归 100 项（3 项真实服务测试跳过）；真实 Hermes schema、豆包凭据合成、试听和音箱播放尚未验证。

2026-10-30：补充普通话、英语、四川话及 warm/bright/playful 情绪的静默请求回归；请求均使用默认 Vivi 2.0 音色。补充豆包不可用时的同一接收器降级记录，记录来源 provider、目标原生音色和异常类型，再调用受控原生播报。模型动态判断只以 voice metadata 解析和请求体证据验证；真实模型判断、真实合成、音色听感仍分别列为待测。

2026-10-31：software-complete; real-hermes-voice-metadata-and-tts-accepted; audible-quality-not-tested。软件交付与生产部署分开记录；Hermes 使用独立纯文字合同、空服务器工具集，实际工具由 Bridge 白名单执行。验证和未执行项见 `docs/doubao-silent-validation.md` 的 2026-10-31 节；没有调用真实音箱、HA 写操作或重启生产服务。

2026-11-01：诊断确认生产镜像 `xiaoai-ai:led-session-20261101` 已包含方言透传和 native TTS 参数，但旧实现没有 `VoiceDirective.speed`，Hermes prompt 也没有要求输出 speed，所以“快一点/慢一点”只能落到全局 `DOUBAO_TTS_SPEED`。旧实现只接受英文方言枚举，模型或用户语义输出“四川话/粤语”等中文名会被丢弃。新增 speed/speech_rate（0.5–2.0）解析、session 阶段保留、中文方言别名归一化和 prompt 合同；待重新构建 Bridge 后做真实低音量试听。Vivi 2.0 的 native 扩展签名已在生产应用虚拟环境中确认接受 `speed` 与 `explicit_dialect`，因此当前主因是应用层合同缺失与未重新部署，不是音箱固件限制。

2026-11-01 真机复测：第一轮四川话、第二轮普通话。真实模型省略范围字段后旧缓存未保留方言；改为Hermes声音要求默认阶段延续，显式false仍只覆盖单句。58项隔离回归通过，并以最小补丁部署 `xiaoai-ai:dialect-persistence-20261101`；部署后真实Hermes两轮语音参数均为四川话，等待用户听感复测。本轮更新此前的范围默认值与未部署状态，历史评论保留；详见 `docs/automated-acceptance.md`。

2026-11-01 情绪复测：用户确认恢复普通话及单次英语后恢复四川话通过。发现2.0的context_texts请求层级错误、emotion标签缺少自然语言指令，修复Python/Rust并部署 `xiaoai-ai:emotion-instructions-20261101`。66项Python回归、3项Rust单测、真实Vivi两种语气合成通过；低音量真人对比反馈有变化但轻微，情绪听感保留部分通过状态，详见自动验收记录。
