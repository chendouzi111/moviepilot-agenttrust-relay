## 2026-12-27 — v1.6.3

- 减少微信订阅消息额度消耗：单条入库仍 3 分钟推送；连续入库最长每 15 分钟汇总一次，不再每 3 分钟消耗一条额度。
- 微信订阅消息额度为 0 时保留入库聚合缓冲，不再丢弃；小程序补充提醒次数后自动补发。
- 连续入库且额度为 0 时不会推进丢失待发入库摘要。

## 2026-12-27 — v1.6.2

- 修复订阅达成通知在小程序中被错误标成“开始下载”：`subscribe.complete.notification` 现在单独标记为“订阅达成”，避免用户收到“开始下载”但下载器里只有原任务。

## 2026-12-27 — v1.6.1

- 修复连续入库时微信订阅消息不推送：入库聚合除了等待 3 分钟静默外，增加最长 3 分钟等待；持续有新集入库时也会定时汇总推送一条，不再无限延后。

## 2026-12-27 — v1.6.0

- 入库完成微信订阅消息改为按媒体+季聚合：静默 3 分钟后合并为一条（`thing5` 带集号范围），不再一集一条；订阅成功/开始下载仍即时推送。

## 2026-12-26 — v1.5.3

- 新增管理员日志接口 `GET /api/v1/plugin/AgentTrustRelayStd/admin/logs?logfile=&length=`（Bearer + 超级管理员校验），读取 `/config/logs` 下日志末尾若干行，供小程序系统诊断「实时日志」和「插件日志」使用；不再依赖网页端资源 Cookie。
- 日志路径仅允许 `/config/logs` 内的 `.log/.txt` 文件，长度上限 2000 行。

## 2026-12-26 — v1.5.2

- 修复微信订阅消息漏推：订阅/下载事件目标用户不存在或未绑定微信时回退到已绑定管理员；补齐 `subscribe.complete.notification` 推送主题。
- 站点签到完成后通过 `post_message(MessageType.SiteMessage)` 发送系统通知。

## 2026-12-26 — v1.5.1

- 插件页已绑定用户列表移除“管理员/普通用户”角色列（网关管理页只有网关管理员一种管理角色）；用户授权显示中文状态。

## 2026-12-26 — v1.5.0

- 统一架构说明：Hub 是必须的中心服务，小程序 AppID/AppSecret/订阅模板 ID 只在 Hub 管理页配置；网关管理页只配置 Hub 地址/Gateway ID/Gateway Secret；插件只填写外部网关地址，不保存小程序信息。
- 更新插件页面与文档中的推送提示文字，不再指向 Gateway 小程序配置。

# 更新日志

## 2026-12-24

- 项目更名：`AgentTrustRelayStd` 微信互联标准版，`AgentTrustRelay` 微信互联网关版；配套小程序改名为「MP小程序公共版」。
- 微信互联标准版：插件配置 `gateway_url` 只需填写网关域名，插件自动识别独立网关或插件版网关，并生成对应的 HTTP/WebSocket 地址。

## 2026-12-24

- 插件升级到 1.1.0：移除 `wechat_appid` / `wechat_appsecret` / `wechat_template_id` / `wechat_state` 配置项；微信绑定与订阅消息推送统一通过 Gateway 接口完成。
- Gateway 新增 `/api/relay/wx/config`、`/api/relay/wx/bind`、`/api/relay/wx/subscribe/send`（站点凭据鉴权）；新增 `RELAY_WX_TEMPLATE_ID`、`RELAY_WX_STATE` 环境变量。

## 未发布

- 新增 `POST /api/relay/site/unbind`：小程序可解绑自己的 NAS，网关删除 membership/device 并通知 Connector 移除设备公钥。
- 插件连接器支持处理 `unpair_device` 消息。

## AgentTrustRelay v1.0.0 (2026-12-23)

- 共享版（方案 C）「微信互联中转」插件 1.0.0：集成原 AgentTrust 全部能力（授信名单/校验、通知聚合、微信订阅消息推送、站点状态/签到/刷新/保号查询、插件管理、系统状态、GitHub 网络检测）。
- 保号查询内置 PT 站点保号状态规则（`deps/ptdepiler_rules/`，258 个站点规则），不依赖 PTDepilerMp。
- 站点签到自给执行：优先复用已加载的 `PTSiteSignIn` 实例，否则本地构造实例执行。
- 绑定二维码每次随机生成 `confirm_code`（本次安全码），120 秒有效。
- 微信订阅消息推送：下载开始事件缺少主演/评分时，按片名+年份搜索媒体详情补齐。
- 新增 Relay Gateway 源码（FastAPI + SQLite 盲中转）与 Nginx 反代示例。
- 共享版小程序请求路径统一为 `/api/v1/plugin/AgentTrustRelay/*`。

## AgentTrustRelay v0.1.0

- 初始版本：端到端加密（NaCl box）WSS 连接器、微信扫码配对、本地 API/SSE 转发。
