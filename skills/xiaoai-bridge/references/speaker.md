# 音箱专用入口

## 明确要求原生小爱

用户明确要求原生小爱时，短指令使用专用 CLI `xiaoai_command`，它固定静默提交，
由当前助手解释实际受理结果。HA 语义控制中的原生选路以 `device_control` 返回为准，
同一请求不同时调用两个入口。

原生持续音乐使用 `tool_call xiaoai_command`，参数包含 `command` 和
`playback=continuous`，仅在实际工具支持该指令时使用。此入口受语音轮和服务器策略限制，
不能承诺任意曲名均可提交；被拒绝时说明限制，不改用短指令绕过持续播放协调。
默认音乐路径仍是音乐参考文件中的 MA 工具。

## 主动播报与诊断

用户要求额外通知时使用专用 CLI `xiaoai_announce`，声音参数通过其 `--help` 查询。
普通语音回复已有通道自动播报，避免再主动播报同一回复。
`silent=true` 只控制原生命令反馈，不是全局静音保证；有静默要求时只执行只读请求。

只读诊断用 `tool_call xiaoai_device_status '{}'`，或专用 CLI `xiaoai_device_status`；
可查询型号、固件、麦克风、LED 脚本与 Client 状态，不修改设备。
`xiaoai_status` 返回缓存播放状态，需要媒体状态或音量时优先使用音乐状态工具。

## 停止与结束

- 音乐暂停或停止使用 `music_pause` / `music_stop`，保持 MA 队列与播放编排一致。
- 专用 CLI `xiaoai_interrupt` 请求停止设备当前音频、取消本 API 发起的播报，保留混合对话；
  它不修改 MA 队列，也不保证取消正在生成或随后输出的 Hermes 回复。
- 用户明确结束连续对话时使用专用 CLI `xiaoai_end_conversation`，由控制器清理对话资源。
  当前使用 CLI，不使用同名 `tool_call`。结束对话可能恢复此前自动暂停的音乐；
  用户要求音乐也停止时明确调用音乐停止工具。

上述变更使用 `--request-id`；具体 CLI 参数通过 `--help` 查询。
底层受理回执无法证明已出声或已完全停止，按实际证据反馈。
