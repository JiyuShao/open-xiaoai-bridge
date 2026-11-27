# 01: 常驻音频分段与持久化

**What to build:** 让 Bridge 独立于 KWS 和连续对话，持续接收音频并把检测到的讲话保存为可恢复的自然日语音频片段和事实记录。

**Blocked by:** None (can start immediately)

Status: ready-for-agent
Execution: software-complete; local-and-server-silent-validated (2026-10-31); production-enabled (2026-11-01)

- [x] 独立记录消费者可以接收音频帧，不改变现有 KWS、原生唤醒和连续对话行为。
- [x] VAD 能生成带前后上下文的讲话片段，并为每个片段分配稳定标识和观测时间。
- [x] 片段和记录按 Asia/Shanghai 自然日持久化，重启后已落盘内容可恢复。
- [x] 可观测的音频通道中断会写入记录缺口，不能伪装成连续覆盖。
- [x] 使用假音频和临时目录验证落盘、跨日和重启恢复，不连接真实音箱。

## Comments

2026-10-31：软件与静默范围完成。证据来自本地/服务器隔离测试、跨临时容器持久化恢复，以及独立真实 Hermes、真实 VAD/本地 ASR 和只读 HA 验证。完整语音查询使用假设备与假 TTS；没有真实音箱动作或生产重启。实现见 `core/services/ambient/`；运行条件及限制见 `docs/ambient-recording.md`，具体证据见 `docs/doubao-silent-validation.md` 的 2026-10-31 节。真实 ASR 首版不提供可靠说话人识别，使用 unknown；机器聚类一致性通过可注入结果验证。


2026-11-01：服务器生产 Bridge 已启用常驻记录；本轮重新运行无网络、无特权的逐模块静默套件及独立恢复容器，结果成功。该证据不包含真实音箱播报，也不代表真人声学或主观听感验收。
