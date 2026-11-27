# 05: 音乐链路静默 Mock 验收

**What to build:** 在不连接网易云、HA 生产实例或 LX06 的条件下验证完整软件链路。

**Blocked by:** 02, 03, 04

Status: completed (software/MA source validation passed; no physical speaker playback)

- [x] 使用 Mock Music Assistant 返回歌曲、队列和临时 HTTP 音频地址
- [x] 使用 Mock HA 验证 `media_player.xiaoai_bridge_lx06` 命令映射
- [x] 使用 Mock Bridge 验证 URL 播放、暂停、继续、音量和状态回读
- [x] 覆盖鉴权/服务不可达、超时、服务不可达、URL 过期和单次重试
- [x] 覆盖请求 ID 去重和迟到结果不重放
- [x] 覆盖 `accepted`、`completed`、`unknown` 三种结果
- [x] 覆盖队列替换、追加、切歌和多候选选择
- [x] 覆盖对话打断暂停与恢复失败/未知
- [x] 测试产物只写临时目录，不播放音频、不调用真实 HA、不连接音箱

验收：音乐专项、HTTP 鉴权、编排与设备入口分离、去重、取消、超时和退出顺序测试通过。新增原版 HA 运行时与 MA 地址刷新测试；另经真实网易云源和 MA 虚拟接收器验证音频输出及队列。软件测试不代替 LX06 实际播放，详细命令与范围见 `docs/xiaoai-music.md`。
