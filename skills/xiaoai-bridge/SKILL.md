---
name: xiaoai-bridge
description: 播放音乐、查询歌曲/个人歌单/榜单、控制队列或小爱音量；控制 HA 设备、查询设备历史、管理场景/自动化/定时任务/提醒；提交原生小爱指令、主动播报、查询音箱状态、打断播放或结束对话；查询操作记录或用户明确要求的谈话记录时使用。音乐默认经 Bridge 在 Music Assistant 播放。
required_environment_variables:
  - name: OPENXIAOAI_BASE_URL
    prompt: 由部署环境注入的 Bridge 地址
  - name: OPEN_XIAOAI_TOKEN
    prompt: 由部署环境注入的认证凭据，不发送到聊天
---

# XiaoAI Bridge

通过本目录的 `tools/xiaoai-bridge` 使用音箱和家庭能力。普通聊天按当前通道回复；
Bridge 语音请求的回复会自动播报，主动调用播报工具仅用于用户要求的额外通知。

## 执行流程

1. 在 skill 工具返回的绝对目录执行 `./tools/xiaoai-bridge tool_list`，以实际返回的工具和
   schema 确认能力；按下方任务指引读取对应参考文件。工具缺失时报告当前不可用，
   不凭旧对话或历史快照猜测，也不自行安装、重启或切换音源。
2. 默认音乐走 MA，设备控制走 HA；用户明确要求原生小爱时按原生入口处理。
   同一意图只选一条执行路径。低风险且目标明确的操作直接执行；目标有歧义先澄清，
   高风险操作先确认。跨设备本身不额外要求确认。场景、自动化和定时任务的创建、
   修改、删除按提案与下一轮确认流程执行。
3. 业务能力使用 `tool_call <工具名> '<JSON对象>' --request-id <唯一ID>`。
   每个新动作使用新 ID；同一请求重复投递保留原 ID 与参数。确认工具还需用
   `--user-text` 传用户当前原话。下方列出的专用 CLI 是少数例外，参数通过其 `--help` 查询。
   用户文字经 JSON 编码并作为单个参数传递，包含引号或 shell 字符时使用安全参数传递，
   不把原文直接拼入 shell 命令。
4. 阅读返回的业务状态与证据后反馈。`prepared` 表示尚未提交，`accepted` / `accepted_only`
   只表示受理；依据实际回读与 `confirmation` 判断是否完成。`unknown`、超时或断线后
   不自动重发，使用原请求 ID 查询 `operation`。部分成功按实际完成数量说明。

首次只读检查示例；将 ID 替换为本次唯一值：

```bash
./tools/xiaoai-bridge tool_list
./tools/xiaoai-bridge tool_call ha_entities '{}' --request-id inspect-1
```

## 按任务选择

| 用户请求 | 使用方式 |
|---|---|
| 搜歌、播放、个人歌单、榜单、队列、音量 | 阅读[音乐与音量](references/music.md)，使用 `music_*` |
| HA 设备控制、状态/历史、场景、自动化、定时任务、提醒 | 阅读[家庭操作](references/operations.md)，使用实际提供的 HA 工具 |
| 用户明确要求原生小爱、主动播报、音箱诊断、打断或结束对话 | 阅读[音箱专用入口](references/speaker.md)；播报、打断、结束对话使用专用 CLI |
| 查询或删除某条操作记录，查询明确日期的谈话 | 阅读[记录查询](references/records.md)，使用专用 CLI |

## 结果与凭据

退出码 0 也可能只是准备或受理成功；2 表示业务失败、拒绝或结果未知，1 表示请求失败。
始终读取内层状态，顶层 `success` 不证明音箱已出声或设备动作已完成；缓存状态不证明在线。
MA 队列与音箱实际状态冲突时分别说明，媒体状态未知不能解释成已停止。

运行地址和凭据由环境提供，缺失时报告配置不可用，由维护者处理。
回复只包含用户需要的内容与可确认结果；凭据、Cookie、临时播放 URL、内部路径不进入回复。
本入口不提供服务器 shell、固件修改或任意文件/URL 播放。
