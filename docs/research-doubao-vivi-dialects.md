# 豆包 Vivi 2.0 `explicit_dialect` 枚举核查

核查日期：2026-10-31。仅查阅火山引擎官方文档，未读取或记录任何密钥、账号或用户数据。

## 结论

`zh_female_vv_uranus_bigtts`（Vivi 2.0）支持的 `explicit_dialect` 实际枚举如下（枚举值来自官方 API 参数说明；括号内为音色列表中的中文方言名称）：

| `explicit_dialect` | 中文方言 |
| --- | --- |
| `dongbei` | 东北话 |
| `sichuan` | 四川话 |
| `shaanxi` | 陕西话 |
| `yue` | 粤语 |
| `beijing` | 北京话 |
| `henan` | 河南话 |
| `tianjin` | 天津话 |
| `shanghai` | 上海话 |

官方 API 参考页在 TTS 附加参数 `explicit_dialect` 的说明中逐项列出上述 8 个字符串，并注明“当前仅 vivi、小何、云舟和小天 4 个音色支持方言参数”。因此该枚举适用于 Vivi 2.0；请求中的音色 ID 使用 `zh_female_vv_uranus_bigtts`。

官方音色列表将 Vivi 2.0 映射为 `zh_female_vv_uranus_bigtts`，其“方言”栏列出粤语、上海、河南、北京、天津、四川、陕西、东北，与 API 枚举一一对应。

接口文档存在版本差异：旧的单向 HTTP Chunked/SSE V3 页面目前只列 `dongbei`、`shaanxi`、`sichuan` 三项；该页面与 Vivi 2.0 音色列表及最新双向/端到端接口文档的适用接口不同。调用双向流或端到端实时接口时，应按下列最新页面使用 8 项枚举，并以实际接口文档为准。

## 官方来源

1. [火山引擎 API 参考：双向流式文本语音](https://docs.volcengine.com/docs/doubao-voice/bidirectional-streaming-text-to-speech-websocket?lang=zh)（页面最近更新时间：2026-10-28 21:02:52；访问：2026-10-31）。`explicit_dialect` 参数明确列出并映射 8 项：`beijing`=北京话、`dongbei`=东北话、`henan`=河南话、`shaanxi`=陕西话、`shanghai`=上海话、`sichuan`=四川话、`tianjin`=天津话、`yue`=粤语。
2. [火山引擎 API 参考：端到端实时语音（Seeduplex）](https://docs.volcengine.com/docs/doubao-voice/end-to-end-real-time-voice-full-duplex-version?lang=zh)（页面最近更新时间：2026-10-27 15:19:19；访问：2026-10-31）。TTS 附加参数 `explicit_dialect` 原文列出：`dongbei`、`sichuan`、`shaanxi`、`yue`、`beijing`、`henan`、`tianjin`、`shanghai`，并限定支持的 4 个音色系列。
3. [火山引擎音色列表：豆包语音合成模型 2.0](https://docs.volcengine.com/docs/doubao-voice/tone-list-3?lang=zh)（页面最近更新时间：2026-10-13 16:17:11；访问：2026-10-31）。Vivi 2.0 行记录的 `voice_type` 为 `zh_female_vv_uranus_bigtts`，方言栏为：粤语、上海、河南、北京、天津、四川、陕西、东北。

对照页面：[单向流式文本语音 HTTP Chunked/SSE V3](https://docs.volcengine.com/docs/doubao-voice/http-chunked-sse-unidirectional-streaming-v3?lang=zh)（访问：2026-10-31）仅列三项方言值；这是接口版本差异，不能用来否定上述最新双向/端到端接口的 8 项列表。

枚举可能随官方文档更新而变化；使用前应重新核对上述官方页面及所调用接口对应的版本文档。
