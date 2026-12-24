# 接口文档（AgentTrustRelayStd）

## 插件 API（`/api/v1/plugin/AgentTrustRelayStd/*`）

认证：`bear` = 用户 JWT 或 `X-API-KEY`；`apikey` = `X-API-KEY`。

| 方法 | 路径 | 权限 | 说明 |
| --- | --- | --- | --- |
| GET | `/relay/status` | 管理员 | 连接状态 |
| GET | `/relay/pair/qr` | 管理员 | 生成绑定二维码与本次安全码 |
| POST | `/relay/unpair` | 管理员 | 解绑设备 |
| GET | `/trusted` | API Key | 授信名单 |
| GET | `/check` | 登录 | 是否可使用智能体 |
| GET | `/notifications?limit=30` | 登录 | 用户通知聚合 |
| POST | `/wx/bind` | 登录 | 绑定微信用户标识 |
| POST | `/wx/quota` | 登录 | 上报订阅授权次数 |
| GET | `/wx/status` | 登录 | 绑定/剩余次数/推送就绪 |
| GET | `/site/status` | 管理员 | 站点状态与用户数据 |
| POST | `/site/signin/start` | 管理员 | 开始签到 |
| GET | `/site/signin/result` | 管理员 | 签到结果 |
| POST | `/site/refresh/start` | 管理员 | 开始刷新站点 |
| GET | `/site/refresh/result` | 管理员 | 刷新结果 |
| POST | `/site/keep/start` | 管理员 | 开始保号现场查询 |
| GET | `/site/keep/result` | 管理员 | 保号结果 |
| GET | `/admin/plugins` | 管理员 | 已安装插件列表 |
| POST | `/admin/plugin/toggle` | 管理员 | 启用/停用插件（配置位） |
| POST | `/admin/plugin/reload` | 管理员 | 重载插件 |
| GET | `/admin/system` | 管理员 | 系统状态摘要 |
| POST | `/net/check` | 管理员 | GitHub 等网络检测 |

## Gateway API

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| WS | `/api/relay/connector/ws` | 连接器出站连接 |
| POST | `/api/relay/auth/wx` | `wx.login` code → 会话 token/站点 |
| GET | `/api/relay/sites` | 当前用户绑定站点 |
| GET | `/api/relay/wx/config` | 小程序配置就绪状态 |
| POST | `/api/relay/wx/bind` | 绑定微信用户 |
| GET/POST | `/api/relay/wx/quota` | 查询/上报订阅额度 |
| POST | `/api/relay/wx/subscribe/send` | 发送订阅消息 |
| POST | `/api/relay/site/pair/create` | 插件创建配对 |
| POST | `/api/relay/pair/info` | 查询配对信息 |
| POST | `/api/relay/pair/complete` | 完成配对 |
| POST | `/api/relay/site/unbind` | 解绑设备 |
| GET | `/api/relay/site/members` | 站点成员 |
| POST | `/api/relay/rpc/{site_id}` | 加密 RPC（`stream` 可流式） |
| GET | `/api/relay/healthz` | 健康检查 |

> 旧 `/api/relay/wx/resolve` 旧 openid 迁移接口已移除。

## 加密信封

- `box = base64(nonce(24) + secretbox(json(inner), nonce, shared_key))`
- `inner = {method, path, headers, body_b64}`
- 请求/响应/流式均加密；Gateway 无法解密。

## 管理页 API

`/admin` 页面使用 `/api/admin/status|setup|login|account|logout|me|overview|hub|settings|sites/...`；管理员账号存 SQLite（scrypt 哈希），支持 Cookie/CSRF 与脚本 Bearer token。
