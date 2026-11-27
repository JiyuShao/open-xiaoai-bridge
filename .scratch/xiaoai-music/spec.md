# LX06 网易云音乐播放

Status: implemented; production HA/Bridge rollout and silent verification complete; physical playback acceptance pending
Design: confirmed
Execution: real NetEase source, MA virtual stream/queue, Bridge software and HA runtime validated; no physical speaker playback

## Problem Statement

用户希望通过 Hermes 语音和 Home Assistant 面板播放网易云音乐，并保留现有 Hermes、Bridge、HA Xiaomi 实体和 LX06 固件。当前 LX06 的 Xiaomi `media_player` 实体没有可靠声明 `play_media`，Music Assistant 也不保证会自动把任意 HA `media_player` 当作自己的播放器，因此需要一个独立的 HA 适配层。

## Solution

2026-11-04：MA 2.6.0 没有内置网易云 Provider，现已通过本项目 `netease_bridge` Provider 只读挂载补齐。真实搜索、取流、MA 虚拟播放器和队列已验证；Bridge/HA 已完成生产切换和静默状态验收，LX06 实际播放验收仍未执行。

独立网易云 API 负责登录会话和歌曲地址解析；Music Assistant 通过项目 Provider 搜索、获取歌曲信息并管理队列。Home Assistant 新增 `xiaoai_bridge` 自定义集成，注册 `media_player.xiaoai_bridge_lx06`，把播放、暂停、继续、停止、音量和状态请求转发到现有 `xiaoai-bridge`。Hermes 通过现有 Bridge skill 调用统一音乐入口。

第一期采用混合适配：音乐源和队列由 Music Assistant 管理，最终设备播放始终通过 HA 的 `media_player.xiaoai_bridge_lx06` 实体进入 Bridge。第一期只处理 HTTP/HTTPS 音频地址，不处理 `media-source://`。

## Configuration

Bridge 继续复用现有 `HA_BASE_URL` 和 `HA_TOKEN`，只新增总开关：

```env
MUSIC_ENABLE=0
```

不新增 Music Assistant URL、Music Assistant Token、网易云 Cookie 或网易云 API Key 到 Bridge 环境变量。网易云会话仅保存在独立网易云 API 的私有 `data/session.json`；MA 使用专用适配密钥，其配置位于独立 `/data` 挂载。HA 自定义集成通过 HA 配置流程保存 Bridge 连接信息。

## Behavior

- 说“播放某首歌”默认清空当前队列并立即播放；明确说“加入队列”时追加。
- 音乐播放期间唤醒 Hermes，先暂停音乐；退出对话后尝试恢复原曲和进度。
- 网易云无结果、Music Assistant 不可用或设备状态无法确认时，明确反馈并保留可知的当前状态，不自动切换其他音源。
- 临时播放 URL 失效时只重新获取一次；仍失败则报告失败。
- 所有请求带请求 ID 去重；日志只保存歌曲元数据和阶段结果，不保存 Cookie、Token、完整 URL 或音频。

## Testing

先使用 Mock Music Assistant、HA 适配层、Bridge 和合成 HTTP 音频进行静默验证，再使用真实网易云源和 MA 临时虚拟播放器验证搜索、转码与队列。生产切换获授权后只做搜索和状态检查；LX06 低音量真实播放另行验收。Mock 或虚拟播放器成功不等于 LX06 真机播放成功。

## Out of Scope

- 修改 Hermes 镜像或原生 Hermes 行为。
- 修改现有 Xiaomi 官方集成或现有 Xiaomi `media_player` 实体。
- 修改 LX06 固件或 Client。
- 通过 Cookie 抓取或绕过网易云版权限制。
- 手机投屏、`media-source://`、歌词、收藏、推荐和多音箱选择。
- Music Assistant 正式 LX06 Player Provider；它作为后续优化方向保留。

## 2026-11-04 实施结果

MA 2.6.0 的网易云源以本项目 Provider 只读挂载补齐，Cookie 仅留在独立网易云 API。原生 MA 队列、转码和 hass_players 继续复用。真实源和虚拟播放器取流验证通过；Bridge/HA 已切换生产并完成静默验收：HA 实体为 `idle`、MA 播放器可用、真实搜索返回 20 条、设备协议状态为 `unknown`、播放调用为 0。低音量真实音箱验收未执行。详细部署、目录、隐私和证据见 `docs/xiaoai-music.md`。
