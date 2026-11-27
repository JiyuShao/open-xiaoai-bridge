# 06: 文件语音进入小爱豆包并验证现有 ASR

Status: ready-for-agent
Execution: software-complete; production-deployed; real-synthetic-asr-hermes-tts-speaker-validated (2026-10-31)

**Parent:** [小爱豆包 spec](../spec.md)

**What to build:** 使用预先生成的音频文件，经现有 VAD/ASR 与对话入口进入小爱豆包，自动生成回复产物。优先验证普通话，记录英语、四川话识别表现，不播放音频。

**Blocked by:** 02 Vivi 自动播报与模型判断的阶段声音偏好；04 原生小爱与小爱豆包的混合唤醒路由。

依据：小爱豆包 spec、第二份 ADR。语音输出支持某种语言不等于输入已经能识别。复用当前 ASR 选择及连续对话入口，不新建平行识别框架，不将云端 ASR 凭据与 TTS 凭据混用。输入只来自测试文件和假 Client。

- [x] 文件语音可经真实输入协调逻辑形成用户文字并得到回复产物，普通话输入闭环可验证。
- [x] 按明确配置复用现有原生或外部 ASR 入口；本地模型缺失时准确报告，不把默认配置当作模型已部署。
- [x] 真实本地识别与 Mock ASR 分开运行并记录；调用云端服务须使用专用凭据及隔离网络，无凭据时列为待测。
- [x] 测试“豆包豆包”唤醒后讲话、多轮停顿、空识别、退出和监听超时，不把旧音频或 TTS 回声当作下一次请求。
- [x] 未识别或不确定输入不触发猜测性设备操作，允许请求重说或继续等待。
- [x] 英语、四川话以已有识别能力记录样本与实际结果，不为通过测试而假定其达到稳定准确率。
- [x] 输入识别语言与输出语种/方言分别验证，不要求输入音频含方言就自动声称输出方言正确。
- [x] 测试不用真实麦克风和音箱，不播放输入或合成音频；记录真人远场和听感验收尚未执行。


## Comments

2026-10-29：新增 `python -m scripts.doubao_audio_chat --manifest <json> --output <dir> [--asr-mode mock|local] [--listen-timeout 1..120]`，文件进入现有 GlobalStream、KWS、VAD、ASR 和连续对话/默认 session，HTTP Hermes 与 TTS 永远使用本进程测试服务和无发声传输。假设备没有 start_server/register_fn，不可能误连 Client；所有 shell 仅记录，不执行。报告保存转写、请求与历史、合成参数、事件和清理后的 reader 数。

默认 mock 以PCM标记驱动数值引擎替身，必须明确标记 mock-models，不构成普通话、英语或四川话识别准确率证据。local 模式复用真实 SenseVoice 与关键词生成入口，默认20秒整句窗口（可覆盖），缺模型/依赖立即准确失败；真实音质/听感/远场均未执行。未消费的输入轮次判失败，不输出成功报告。

定向3项验证多轮、空识别不发模型请求、英语/四川话模拟转写、没事了退出、监听超时、1.5秒长句及真实模型缺失。此前完整回归139项（136通过、3跳过），补长句后定向3项通过；最终全套继续随服务器静默验收执行。Standards/Spec双轴审查最终均0项；已修复真实词表未更新及固定1秒超时导致漏消费仍成功的问题。所有测试无麦克风、无播放、无生产修改。

2026-10-31：software-complete; real-local-vad-asr-synthetic-audio-validated; household-microphone-not-tested。软件交付与生产部署分开记录；Hermes 使用独立纯文字合同、空服务器工具集，实际工具由 Bridge 白名单执行。验证和未执行项见 `docs/doubao-silent-validation.md` 的 2026-10-31 节；没有调用真实音箱、HA 写操作或重启生产服务。

2026-10-31 最终收尾：用户允许低音量真机与卧室台灯测试后，已部署原生Hermes直连最终Bridge，完成自动验收。台灯最终off；Hermes/HA镜像与进程未变，生产HA只读、常驻记录关闭。原文字适配器/空工具集为已废弃的历史实现；以ADR-0005及 [最终报告](../../../docs/automated-acceptance.md) 为准。真实与Mock界限及真人待验收项见该报告。
