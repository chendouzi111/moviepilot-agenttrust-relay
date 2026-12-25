# 使用教程（微信互联标准版 / AgentTrustRelayStd）

1. 部署并运行 Gateway，确认 `https://<gateway>/api/relay/healthz` 正常。
2. 安装启用插件，填写网关域名 `gateway_url` 与站点名称 `site_name`。
3. 打开插件页「微信互联标准版」，页面生成绑定二维码和本次安全码（120 秒有效、每次随机）。
4. 打开「MP小程序公共版」→ 点击「绑定 NAS」→ 扫描二维码 → 核对安全码一致 → 确认绑定。
5. 选择 NAS → 使用 MoviePilot 账号登录。
6. 功能面板按身份显示：
   - 普通用户：媒体搜索/订阅、我的订阅、我的下载、入库记录、通知；
   - 管理员：订阅管理、下载管理、站点状态/签到/保号查询、网络状态、插件管理、MP 设置、系统状态；
   - 智能助手已授权用户（`permissions.agent`）/管理员：智能体对话。
7. 微信订阅消息：在小程序内点击/按提示授权订阅消息（每次允许 +1，额度上限 200），插件后台扫描 MoviePilot outbox 推送订阅/下载/入库通知。
8. 解绑：小程序站点列表每行有「解绑」，或管理员调用 `POST /api/v1/plugin/AgentTrustRelayStd/relay/unpair {device_id}`。

## Gateway 管理页

- 入口：`https://<gateway>/admin`（小程序内「网关管理」也可打开原生页面）。
- 管理员：首次 setup 创建账号（scrypt 哈希存 DB），可修改账号密码。
- 中心服务 Hub（必须）：填写 Hub 地址、Gateway ID、Gateway Secret；小程序 AppID/AppSecret/订阅消息模板 ID 只在 Hub 管理页配置；此处不再提供小程序配置项。
- 站点授权：站点名称、openid、可绑定数、授权状态、用户授权、保存；站点名称由插件上报只读；点击站点展开普通用户子行。
- 已移除旧 openid 迁移功能。
