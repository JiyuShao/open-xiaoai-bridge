# 03: Bridge 到 HA/Music Assistant 的音乐适配层

**What to build:** 在现有 Bridge 中增加统一音乐适配边界，复用 HA 地址和 Token，不直接实现网易云客户端。

**Blocked by:** 02

Status: implemented (real MA adapter, queue semantics and production silent rollout validated)

- [x] 增加 `MUSIC_ENABLE` 总开关，默认关闭
- [x] 保留现有 `HA_BASE_URL` 和 `HA_TOKEN`，不新增 MA 或网易云凭证变量
- [x] 通过 HA 的 `xiaoai_bridge` 入口获取搜索结果及提交队列；临时地址只在 MA 音乐源内部解析
- [x] 最终播放只提交给 `media_player.xiaoai_bridge_lx06`
- [x] URL 失效时最多重新获取一次，禁止无限重试
- [x] 区分 `accepted`、`completed` 和 `unknown`
- [x] 使用请求 ID 对副作用请求去重，迟到结果不重放
- [x] 日志和操作记录不保存 Cookie、Token、完整播放 URL 或音频
- [x] Music Assistant、HA 或 Bridge 不可达时返回明确错误，不自动切换音源
- [x] 为后续正式 Music Assistant Player Provider 保留接口边界

验收：编排请求只进入 MA 队列，HA 的设备回调单独执行，已验证无重复入队。覆盖追加语义、请求去重、取消审计、超时未知状态和退出恢复时序。候选镜像已部署并完成生产静默验证；物理播放仍需单独验收，证据见 `docs/xiaoai-music.md`。
