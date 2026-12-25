# 微信互联标准版（AgentTrustRelayStd）

MoviePilot v3 插件：出站 WSS 连接外部 Relay Gateway，为「MP小程序公共版」提供端到端加密中转与全部小程序能力（授信/通知/微信推送/站点/插件/系统管理）。

- 配置：`enabled`、`gateway_url`（只需域名，自动识别独立/插件版网关）、`site_name`、定时自动签到；智能助手权限由 MoviePilot 用户管理统一控制。
- 小程序 AppID/AppSecret/模板 ID 只在 Hub 管理页配置；网关管理页配置 Hub 地址/Gateway ID/Gateway Secret（必选）；插件只填写外部网关地址，不保存小程序信息。
- 站点签到使用内置独立签到核心（`deps/ptsignin_core`），无需安装/配置 PTSiteSignIn 等第三方插件；自动签到所有启用站点。
- v1.2.0 起移除旧 openid 数据迁移调用；详细文档见仓库根目录 `README.md` 与 `docs/`。
