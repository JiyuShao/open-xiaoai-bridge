# DeepSeek Flash 模型命名核查

核查日期：2026-10-28。

DeepSeek 官方 API 文档首页说明：请求使用 `deepseek-flash` 作为模型名，当前由 **DeepSeek-V4.1-Flash-1017** 提供服务。因此 Flash 属于 V4 系列；API 标识没有包含完整的版本号。[来源：DeepSeek 官方文档](https://api-docs.deepseek.com/)

本次使用 Hermes 已配置的 DeepSeek 官方接口查询 `/v1/models`，返回 `deepseek-flash` 和 `deepseek-v4-pro`。Hermes 默认模型已从后者改为 `deepseek-flash`，保持原有 `deepseek` provider 和 `https://api.deepseek.com/v1` 地址。重启后配置读取正确，最小 Chat Completions 请求返回 `model: deepseek-flash`、正文 `OK`。

以上模型版本对应关系以核查当天官方文档为准；稳定 API 标识以后可能指向更新的模型版本。
