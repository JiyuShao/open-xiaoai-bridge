# 06: Music Assistant 与 LX06 真实播放验收

**What to build:** 在前置静默验收通过且获得单独授权后，分阶段接入 Music Assistant、网易云和 LX06。

**Blocked by:** 01, 05

Status: completed for production silent rollout (physical LX06 playback acceptance pending)

- [x] 先部署 Music Assistant 并完成独立数据目录基线
- [x] 按 1Panel 目录规范部署独立 `netease-cloud-music-api` 容器（固定 `NeteaseCloudMusicApi@4.32.0`）并验证公开搜索接口
- [x] 在网易云 API 的扫码页面完成登录，不把凭证发送到聊天或提交到 Git
- [x] 经用户明确授权保存服务器会话，验证目录 700、文件 600，独立容器重启后仍认证成功
- [x] 补齐真实音乐源 Provider，复用 MA 原生队列并经临时虚拟播放器验证
- [x] 完成 HA 实体到 Bridge 的生产状态/搜索链路静默验证（未提交播放）
- [x] 用网易云歌曲验证搜索、队列和临时 URL（MA 虚拟接收器，未连接 LX06）
- [ ] 低音量验证播放、暂停、继续、切歌和音量
- [ ] 验证 Hermes 唤醒暂停音乐、退出恢复音乐
- [x] 记录设备状态；当前媒体协议回执为 `unknown`，未伪称播放完成
- [x] 准备 `MUSIC_ENABLE=0`、旧 Compose 和 HA 集成备份回退路径
- [x] 不修改现有 Xiaomi 实体、Hermes 镜像或 LX06 固件

Comments (2026-11-04): Music Assistant `2.6.0` has no built-in NetEase provider, so
the official `NeteaseCloudMusicApi@4.32.0` is deployed separately at
`/mnt/data/docker/1panel/1panel/apps/netease-cloud-music-api/netease-cloud-music-api/`.
The login page is `http://192.168.1.2:3000/qrlogin.html`; user must scan it locally.

Comments (2026-11-04, session): User explicitly authorized saving the login to the
application's `data/session.json` and rebuilding the independent NetEase API
container. Same-origin browser form succeeded. Status before and after container
restart: `saved=true`, `authenticated=true`; permissions verified as 700/600.
No Cookie contents were emitted. No speaker playback or Bridge/HA music rollout
was performed at that checkpoint. Provider and queue integration were completed
in the subsequent validation below.

2026-11-04 实施更新：真实网易云 Provider 已部署，原生 MA 经虚拟接收器实际输出 8403 字节音频；队列追加不切歌。Bridge/HA 编排与设备回调分离、取消审计和恢复顺序已修复。

发布前预检：原版 HA 2026.9.4 断网容器、空配置中，固定实体创建、目标校验、重复安装保护、REST 序列化和控制转发均通过。发现并补齐 HTTP 依赖声明，已同步候选发布包。

生产静默验收（用户授权后）：Bridge 运行 `xiaoai-ai:music-20261104`，HA 通过 `192.168.1.2:9092` 访问 Bridge；目标实体为 `media_player.xiaoai_bridge_lx06`，HA 状态 `idle`（附 `xiaoai_media_status=unknown`），MA 目标播放器 `available=true`，网易云搜索 20 条，播放调用 0。未执行真实音乐播放、暂停、音量、切歌或唤醒恢复。
