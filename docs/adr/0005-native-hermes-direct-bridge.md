# Hermes 原生服务直连 xiaoai-bridge

2026-10-31 用户明确：Hermes 是大脑，保留其原生人格、记忆、skills 和工具执行，直接调用 xiaoai-bridge。移除基于 Hermes 镜像派生的受限文字 Agent，不再将禁用全部工具作为接入前提。

Bridge 使用已有 Hermes 原生 Chat Completions API；Hermes 通过本项目 skill 访问有鉴权的 Bridge HTTP 接口。会话与工具轨迹由 Hermes 保存，Bridge 仅保留本地聊天副本、声音阶段偏好和操作记录。具体设备权限、确认、去重和 HA 只读模式继续在执行接口检查，不限制 Hermes 的其他工具。

这取代此前文字适配器的实现选择，并修正 ADR-0003 中“受控语义工具”被扩大为限制 Hermes 全部工具的解释；ADR-0004 的记录归属、独立分析 session 和后台不执行记录中动作的要求继续有效。后台分析的无动作要求由职责提示和 Bridge 接口边界表达，不能把原生 API 的 `tools=[]` 当成隔离保证。静默测试继续使用隔离假服务，真实 Hermes 验证只发起明确的只读请求。
