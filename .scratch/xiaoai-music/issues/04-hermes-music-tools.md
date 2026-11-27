# 04: Hermes 音乐工具与队列语义

**What to build:** 通过现有 `xiaoai-bridge` skill 暴露统一音乐入口，让 Hermes 负责理解意图，Bridge 负责执行。

**Blocked by:** 03

Status: implemented (opaque track tools and deferred voice playback validated; live voice pending)

- [x] 支持搜索、播放、暂停、继续、停止、上一首、下一首、音量
- [x] “播放某首歌”默认替换当前队列并立即播放
- [x] “加入队列”明确追加；`next` 明确插入下一首
- [x] 多个结果返回歌名、歌手、专辑和不含临时地址的歌曲标识，交由 Hermes 选择
- [x] 无结果/服务不可用时保留当前播放并如实反馈
- [x] 豆包唤醒期间暂停音乐，退出后最多尝试恢复一次
- [x] 恢复 URL 失效时只刷新一次，失败报告未知，不重试旧请求
- [x] 通过 Hermes Vivi 反馈阶段结果，不把“已受理”说成“已播放成功”
- [x] 工具调用和结果写入脱敏操作记录

验收：独立 HTTP 工具调用直接提交；语音立即播放在反馈成功后提交，反馈取消则记录未提交。已覆盖歌曲标识过滤、队列模式及一次性退出恢复。生产 skill 同步和真实语音验收未执行，不改 Hermes 镜像。
