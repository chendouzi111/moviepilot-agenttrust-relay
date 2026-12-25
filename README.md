# AgentTrustRelayStd · 微信互联标准版

MoviePilot v3 插件（ID：`AgentTrustRelayStd`）；Relay Gateway 独立仓库：https://github.com/chendouzi111/moviepilot-relay-gateway。为「MP小程序公共版」提供无公网 IP、端到端加密的小程序接入：NAS 插件主动出站 WSS 连接 Gateway，小程序只访问 Gateway；内置独立站点签到核心与定时签到，不依赖第三方插件。

## 版本与定位

- 当前插件版本：**1.4.0**
- 配套小程序：`mp-miniapp-public`（MP小程序公共版）
- 这是「基础版」：不内置 Relay Gateway、不含 ESA 自动配置；适合已有公网 Gateway 服务器的场景。
- 与「微信互联网关版（AgentTrustRelay）」区别：后者插件内置 Relay Gateway 并可开关阿里云 ESA 自动配置/证书；两者其余小程序能力一致。
- 与直连版本区别：直连版小程序直接访问 MoviePilot，不需要 Relay Gateway。

## 功能特性

- **出站 WSS 中转**：无需 NAS 公网 IP/端口映射；Gateway 仅做端到端密文盲转发。
- **扫码配对**：插件页生成一次性二维码（120 秒有效）与随机「本次安全码」，小程序核对后绑定 `openid ↔ site ↔ device`。
- **端到端加密**：X25519 + XSalsa20-Poly1305（NaCl box）；私钥只在小程序本地，Gateway 不保存明文。
- **全部小程序能力**：授信名单/校验、通知聚合、微信订阅消息推送、站点状态/签到/刷新/保号查询、插件启用停用/重载、系统状态、GitHub 网络检测、定时自动签到。
- **自给自足**：内置 PT 站点保号规则与完整站点签到核心（`deps/ptsignin_core`），自动签到全部启用的 MoviePilot 站点；不需要安装或配置 `PTSiteSignIn` / `PTDepilerMp` 等第三方插件。
- **已移除旧 openid 迁移**：不再向网关请求旧 openid 解析，也不再保留相关配置/接口。

## 安装教程

### 方式 A：通过索引仓库安装（推荐）

1. MoviePilot 插件市场源添加 `https://github.com/chendouzi111/MoviePilot-Plugins`。
2. 搜索「微信互联标准版」，安装 `AgentTrustRelayStd`（1.4.0）。

### 方式 B：从本仓库安装

- 把 `https://github.com/chendouzi111/moviepilot-agenttrust-relay` 加入插件市场源，搜索安装；
- 或复制 `plugins.v3/agenttrustrelaystd/` 到 MoviePilot 的 `/config/local-plugins/plugins.v3/`，合并 `package.v3.json` 后重载。

## 配置

| 配置项 | 说明 |
| --- | --- |
| `enabled` | 启用插件 |
| `gateway_url` | 外部网关域名/地址（如 `relay.example.com`；自动识别独立网关或插件版网关） |
| `site_name` | 站点显示名称（非空且全局唯一） |
| `auto_signin_enabled/date/time` | 定时自动站点签到（可选） |
| 智能助手权限 | — | 统一由 MoviePilot 用户管理 → 用户权限 → 智能助手控制 |

**Hub 是必须的**：小程序 AppID/AppSecret/订阅消息模板 ID 只在 Hub 管理页配置；网关管理页只配置 Hub 地址/Gateway ID/Gateway Secret；插件只填写外部网关地址，不保存任何小程序信息。不存在“可选 Hub”或独立模式。

## 使用教程

1. 按独立仓库 `moviepilot-relay-gateway` 部署 Relay Gateway（Docker Compose 推荐或本地安装脚本）。
2. 安装并配置插件：填写网关域名与站点名称，启用插件。
3. 插件页「微信互联标准版」打开绑定二维码，打开「MP小程序公共版」扫码、核对安全码并绑定。
4. 小程序选择 NAS → MoviePilot 账号登录 → 使用全部功能。
5. 插件页可查看连接状态、已绑定用户、定时签到状态。

详细步骤：[docs/install.md](docs/install.md)、[docs/usage.md](docs/usage.md)。

## 项目架构

```text
MP小程序公共版 ──HTTPS(密文)──▶ Relay Gateway（公网服务器） ◀──WSS 出站(密文)── 本插件连接器 ──▶ MoviePilot 3000
```

```text
plugins.v3/agenttrustrelaystd/
├─ __init__.py       插件生命周期、连接器、网关识别、API 路由
├─ trust_api.py      授信/通知/微信绑定/站点/插件/系统等共享 API 实现
├─ relay_core.py     端到端加密 WSS 连接器
├─ gateway_detect.py 网关域名自动识别（独立网关/插件版网关）
├─ selfservice.py    站点签到/保号自给执行
├─ vendor/           内置依赖
└─ deps/             内置保号规则
docs/                安装/使用/接口/架构/版本文档
```

连接架构与安全模型：[docs/architecture.md](docs/architecture.md)。

## 接口文档

插件 API（`/api/v1/plugin/AgentTrustRelayStd/*`）和 Gateway API 详见 [docs/api.md](docs/api.md)。

## 版本历史

- **v1.4.0（当前）**：智能助手权限统一读取 MoviePilot 用户管理 permissions.agent；移除插件内授信用户名单的权限判断，/check 返回官方权限状态。
- v1.3.1：插件显示名称修正为「微信互联标准版」。
- v1.3.0：站点签到改为内置独立签到核心，无需安装/配置第三方签到插件，自动签到所有启用站点。
- v1.2.0：移除 Hub 旧 openid 数据迁移相关调用。
- v1.1.8：改名「微信互联标准版」；网关地址只需填域名，自动识别独立网关/插件版网关。
- v1.1.7：优化插件包体积（移除冗余站点规则文件）。
- v1.1.6：同步 1.1.6：订阅次数上限 200，绑定安全码回传。
- v1.1.5：同步标准版 1.1.5：连接器上报 plugin_id。
- v1.1.4：独立插件 ID `AgentTrustRelayStd`，供与全能版同机共存；连接器上报 plugin_id 供小程序选择接口路径。
- v1.0.0：集成 AgentTrust 全部能力。

完整版本对比：[docs/versions.md](docs/versions.md)。

## 隐私与安全

- Gateway 只保存站点/设备公钥、加密会话/绑定元数据；不保存 MoviePilot 密码、JWT、聊天明文。
- 仓库不含真实 AppID/AppSecret、域名、模板 ID、API Key 或用户数据。
- 网关管理页 `/admin` 采用数据库 scrypt 管理员账号；只配置 Hub 与站点授权；小程序 AppSecret 只在 Hub 加密保存、不回显。

## 常见问题

- **二维码不显示**：确认插件 `relay/status` 为 `connected=true`；首次配对需要连接器在线注册站点。
- **Gateway 502/504**：检查 `/api/relay/healthz` 的 `sites_online` 和 NAS 出站 WSS。
- **推送失败**：检查网关 Hub 配置、Hub 中小程序 AppID/AppSecret/模板 ID、用户订阅授权/额度。