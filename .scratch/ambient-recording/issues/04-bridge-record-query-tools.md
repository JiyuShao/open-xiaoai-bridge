# 04: Bridge 只读记录工具

**What to build:** 在已有 xiaoai-bridge 语义接口中提供受限的记录查询能力，让 Hermes 能按需读取事实记录和日报，而不能访问任意文件或设备控制能力。

**Blocked by:** 02: 本地 ASR 可恢复队列; 03: 人工修正与记录生命周期

Status: ready-for-agent
Execution: software-complete; local-and-server-silent-validated (2026-10-31); production-enabled (2026-11-01)

- [x] 支持按自然日、时间范围、关键词和机器说话人标签查询文字记录。
- [x] 支持读取最新日报、历史日报版本、单条记录上下文、处理状态和记录缺口。
- [x] 查询结果包含内部时间、片段标识和不确定性依据，供 Hermes 生成可追溯回答。
- [x] 默认按文件扫描，不依赖数据库或独立索引。
- [x] 工具只能读取配置的记录根目录，不能读取任意路径、音频目录、凭据或服务器文件。
- [x] 工具测试验证缺失文件、损坏记录、越权路径和空结果的明确错误行为。

## Comments

2026-10-31：软件与静默范围完成。证据来自本地/服务器隔离测试、跨临时容器持久化恢复，以及独立真实 Hermes、真实 VAD/本地 ASR 和只读 HA 验证。完整语音查询使用假设备与假 TTS；没有真实音箱动作或生产重启。实现见 `core/services/ambient/`；运行条件及限制见 `docs/ambient-recording.md`，具体证据见 `docs/doubao-silent-validation.md` 的 2026-10-31 节。真实 ASR 首版不提供可靠说话人识别，使用 unknown；机器聚类一致性通过可注入结果验证。


2026-11-01：服务器生产 Bridge 已启用常驻记录；本轮重新运行无网络、无特权的逐模块静默套件及独立恢复容器，结果成功。该证据不包含真实音箱播报，也不代表真人声学或主观听感验收。
