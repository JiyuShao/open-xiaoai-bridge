# MA 音乐能力统一经由 xiaoai-bridge

Status: accepted

歌单、榜单、队列和音量等 Music Assistant 能力统一由现有 `xiaoai-bridge` 作为 Hermes 的入口，Hermes 语音和 MA 界面复用同一套数据与命令语义，不新增独立管理页面。这样保留现有鉴权、操作记录和小爱设备边界，同时避免语音入口绕过 Bridge 直接操作 MA 或泄露网易云会话信息；网易云 Cookie、适配密钥及原始播放 URL 继续由服务器侧服务持有。
