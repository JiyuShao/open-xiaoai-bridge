# 02: 实现网易云歌单、公开歌单与榜单 Provider

Status: completed

**What to build:** 在现有 `music_assistant/providers/netease_bridge/` 和独立网易云 API 之间补齐只读歌单、歌曲列表、公开歌单搜索和榜单读取能力，复用现有登录会话与适配密钥。

**Blocked by:** 01

- [x] 扩展 Provider 能力声明和 MA 数据模型，不破坏现有单曲搜索、专辑、歌手和取流
- [x] 实现当前账号创建歌单、收藏歌单和“我喜欢的音乐”读取与稳定去重
- [x] 实现公开歌单搜索、榜单列表、榜单详情和分页
- [x] 长歌单按页读取，不一次性把全部歌曲传入上层
- [x] 对登录失效、空歌单、无权限、试听和下架项目返回可区分结果
- [x] 不把 Cookie、适配密钥或原始播放 URL写入 MA 返回、Hermes 上下文或日志

验收：Provider 单元测试覆盖分页、去重、鉴权错误和空结果；现有音乐测试全部通过；只读真实服务检查通过且无播放调用。

## 实现结果（2026-11-05）

- `scripts/netease_music_library.cjs` 实现只读分类、去重、分页和完整播放权限预检；原有会话服务复用该模块。
- Provider 声明 `BROWSE/SEARCH`，支持个人歌单、公开搜索、榜单、歌曲分页和“下一页”文件夹。
  保留标准歌单读取方法，但不声明自动 `LIBRARY_PLAYLISTS` 同步：MA 原生 streaming sync 会强制
  标为收藏，这与“网易云收藏与 MA 收藏分离”冲突。读取不自动导入 MA 收藏。
- 通过 MA 原生 `register_api_command` 注册 `netease_bridge/<instance>/library`，HA 调用同一 Provider；
  没有增加独立代理、Cookie 副本或 Hermes 派生镜像。卸载时注销接口。
- 个人失效登录与公共可用性分开；上下游仅交换分页元数据、规范歌曲标识和 playable，URL 留在服务端。
- Node 合成单测、真实只读探针及原版 MA 断网运行时证据汇总在 [05](05-silent-validation.md)。
