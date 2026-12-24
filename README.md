> **仓库地址已按 MoviePilot 惯例改为 [MoviePilot-Plugins](https://github.com/chendouzi111/MoviePilot-Plugins)。请在 MP 插件市场添加 `https://github.com/chendouzi111/MoviePilot-Plugins`；本仓库仅作历史归档。**

<p align="center">
  <img src="assets/banner.svg" alt="AgentTrustRelay 微信互联中转" width="100%">
</p>

<h1 align="center">AgentTrustRelay · 微信互联中转</h1>

<p align="center">
  MoviePilot v3 插件 + Relay Gateway：端到端加密中转，普通用户无公网 IP / 无域名也能用小程序访问家里的 MoviePilot
</p>

<p align="center">
  <img src="assets/icon.png" width="88" alt="AgentTrustRelay logo">
</p>

<p align="center">
  <a href="#这是什么">这是什么</a> ·
  <a href="#架构">架构</a> ·
  <a href="#功能特性">功能特性</a> ·
  <a href="#安装插件">安装插件</a> ·
  <a href="#部署-gateway">部署 Gateway</a> ·
  <a href="#隐私与安全">隐私与安全</a> ·
  <a href="docs/deploy.md">部署指南</a> ·
  <a href="https://github.com/chendouzi111/moviepilot-relay-miniapp">共享小程序仓库 ↗</a>
</p>

---

## 这是什么

**AgentTrustRelayStd（微信互联中转·标准版）** 是共享版微信小程序 [moviepilot-relay-miniapp](https://github.com/chendouzi111/moviepilot-relay-miniapp) 的配套 MoviePilot v3 插件，同时本仓库包含云端 **Relay Gateway** 源码。

- **NAS 不需要公网 IP / 域名 / 内网穿透**：插件主动向 Gateway 建立出站 WSS 长连接。
- **普通用户不需要公网 IP / 域名**：用户只访问 Gateway（HTTPS），由 Gateway 把加密请求经 WSS 转发给 NAS。
- **端到端加密**：小程序与 NAS 插件之间使用 X25519 + XSalsa20-Poly1305（NaCl box）；Gateway 只转发密文，看不到 MoviePilot 账号密码、JWT、聊天内容、订阅与通知明文。
- **一个插件提供全部小程序能力**：授信名单/校验、通知聚合、微信订阅消息推送、站点状态/签到/刷新/保号查询、插件管理、系统状态、网络检测、扫码配对与中转连接器。
- **不依赖其它第三方插件**：保号规则（PTDepilerMp 的规则模块 + 258 个站点规则）已内置；站点签到优先复用已加载的 `PTSiteSignIn`，否则本地自建实例直接执行。

> 早期直连版插件 [AgentTrust](https://github.com/chendouzi111/moviepilot-agenttrust) 与直连版小程序 [moviepilot-agent-miniapp](https://github.com/chendouzi111/moviepilot-agent-miniapp) 已停更，仅保留历史代码。

## 架构

```text
┌──────────────┐   HTTPS（密文）   ┌──────────────────┐   WSS 出站长连接（密文）   ┌────────────────────┐
│  微信小程序   │ ───────────────▶ │  Relay Gateway   │ ◀──────────────────────── │  NAS：AgentTrustRelayStd │
│ （共享版）    │ ◀─────────────── │ （公网服务器）    │ ────────────────────────▶ │  （本仓库插件）       │
└──────────────┘  流式 NDJSON 分块  └──────────────────┘                           └─────────┬──────────┘
                                                                                             │ 127.0.0.1:3000
                                                                                             ▼
                                                                                   ┌──────────────────┐
                                                                                   │ MoviePilot v3    │
                                                                                   └──────────────────┘
```

- **Gateway**（`gateway/`）：FastAPI + SQLite 盲中转，只保存站点/设备公钥、openid、会话 token hash 等元数据。
- **插件**（`plugins.v3/agenttrustrelaystd/`）：出站 WSS 连接器 + 配对 + 全部管理 API。
- **小程序**：见 [moviepilot-relay-miniapp](https://github.com/chendouzi111/moviepilot-relay-miniapp)。

## 功能特性

### 中转与配对

- 插件页生成一次性绑定二维码（120 秒有效），每次生成随机 `confirm_code`（本次安全码），与小程序扫码后显示的安全码核对。
- 绑定 `openid ↔ site ↔ device`；小程序只显示该 openid 绑定的站点，不暴露其它站点。
- 设备 X25519 密钥对；私钥只存小程序本地，公钥经 Gateway 转发给插件。
- 请求/响应/SSE 流全部端到端加密；Gateway 只转发 `{site_id, device_id, box}`。
- 连接守护每 30 秒检查连接，断线自动重连。

### 小程序管理能力（原 AgentTrust 全部能力）

- **授信名单**：`trusted_users` 中的普通用户可使用智能体；管理员（`super_user`）默认放行。
- **通知聚合**：订阅成功 / 开始下载 / 入库完成，按登录用户聚合，带海报、评分、主演。
- **微信订阅消息推送**：绑定 openid、记录授权额度（上限 50）、后台扫描 outbox 推送；失败自动刷新 access_token 重试；下载开始事件缺少主演/评分时按片名+年份搜索媒体详情补齐。
- **站点管理（仅管理员）**：站点状态、站点签到（自给执行）、站点刷新、保号现场查询（内置规则）、GitHub 网络检测。
- **插件与系统管理（仅管理员）**：已安装插件列表、启用/停用（配置 `enabled` 位，不卸载实例）、重载、系统状态摘要。

## 安装插件

### 1. 从插件市场安装

本仓库是统一的 MoviePilot 插件仓库，一个仓库地址同时提供两个插件：

| 插件 ID | 名称 | 说明 |
| --- | --- | --- |
| `AgentTrustRelayStd` | 微信互联中转（标准版） | 连接外部 Relay Gateway |
| `AgentTrustRelay` | 微信互联中转（全能版） | 插件内置 Relay Gateway、阿里云 ESA/DDNS 自动回源 |

在 MoviePilot「插件市场」添加本仓库地址：

```
https://github.com/chendouzi111/moviepilot-agenttrust-relay
```

即可看到并安装两个版本。也可以在插件设置里把该地址加入 `PLUGIN_MARKET`。

### 2. 放到本地插件仓库（备用）

把 `plugins.v3/agenttrustrelaystd/` 复制到 MoviePilot 的本地插件目录，例如：

```bash
cp -r plugins.v3/agenttrustrelaystd /config/local-plugins/plugins.v3/
```

并把 `package.v3.json` 合并进 `/config/local-plugins/package.v3.json`（或直接覆盖，如果本地只有这一个插件）。

### 3. 本地安装 / 重装

```bash
curl -X GET "http://127.0.0.1:3000/api/v1/plugin/install/AgentTrustRelayStd?force=true" \
  -H "X-API-KEY: <API_TOKEN>"
```

### 4. 配置

在 MoviePilot 插件页「微信互联中转」填写：

| 配置项 | 说明 |
| --- | --- |
| `enabled` | 启用插件 |
| `gateway_url` | `wss://relay.example.com/api/relay/connector/ws` |
| `site_name` | 站点显示名称（如 `我家的 NAS`） |
| `trusted_users` | 可使用智能体的普通用户名单（管理员默认可用） |

> 微信小程序 AppID / AppSecret / 订阅消息模板 ID / 跳转版本统一配置在 **Gateway** 的 `.env` 中，插件不再保存这些密钥。

保存后插件页显示「Gateway 连接：已连接」和绑定二维码。

> 共享版只需要本插件；`AgentTrust`、`PTSiteSignIn`、`PTDepilerMp` 可以停用。

## 部署 Gateway

`gateway/` 目录包含完整源码与部署文件：

- `app.py`：FastAPI 网关（微信登录、站点绑定、配对、E2E RPC、WSS 连接器、健康检查）
- `requirements.txt`、`Dockerfile`、`docker-compose.yml`
- `nginx-relay.conf`：Nginx 反代示例（WebSocket Upgrade、关闭 RPC 缓冲、TLS）
- `README.md`：接口与环境变量说明

### 预构建镜像（可选）

本仓库已通过 GitHub Actions 自动构建并发布 Gateway 镜像（公开可拉取）：

```bash
docker pull ghcr.io/chendouzi111/relay-gateway:latest
```

使用镜像时，把 `docker-compose.yml` 里的 `build: .` 换成 `image: ghcr.io/chendouzi111/relay-gateway:latest` 即可，无需在服务器上构建。当前服务器上的 `relay-gateway` 容器就是用 `gateway/` 的 Dockerfile 本地构建运行的，两种方式等价。

核心步骤：

1. 准备一台有公网 IP 的服务器 + 域名 + HTTPS 证书。
2. 把 `gateway/` 上传到 `/opt/relay-gateway`，写入 `.env`（`RELAY_WX_APPID`、`RELAY_WX_SECRET`、`RELAY_WX_TEMPLATE_ID`、`RELAY_WX_STATE`、`RELAY_PUBLIC_BASE_URL`；首次打开管理页可直接创建管理员账号密码，无需把密码写进 env）。
3. `docker compose up -d --build`（容器监听 `127.0.0.1:18787`）。
4. 配置 Nginx 反代（参考 `gateway/nginx-relay.conf`）。
5. 验证：`curl https://relay.example.com/api/relay/healthz` → `{"ok":true,"sites_online":1}`。

详细步骤见 [docs/deploy.md](docs/deploy.md)。

### 网关管理页

- 访问 `https://<域名>/admin`：首次使用会引导创建管理员账号和密码；账号、密码哈希（scrypt）保存在数据库，之后可在管理页修改账号或密码，不需要在 `.env` 保存明文密码。
- 默认小程序配置（AppID / AppSecret / 订阅模板 ID / Gateway 公开地址）只有一份：默认使用部署者 env 配置且管理页不回显；填入他人的小程序信息后才覆盖默认配置，覆盖后除 AppSecret 外均明文显示，清空并保存可恢复默认。
- 不区分小程序跳转版本，管理页不提供版本配置。
- 站点授权以列表展示：站点名称、openid、可绑定数、授权状态、用户授权、保存；点击站点可展开其余绑定用户。
- 第一个绑定用户为站点管理员；后续用户为普通用户，普通用户不能修改可绑定数，只能设置用户授权。
- 站点名称由插件上报并写入数据库，管理页只读，不允许修改；网关对站点名称做非空和全局唯一校验。
- 新站点使用默认配置时默认「待授权」，可改默认「已授权」；每站点绑定用户上限默认 1。
- 登录会话为 HttpOnly + Secure + SameSite=Strict 签名 Cookie，12 小时过期；写操作需要 CSRF token；同一 IP 连续失败 5 次锁定 10 分钟；修改密码后旧会话立即失效。

## 隐私与安全

- Gateway 只做盲中转：SQLite 只存站点公钥/密钥 hash、openid、设备公钥、会话 token hash；不存 MP 账号密码、JWT、聊天内容、订阅与通知明文。
- 绑定二维码一次性、120 秒过期；每次随机安全码防伪造。
- 微信订阅消息推送由 NAS 插件直接调用微信接口（明文片名/主演/评分），不经过 Gateway 存储。
- 插件内置的 PyNaCl 随包提供（`vendor/nacl/`），不依赖宿主环境安装。

## 仓库结构

```text
.
├─ package.v3.json                 # 插件包元数据（AgentTrustRelayStd 1.1.6）
├─ plugins.v3/agenttrustrelaystd/
│  ├─ __init__.py                  # 插件本体（连接器 + 全部管理接口）
│  ├─ relay_core.py                # WSS 连接器与 E2E 转发核心
│  ├─ trust_api.py                 # 授信/通知/推送/站点/插件/系统管理 API
│  ├─ selfservice.py               # 保号（内置规则）/ 签到（自建实例）
│  ├─ deps/ptdepiler_rules/        # 内置保号规则模块与 258 个站点规则
│  └─ vendor/nacl/                 # 随包 PyNaCl
├─ gateway/                        # Relay Gateway（FastAPI + SQLite）
├─ docs/
│  ├─ deploy.md                    # 部署与联调
│  └─ api.md                       # 插件与网关接口
├─ assets/                         # banner / icon
└─ CHANGELOG.md
```

## 相关仓库

- 共享版小程序：[chendouzi111/moviepilot-relay-miniapp](https://github.com/chendouzi111/moviepilot-relay-miniapp)
- 已停更的直连版插件：[chendouzi111/moviepilot-agenttrust](https://github.com/chendouzi111/moviepilot-agenttrust)
- 已停更的直连版小程序：[chendouzi111/moviepilot-agent-miniapp](https://github.com/chendouzi111/moviepilot-agent-miniapp)

## 许可证

[MIT](LICENSE)


## 中心服务 Hub（可选）

多个网关共享同一个小程序时，可启用 Hub 模式：AppID/AppSecret 只保存在 Hub，网关通过 `gateway_id + gateway_secret` 调 Hub 换取网关专属用户标识 `uid`，订阅消息配额和发送也由 Hub 统一管理。未开启时保持原有单机模式。

- Hub 仓库：https://github.com/chendouzi111/moviepilot-agenttrust-hub
- 标准版在网关管理页填写 Hub 地址、Gateway ID、Gateway Secret；全能版在插件配置中填写。
