# 02: 新增 HA xiaoai_bridge 播放器实体

**What to build:** 新增独立的 Home Assistant `xiaoai_bridge` 自定义集成，注册 `media_player.xiaoai_bridge_lx06`。

**Blocked by:** None (can start immediately)

Status: implemented (real HA runtime and production silent entity checks passed; physical playback pending)

- [x] 集成放在 HA 配置目录的 `custom_components/xiaoai_bridge/`，不修改官方 Xiaomi 集成
- [x] 通过配置流程或 secrets 保存 Bridge 地址、Token 和 LX06 设备标识
- [x] 注册稳定实体 ID `media_player.xiaoai_bridge_lx06`
- [x] 声明 `PLAY_MEDIA`、`PLAY`、`PAUSE`、`VOLUME_SET`、`STOP`、`NEXT_TRACK`、`PREVIOUS_TRACK`
- [x] HTTP/HTTPS `media_content_id` 转发到 Bridge `/api/music/device/play`，避免重复入队
- [x] 暂停、继续、停止、切歌和音量转发到 Bridge 对应接口
- [x] 从 Bridge 轮询同步播放状态和歌曲元数据；无法确认时为 `unknown`
- [x] 第一阶段拒绝不支持的 `media-source://`
- [x] 只允许固定 LX06 实体执行音乐写操作
- [x] Mock/contract 测试覆盖命令映射、鉴权错误边界、超时和未知状态

验收：已修复实体导入和 HTTP 依赖声明。原版 HA 2026.9.4 在断网、空配置容器中通过配置创建、重复安装保护、目标校验、REST 序列化及实体回环转发测试。尚未安装到生产 HA，不代表 LX06 实际播放已成功。
