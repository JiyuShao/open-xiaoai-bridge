# 01: 部署 Music Assistant 与网易云 Provider

**What to build:** 为 Music Assistant 设计独立 Docker Compose 部署，使用独立数据目录和固定版本，并配置网易云 Provider。

**Blocked by:** None (can start immediately)

Status: completed (real NetEase provider deployed; real search and MA audio stream verified)

- [x] 使用独立 Compose 项目和固定容器名 `music-assistant`
- [x] 使用独立 `/data` 宿主机挂载，目录不与 `xiaoai-ai/data` 混用
- [x] 固定已验证的 Music Assistant 版本，保留可回退版本
- [x] 在独立网易云 API 扫码登录；授权后将会话保存在该应用私有挂载目录
- [x] 核实 MA 2.6.0 无内置网易云源，部署项目 Provider 及 `NeteaseCloudMusicApi@4.32.0`
- [x] 不把 Cookie、Token 或登录状态写入 Git、Bridge `.env.services` 或普通日志
- [x] 在未连接 LX06 的条件下定义并验证搜索、歌曲元数据和队列 provider seam

验收：真实源已部署；网易云会话经容器重启和重建后仍认证成功。MA 原生虚拟接收器实际输出 8403 字节音频，队列追加不切歌。Cookie 只保存在网易云服务，MA 使用独立适配密钥。LX06 播放仍属于 ticket 06，未执行。
