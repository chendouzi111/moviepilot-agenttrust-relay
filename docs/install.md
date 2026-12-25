# 安装教程（微信互联标准版 / AgentTrustRelayStd）

## 1. 准备

- MoviePilot v3；一台可公网访问的服务器/域名/HTTPS 证书用于 Relay Gateway（或使用其他已部署的 Relay Gateway）。
- 中心服务 Hub（必须）：小程序 AppID/AppSecret/订阅消息模板 ID 只在 Hub 管理页配置；网关管理页填写 Hub 地址、Gateway ID、Gateway Secret。

## 2. 部署 Relay Gateway

Relay Gateway 已独立为仓库 https://github.com/chendouzi111/moviepilot-relay-gateway （Docker Compose 推荐 / 本地安装脚本两套方式）。

```bash
# 服务器上
cd /opt/relay-gateway
cp .env.example .env  # 填写 RELAY_HUB_URL / RELAY_HUB_GATEWAY_ID / RELAY_HUB_GATEWAY_SECRET 等
docker compose up -d --build
# Nginx 反代 /api/relay/ 与 WebSocket /api/relay/connector/ws（见 nginx-relay.conf）
curl https://relay.example.com/api/relay/healthz
# 期望 {"ok":true,"sites_online":0}；NAS 插件连接后变为 ≥1
```

Gateway 管理页：`https://relay.example.com/admin`（首次创建管理员账号；在其中填写 Hub 地址、Gateway ID、Gateway Secret，Hub 必须配置；不配置小程序信息）。

## 3. 安装插件

1. MoviePilot 插件市场源添加索引仓 `https://github.com/chendouzi111/MoviePilot-Plugins`，搜索「微信互联标准版」安装 `AgentTrustRelayStd` 1.4.0。
2. 或把本仓库 `https://github.com/chendouzi111/moviepilot-agenttrust-relay` 加为市场源安装。
3. 或本地安装：
   ```bash
   cp -r plugins.v3/agenttrustrelaystd /config/local-plugins/plugins.v3/
   # 合并 package.v3.json 到 /config/local-plugins/package.v3.json
   ```

## 4. 配置插件

| 字段 | 示例 | 说明 |
| --- | --- | --- |
| `enabled` | 开 | 启用 |
| `gateway_url` | `relay.example.com` | 只填域名即可；插件自动探测 `/api/relay/healthz` 或 `/api/v1/plugin/AgentTrustRelay/api/relay/healthz` |
| `site_name` | 我家的 NAS | 非空且全局唯一 |
| 智能助手权限 | — | 由 MoviePilot 用户管理 → 用户权限 → 智能助手控制 |
| `auto_signin_*` | 按需 | 定时签到 |

保存后确认插件页连接状态为已连接。若站点尚未授权，在 Gateway `/admin` 的站点授权表中启用。

## 5. 验证

```bash
curl -H "X-API-KEY: $MP_API_TOKEN" \
  http://127.0.0.1:3000/api/v1/plugin/AgentTrustRelayStd/relay/status
# connected=true, site_id=site_xxx
curl https://relay.example.com/api/relay/healthz
# sites_online >= 1
```

## 6. 卸载/停用

- 本插件不持有本地证书/敏感缓存；卸载后可在 Gateway 管理页删除/解绑站点。
- 若同时安装 `AgentTrustRelay`（网关版），公共版只需保留其中一个中转插件，避免同一开放用户收到重复推送。
