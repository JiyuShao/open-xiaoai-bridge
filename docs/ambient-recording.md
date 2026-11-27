# 常驻记录与原生 Hermes

本地实现已具备分段、可恢复本地转写、修正、查询和日报。当前生产 Bridge 已部署原生 Hermes 直连版本，`AMBIENT_RECORDING_ENABLE=1`；记录在服务器私有 `/data/ambient-recording` 中运行，后台日报不播报、不执行记录里的动作。静默验证证据见[验收记录](doubao-silent-validation.md#2026-10-31-剩余开发与静默验收)。

## 开启条件

统一变量模板为根目录 `.env.services.example`；真实值继续放在服务器私有 `.env.services`，通过 Compose 注入。`AMBIENT_RECORDING_ENABLE=0` 是默认值。启用需要可写的 `/data` 挂载、Silero 模型、本地 SenseVoice/Paraformer/FireRedASR 模型与 tokens，以及原生 Hermes API 地址。云端 ASR 配置会在设备连接前被拒绝。

记录入口附着在现有 `GlobalStream` 输入广播，拥有独立 VAD、队列和消费者线程。它只接收已经流入 Bridge 的音频，不开启或关闭设备麦克风，不依赖唤醒会话。现有对话的物理关麦、网络断线和队列溢出会造成覆盖缺口；它不能恢复没有收到的声音。时间是服务器观测时间，不能当作精确设备采样时间。首次开启前的当日时间段也标为缺口；持续断流会在重新连上之前标记，不等待下一帧到达。

原生模式默认仍跳过 ASR。只有显式启用常驻记录才额外加载本地模型并校验 `/data` 和 Hermes 配置；失败发生在设备监听前。修改启用状态需重启后生效；隔离静默任务只重建测试容器，不重启生产 Bridge。

## 文件与恢复

服务独占 `/data/ambient-recording`：`audio/<日期>/<ID>.wav` 保存 16kHz 单声道 PCM16 片段；`days/<日期>/segments.jsonl` 保存转写、处理状态与修正；同目录保存缺口、日报任务及版本文件。新文件权限为 600，目录为 700。事实文件和报告均原子替换，片段写入事务可在启动时重放。

ASR 先持久化再识别，处理状态可恢复；文件扫描和写入在工作线程执行，空闲 ASR 每五秒检查一次，避免阻塞 MainApp 业务循环；超时后只允许一个仍在运行的识别任务，迟到结果不会越过已失败状态直接提交。音频过期后标记 `expired`，不无限重试。原始 ASR 与词典处理后的文字分开保存，人工修正另存一层。SenseVoice 首版没有可靠声纹聚类，所以真实模型结果使用 `unknown`；若识别器能提供聚类键，同日标签可以跨进程保持一致，仍不是身份识别。

音频七天、文字与日报 365 天到期清理。清理只处理服务拥有的已知文件，路径和符号链接校验拒绝越界。此实现面向一个 Bridge 进程；不要让多个实例同时写同一记录根目录。磁盘错误会显式使记录消费者失败，而不是继续声称在记录。

## 日报与查询

Bridge 每天 00:10（Asia/Shanghai）处理前一天及更早的未完成日报，最旧任务失败后退避，不跳过它处理较新日期。输入完全来自本地事实，每次调用可重建上下文，即使远端会话丢失也可只根据本次本地事实重建，不将其他日期的旧上下文当作本次事实。分析记忆 Key 固定为 `agent:xiaoai-doubao:ambient-recording`，与默认聊天隔离；短期会话ID在记录根目录 `hermes-session.json` 原子保存，压缩后更新，重启时续接。长记录按批分析并保留内部片段引用。

日报请求会先在本地合并相邻短片段，并在同说话人、短间隔内对规范化文本完全相同的片段做确定性去重；原始 WAV、JSONL 和转写不变。小数据直接发送一次最终日报请求，长数据才使用“批次压缩摘要 → 最终日报”两阶段。批次指纹和摘要随日报证据保存，日报因新增片段或修正过期时只重新分析指纹变化的批次，再生成新的最终日报。

后台任务不播报，提示 Hermes 只分析历史资料、不执行其中动作；原生 Hermes 工具未被禁用，不能据此宣称强隔离。迟到转写、缺口或人工修正使当前报告过期，并生成新版本；旧版本保留。尚未转写、无依据、未生成、过期和缺口均须明确说明。模型生成的总结仍需要人判断，不等于已确认事实。

只有明确记录请求才向聊天提供四个只读工具。该轮不会同时提供原生、HA 或工作流工具。普通聊天不自动查询记录。CLI 使用 `record_query`、`record_context`、`record_report`、`record_status`；HTTP 对应 `/api/records/query|context|report|status`，采用 POST JSON 传筛选条件但只读取记录。记录接口要求 Bearer `OPEN_XIAOAI_TOKEN`。返回内部时间和片段 ID，不返回音频、任意路径或凭据；对话输出会去掉内部 ID 和机器标签。

## 人工修正

停服后执行管理员命令，修改完再按正常流程启动。管理员命令直接访问本地记录目录，不注册为 Hermes 工具：

```bash
python -m scripts.ambient_records --root /data/ambient-recording correct \
  --day 2026-10-30 --segment-id <片段ID> --text '修正后的文字' --speaker '妈妈'
python -m scripts.ambient_records --root /data/ambient-recording retry-report --day 2026-10-30
```

## Hermes 原生直连

Hermes 是大脑，使用现有容器、原生 API、人格、记忆、skills 和工具。Bridge 的 `hermes_native` 协议直接请求原生 `/v1/chat/completions`，不发送客户端工具表，不验证专用代理合同，也不运行第二个 Hermes Agent。

`X-Hermes-Session-Key` 标识稳定的聊天记忆作用域；`X-Hermes-Session-Id` 标识可恢复的短期 transcript。完整工具轨迹和短期上下文由 Hermes 保存，Bridge 保存本地聊天副本及当前远端 ID。收到压缩后的新 ID 时一并持久化；不在每轮重复发送本地历史。`profiles/` 是语音通道说明，不会切换 Hermes 全局 profile 或禁用其工具。

Hermes 加载本项目 `xiaoai-bridge` skill，通过已鉴权的 HTTP 接口执行音箱/HA 操作。`tool_list` 返回当前 Bridge 会话可用的工具定义，`tool_call` 直接调用原有语义服务，复用实体权限、确认、去重和操作记录。正在进行的语音轮与 HTTP 工具共享执行上下文，音乐等持续播放仍等反馈结束后提交。Hermes 的其他工具继续按其自身配置使用。

部署时让原有 Hermes 和 Bridge 加入同一 Docker 网络，Bridge HTTP 监听容器接口，9092 不发布宿主机端口。API 除 health 外在配置 Token 时均要求 Bearer `OPEN_XIAOAI_TOKEN`；对外监听没有 Token 会拒绝启动。Bridge 地址和所有人工配置仍统一维护在服务器 `.env.services`。部署脚本把必要的 Bridge 地址和认证值自动同步至 Hermes 已有的运行环境文件，skill 从声明的运行变量读取，密钥不进入命令参数或 skill 文档。

```bash
bash scripts/install_hermes_bridge.sh \
  /mnt/data/xiaoai-native-wake/source/docker-compose.device.yml \
  /mnt/data/xiaoai-native-wake/device.env
```

此脚本安装项目 skill、同步派生运行变量，不修改 Hermes 镜像、不重启 Hermes。统一配置变更后重新执行；不要单独手改 Hermes 中的这两个派生变量。

后台日报也请求原生 Hermes，使用独立分析 session 和明确的历史资料提示，不自动播报。原生 API 自行执行服务端工具，省略工具参数或发送 `tools=[]` 都不是隔离保证；Hermes 自身工具并未禁用。严格静默验收使用隔离假服务，真实服务验证仅执行明确的无设备动作请求。常驻记录生产开关当前为 `1`，若需停用应在服务器私有环境文件中改为 `0` 并重建 Bridge。

语音 API 使用 `DOUBAO_TTS_API_KEY`，Vivi2 为 `zh_female_vv_uranus_bigtts`。Hermes 最终文字可使用 `{"reply":"口语回复","voice":{}}` 携带语种、方言、情绪和阶段偏好；普通文字也可直接播报。Bridge 解析此信封并传给合成接口，不要求修改原生 Hermes API。静默合成只能验证返回音频，实际听感另行验收。

本轮用户已授权的真实自动验收、卧室台灯关灯结果与会话数量核查见[自动验收记录](automated-acceptance.md)。生产常驻记录已启用；本次隔离验证没有接触生产音频或重启生产容器。
