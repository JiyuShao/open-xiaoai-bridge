# 01: 小爱豆包文字对话与默认会话

Status: ready-for-agent
Execution: software-complete; native-hermes-production-deployed; test-session-fresh-process-recovery-validated; human-acoustic-pending (2026-10-31)

**Parent:** [小爱豆包 spec](../spec.md)

**What to build:** 在不连接真实音箱的环境中，输入文字即可由 `xiaoai-doubao` profile 的“小爱豆包”回答，默认会话可延续、恢复和显式重建；输出进入测试接收器。为后续语音与原生工具提供可用的用户请求入口。

**Blocked by:** None (can start immediately).

依据：项目“小爱豆包：Hermes 对话、原生指令与动态语音”spec 和第二份 ADR。本任务及后续验证均禁止真实音箱操作或发声，不重启生产服务。普通聊天自动输出，默认人格亲切、自然、简洁；一个默认 session，同一音箱暂共用。其他既有需求改动不属于本任务。

- [x] 通过现有 OpenAI 兼容通道完成一次文字输入到回复的路径，Mock 与真实服务验证分别报告。
- [x] 提供独立测试用的 profile/会话配置，不将 session 请求头视为 Agent profile 或工具权限已隔离的证据。
- [x] 新增和恢复默认 session 有明确状态归属，避免客户端历史与服务端历史重复叠加。
- [x] 再次进入默认 session 能延续上下文，进程重启后可恢复；开启新会话不继承旧聊天或旧声音偏好。
- [x] 测试入口默认只输出文字和测试产物，任何异常路径均不访问真实音箱；不加载生产工具或凭据。
- [x] Hermes 不可用、返回空值或超时时给出可观察错误，恢复后能继续新一轮，不重发历史请求。
- [x] 对话测试从请求入口验证结果、恢复与新会话行为；复用应用生命周期，不引入平行主循环。
- [x] 实际 Hermes profile 选择、权限和记忆协议未验证时明确列为待测，不将 Mock 结果计为真实服务通过。

## Comments

2026-10-28：新增静默文字命令入口，只连接进程自身创建的回环 Mock 服务，不接受真实地址或 API Key，不启动 MainApp、音箱或 TTS。独立配置中的 profile 和展示名仅标记本地测试身份，不代表已在真实 Hermes 创建 Agent。实际 profile 选择、工具隔离、记忆协议及模型效果留待独立环境验证。

复用 OpenAIManager 的发送和响应链路，可选 SQLite 会话历史以客户端上下文为唯一来源，默认保留最近 20 条消息。新会话清空上下文并原子更换远端会话标识，旧会话的迟到保存不可覆盖新会话。未启用持久化的现有后端继续使用内存历史。失败不加入成功历史，不自动重发；超时与关闭均取消未结束的网络任务。

2026-10-29：补充 SQLite 锁住期间请求超时的回归测试。会话保存取消时通知后台线程，并用提交锁保护取消标记与提交的临界区；线程拿到锁后回滚，避免调用者已收到失败后迟到写入历史；建表初始化失败时也会关闭连接。5 项命令行行为测试、完整离线回归 89 项（3 项真实服务测试跳过）通过；mypy 使用显式包基准和跳过无关导入检查通过，compileall 与 diff check 通过。测试仍只连接本进程回环 Mock，未连接设备、TTS 或生产服务。

2026-10-31：software-complete; real-hermes-text-validated; production-not-deployed。软件交付与生产部署分开记录；Hermes 使用独立纯文字合同、空服务器工具集，实际工具由 Bridge 白名单执行。验证和未执行项见 `docs/doubao-silent-validation.md` 的 2026-10-31 节；没有调用真实音箱、HA 写操作或重启生产服务。

2026-10-31 用户修正后：移除独立文字 Agent，使用现有原生 Hermes API、skills、工具及会话数据库直连 Bridge；原生镜像和进程未修改。真实两轮续接与 skill→Bridge→HA 实体读取已通过，全部静默，HA 只读。旧纯文字合同/空工具集说明为历史实现，现由 ADR-0005 取代；设备发声和写操作未在本轮验收。

2026-10-31 最终收尾：用户允许低音量真机与卧室台灯测试后，已部署原生Hermes直连最终Bridge，完成自动验收。台灯最终off；Hermes/HA镜像与进程未变，生产HA只读、常驻记录关闭。原文字适配器/空工具集为已废弃的历史实现；以ADR-0005及 [最终报告](../../../docs/automated-acceptance.md) 为准。真实与Mock界限及真人待验收项见该报告。
