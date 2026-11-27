# 07: 静默端到端验收

**What to build:** 在隔离的 Mock 环境中验收常驻记录到 Hermes 查询的完整链路，并证明生产音箱、生产 Bridge 和外部设备不会被测试触达。

**Blocked by:** 01: 常驻音频分段与持久化; 02: 本地 ASR 可恢复队列; 03: 人工修正与记录生命周期; 04: Bridge 只读记录工具; 05: Hermes 日报任务与故障补偿; 06: 小爱豆包语音查询

Status: ready-for-agent
Execution: software-complete; local-and-server-silent-validated (2026-10-31); production-enabled (2026-11-01)

- [x] 端到端覆盖音频分段、ASR、按日文件、查询、日报、版本更新和保留策略。
- [x] 覆盖 Bridge 重启、ASR 延迟、Hermes 故障、session 丢失、迟到文字和人工修正。
- [x] 验证普通聊天 session 与 ambient-recording session 隔离，后台任务不播报。
- [x] 验证记录工具只读、路径受限，不能调用原生小爱、Home Assistant 或任意文件能力。
- [x] 验证七天音频和一年文字清理，以及一年规模文件扫描的可接受表现。
- [x] 输出测试证据并明确区分 Mock、真实模型服务、真实 Home Assistant 和真实设备结果。

## Comments

2026-10-31：软件与静默范围完成。证据来自本地/服务器隔离测试、跨临时容器持久化恢复，以及独立真实 Hermes、真实 VAD/本地 ASR 和只读 HA 验证。完整语音查询使用假设备与假 TTS；没有真实音箱动作或生产重启。实现见 `core/services/ambient/`；运行条件及限制见 `docs/ambient-recording.md`，具体证据见 `docs/doubao-silent-validation.md` 的 2026-10-31 节。真实 ASR 首版不提供可靠说话人识别，使用 unknown；机器聚类一致性通过可注入结果验证。


2026-10-31 自动收尾：补齐原生Hermes分析ID的私有原子持久化/压缩轮换恢复，真实合成文本跨实例续接及服务器回归通过；最终Bridge已获授权部署，生产常驻记录保持关闭。证据见 docs/automated-acceptance.md（项目根目录）。


2026-11-01：服务器生产 Bridge 已启用常驻记录；本轮重新运行无网络、无特权的逐模块静默套件及独立恢复容器，结果成功。该证据不包含真实音箱播报，也不代表真人声学或主观听感验收。
