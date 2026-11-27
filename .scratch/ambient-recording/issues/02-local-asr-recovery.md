# 02: 本地 ASR 可恢复队列

**What to build:** 让已持久化的语音片段异步完成本地转写，并在识别变慢、失败或 Bridge 重启后继续处理，不静默丢失文字。

**Blocked by:** 01: 常驻音频分段与持久化

Status: ready-for-agent
Execution: software-complete; local-and-server-silent-validated (2026-10-31); production-enabled (2026-11-01)

- [x] 每个已保存片段都有可持久化的处理状态，支持 pending、processing、completed 和 failed。
- [x] ASR 完成后将文字、不确定性和机器说话人标签写回对应自然日事实记录。
- [x] ASR 失败和超时可重试，重复消费同一片段不会产生重复最终记录。
- [x] Bridge 重启后能恢复未完成任务，已保存音频不会因 Hermes 不可用而受影响。
- [x] 使用确定性的假 ASR 验证慢处理、失败、重试和恢复行为。

## Comments

2026-10-31：软件与静默范围完成。证据来自本地/服务器隔离测试、跨临时容器持久化恢复，以及独立真实 Hermes、真实 VAD/本地 ASR 和只读 HA 验证。完整语音查询使用假设备与假 TTS；没有真实音箱动作或生产重启。实现见 `core/services/ambient/`；运行条件及限制见 `docs/ambient-recording.md`，具体证据见 `docs/doubao-silent-validation.md` 的 2026-10-31 节。真实 ASR 首版不提供可靠说话人识别，使用 unknown；机器聚类一致性通过可注入结果验证。


2026-11-01：服务器生产 Bridge 已启用常驻记录；本轮重新运行无网络、无特权的逐模块静默套件及独立恢复容器，结果成功。该证据不包含真实音箱播报，也不代表真人声学或主观听感验收。
