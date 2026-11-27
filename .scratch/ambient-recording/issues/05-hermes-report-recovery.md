# 05: Hermes 日报任务与故障补偿

**What to build:** 每天后台生成前一天的口语化日报，并在 Hermes 不可用、session 丢失、文字迟到或记录被修正时可靠补生成和版本化保存。

**Blocked by:** 02: 本地 ASR 可恢复队列; 03: 人工修正与记录生命周期

Status: ready-for-agent
Execution: software-complete; local-and-server-silent-validated (2026-10-31); production-enabled (2026-11-01)

- [x] 每天 00:10（Asia/Shanghai）为前一自然日创建日报任务，后台任务不播报。
- [x] 日报使用 Hermes profile `xiaoai-doubao` 的 `ambient-recording` session，不写入普通聊天 session。
- [x] 日报以本地事实记录为来源，生成概览、重要讨论、决定、待跟进事项、未解决问题和记录缺口。
- [x] Hermes 失败时任务持久化为 pending，使用退避重试，恢复后按日期从旧到新处理。
- [x] Hermes session 丢失时可以从本地文字重建输入，不依赖旧 session 作为事实来源。
- [x] 迟到转写或人工修正会生成新日报版本，最新版本默认可查询，旧版本保留一年。
- [x] 报告中的决定、提醒和待办只保存为文字，不调用小爱、Home Assistant 或其他动作工具。

## Comments

2026-10-31：软件与静默范围完成。证据来自本地/服务器隔离测试、跨临时容器持久化恢复，以及独立真实 Hermes、真实 VAD/本地 ASR 和只读 HA 验证。完整语音查询使用假设备与假 TTS；没有真实音箱动作或生产重启。实现见 `core/services/ambient/`；运行条件及限制见 `docs/ambient-recording.md`，具体证据见 `docs/doubao-silent-validation.md` 的 2026-10-31 节。真实 ASR 首版不提供可靠说话人识别，使用 unknown；机器聚类一致性通过可注入结果验证。


2026-10-31 自动收尾：补齐原生Hermes分析ID的私有原子持久化/压缩轮换恢复，真实合成文本跨实例续接及服务器回归通过；最终Bridge已获授权部署，生产常驻记录保持关闭。证据见 docs/automated-acceptance.md（项目根目录）。


2026-11-01：服务器生产 Bridge 已启用常驻记录；本轮重新运行无网络、无特权的逐模块静默套件及独立恢复容器，结果成功。该证据不包含真实音箱播报，也不代表真人声学或主观听感验收。
