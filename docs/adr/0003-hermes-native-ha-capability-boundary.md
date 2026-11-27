---
Status: accepted
---

# Hermes 通过语义工具协调原生小爱与 Home Assistant

小爱豆包继续复用原生小爱能力，同时增加 Home Assistant 作为非原生设备和补充控制路径。Hermes 只能调用面向用户的受控语义工具；设备端 shell、启动分区、麦克风静音和语音服务重启等运维接口永远不进入 Agent 工具表。该决策 supersede 了 [ADR-0002](0002-hermes-native-command-boundary.md) 中“暂不直接接 Home Assistant”的范围约束，ADR-0002 中关于会话、反馈归属、受理与完成状态、操作记录和静默验证的其他决定继续有效。

## 工具边界

`xiaoai-bridge` 统一承载小爱相关能力，正式的播报工具名为 `xiaoai_announce`。首版向 Hermes 提供 `xiaoai_command`、`xiaoai_announce`、`xiaoai_status` 和 `xiaoai_interrupt`；`xiaoai_wakeup` 只作为 Bridge 调度能力，除非明确需要，不由 Hermes 自由反复调用。媒体播放以后使用受限的专用能力，不直接把任意文件或 URL 播放接口暴露给模型。

只读查询不需要确认。普通、明确且低风险的操作可以直接执行；高风险、歧义、跨设备或会创建后台规则的操作需要在执行前向用户展示目标、动作、参数、时间和重复方式并取得确认。`run_shell`、`set_boot`、`set_mic`、`abort_xiaoai`、任意设备端脚本和任意服务器文件播放不属于 Agent 能力，即使用户确认也不能通过 Hermes 调用。

## 路由和结果

设备控制默认走 Home Assistant/Bridge 语义工具；用户明确要求 Home Assistant 时强制走 HA，明确要求原生小爱时才走 `xiaoai_command`。HA 不可用或不支持时先说明并询问是否切换原生路径；无法判断目标时先询问，不同时执行两条路径。原生调用统一记录为 `accepted`、`completed` 或 `unknown`，只有存在业务完成证据时才能播报完成；请求受理、超时和断线不能被描述为已完成，也不自动重试。

场景、自动化和定时任务在创建或修改时确认一次，之后按已确认的目标、动作、时间和重复范围执行。修改这些字段需要重新确认；删除需要明确确认；只管理本系统创建的规则，不修改 Home Assistant 中已有的人工规则。任务触发失败记录为 `missed` 或 `failed`，不自动补执行设备动作，提醒失败可在服务恢复后报告。

## Home Assistant Recorder

复用现有 1Panel 中已部署的 Home Assistant 和 Hermes，不新建或重部署容器。Recorder 目标保留 365 天，使用 include/exclude 只记录家庭控制、告警和历史查询需要的实体，保留自动 purge 和 repack。当前数据库和宿主机空间足以支持该策略，但上线前仍需观察数据库增长、查询延迟和维护窗口。
