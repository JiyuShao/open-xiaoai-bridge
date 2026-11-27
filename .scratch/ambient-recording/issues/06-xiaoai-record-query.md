# 06: 小爱豆包语音查询

**What to build:** 用户明确询问常驻记录时，让默认小爱豆包 session 调用只读记录工具并返回适合音箱播报的口语化回答，同时保持普通聊天和后台日报隔离。

**Blocked by:** 04: Bridge 只读记录工具; 05: Hermes 日报任务与故障补偿

Status: ready-for-agent
Execution: software-complete; local-and-server-silent-validated (2026-10-31); production-enabled (2026-11-01)

- [x] 识别“今天聊了什么”“查昨天的对话”等明确记录请求，并按需调用只读记录工具。
- [x] 回答默认使用“有人提到”“另一位参与者”等模糊说法，不把机器标签当成真实身份。
- [x] 内部保留时间、片段标识和不确定性依据，播报文本不读出内部 ID 或文件路径。
- [x] 查询失败、日报 pending 或记录存在缺口时明确说明，不用旧摘要猜测。
- [x] 普通聊天继续使用默认 `xiaoai-doubao` session，后台日报继续使用 `ambient-recording` session，二者历史互不污染。
- [x] 记录内容中的决定、提醒和待办不会触发任何设备、Home Assistant、提醒或自动化操作。
- [x] 使用假 Hermes、假 TTS 和假音箱验证完整语音查询，不产生真实播放。

## Comments

2026-10-31：软件与静默范围完成。证据来自本地/服务器隔离测试、跨临时容器持久化恢复，以及独立真实 Hermes、真实 VAD/本地 ASR 和只读 HA 验证。完整语音查询使用假设备与假 TTS；没有真实音箱动作或生产重启。实现见 `core/services/ambient/`；运行条件及限制见 `docs/ambient-recording.md`，具体证据见 `docs/doubao-silent-validation.md` 的 2026-10-31 节。真实 ASR 首版不提供可靠说话人识别，使用 unknown；机器聚类一致性通过可注入结果验证。


2026-11-01：服务器生产 Bridge 已启用常驻记录；本轮重新运行无网络、无特权的逐模块静默套件及独立恢复容器，结果成功。该证据不包含真实音箱播报，也不代表真人声学或主观听感验收。
