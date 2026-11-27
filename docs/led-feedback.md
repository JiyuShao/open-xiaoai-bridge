# 豆包唤醒指示灯

混合唤醒中，“豆包豆包”由 Bridge 的本地 KWS 命中后进入 Hermes。它不经过原生 `pnshelper event_notify`，因为该事件会同时改变小爱原生监听状态。

LX06 1.94.13 固件自带 `/bin/show_led` 和 `/bin/shut_led`。Bridge 的 `SpeakerManager.set_led_feedback()` 通过已鉴权的 Client RPC 发送固定、受限的 shell 脚本：Hermes 会话启动时显示允许的灯效编号，会话期间按 `HERMES_LED_FEEDBACK_REFRESH_SECONDS` 周期重新显示，以恢复被音量键覆盖的灯效，会话清理时关闭同一个编号。pattern 只能是 `1`、`2`、`3` 或 `11`；Bridge 不接受来自 Hermes 的任意命令或原始 pattern。旧的 `show_led_feedback()` 仍保留为短暂提示接口。

配置统一放在服务器私有 `.env.services`：

```dotenv
HERMES_LED_FEEDBACK_ENABLE=1
HERMES_LED_FEEDBACK_PATTERN=2
HERMES_LED_FEEDBACK_DURATION=1.0
HERMES_LED_FEEDBACK_REFRESH_SECONDS=0.8
```

持续灯效只覆盖当前 Hermes 对话；退出词、超时、切回“理想同学”、任务取消或异常清理时都会关闭。它不改变 Hermes 的会话、录音或原生小爱状态。若设备端没有这些固件脚本，反馈返回失败并继续原来的提示音和 Hermes 流程。真实 LX06 灯效仍需在部署新 Bridge 后由用户目视验收；软件测试只验证命令固定、参数受限及不会包含 `pnshelper event_notify`。
