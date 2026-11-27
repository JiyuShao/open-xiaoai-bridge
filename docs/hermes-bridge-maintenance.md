# Hermes Bridge skill 维护

运行时能力使用说明位于 `skills/xiaoai-bridge/`；部署、会话路由和缓存排查属于维护工作，
不放入 Agent 的业务 skill。skill 不定义普通回复的语音 JSON 协议，声音协议由 Bridge
请求上下文与现有 TTS 处理链提供。

## 部署与加载

`scripts/install_hermes_bridge.sh` 从服务器统一 `.env.services` 对应的 Compose 配置同步
Bridge 地址与认证值到 Hermes 运行环境；人工只维护统一配置，不在 skill 中存放凭据。
部署运行文件时排除 Python 缓存和 macOS `._*` 文件，并清理已备份的过时 HA 参考文件。
新增运行时参考文件时同时更新安装脚本的打包清单。

同步前备份已安装 skill，之后比较文件集合与内容哈希。用 Hermes 原生 `skill_view`
核对主文件和分支参考文件，再用 CLI 只读检查健康、实际工具列表与所需查询接口。
磁盘读取验证不证明既有对话上下文中的旧说明已消失；持久会话可能仍含旧工具轨迹。
按所部署 Hermes 版本核查加载机制；需要重载或新建对话时保留历史，不自动删会话。

## 会话与权限排查

会话路由、身份及请求上下文的传递由 Hermes/Bridge 实现层负责，业务 skill 不判断
profile、读取会话文件或要求模型手填 session。CLI 的当前默认值不能当作已自动绑定
任意 Hermes 通道的证明；跨通道行为应在请求链路上验证。

`tool_list` 是 Bridge 当前上下文允许的能力，不是 Hermes 缓存工具表。
会话名中的 `readonly` 后缀也不是权限机制，以实际服务器配置和返回 schema 为准。
同一个 Hermes profile 下的 session 不提供独立人格或记忆配置；`/personality` 可能影响
全局设定，不用于仅调整音箱通道人格。

## HA 媒体能力排查

当前 Bridge 播放器支持 `play_media`；原 Xiaomi 播放器的能力单独核查。
检查 `supported_features` 时读取已安装 HA 的 `MediaPlayerEntityFeature` 枚举，
不要依据旧快照中的固定特征位结论。音量以 Bridge 设备回读为准。
MA 队列、HA 实体状态和实际音箱出声是不同证据；只读验证不执行播放、切歌或音量修改。
