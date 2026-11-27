# 04: 打通 MA、HA 与 LX06 状态及音量回读

Status: completed

**What to build:** 让 MA 队列和现有 `media_player.xiaoai_bridge_lx06` 复用 Bridge 的歌单播放、队列控制、播放模式及实际音量状态；不新增独立管理页面。

**Blocked by:** 03

- [x] 扩展 HA 自定义集成和 Bridge 接口，保持固定 LX06 目标校验
- [x] 支持整单分批入队、追加、下一首、播放模式和状态查询
- [x] 将设备回读音量同步到 HA/MA；无法确认时保持 unknown，不回落到旧缓存
- [x] 保持设备写操作只经 Bridge，避免 MA 回调造成重复入队
- [x] 保持 `media-source://`、非 LX06 目标和不安全 URL 的既有拒绝规则

验收：原版 HA/MA 容器中的 contract/runtime 测试通过；队列状态、设备状态和音量来源可区分；无真实播放要求。

## 实现结果（2026-11-05）

- HA 通过精确 Provider domain/instance 查找原生 MA 扩展接口，透传分页和 ready 预检参数。
  入队前先解析该批完整 Track，再调用 MA 原生队列；不会直接把整个长歌单 URI 交给 MA 展开。
- 默认固定 LX06 目标；已保留 media-source 和不安全 URL 拒绝。查询、队列受理与实际设备状态分别反馈。
- HA 实体仅通过 `/api/music/device/status` 轮询音箱，模式直接查询 MA，避免 HA→Bridge→HA 递归。
  失联或回读缺失时清空旧音量；模式写请求正确转发参数，设备写动作继续独立审计，不重新入队。
- 原版 HA 4项、原版 MA 7项断网运行时验证及完整合成链路证据见 [05](05-silent-validation.md)。

## 范围确认（2026-11-05）

用户明确同意本期优先保证“对音箱说话放歌”（Bridge/Hermes）路径；MA 网页直接播放
保留原生行为。MA 自带整单播放会先清空再解析，不承诺与 Bridge 相同的旧队列保留保护。
该网页入口的统一保护不纳入本次 01–05 验收范围。
