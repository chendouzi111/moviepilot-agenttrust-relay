# 项目架构与连接架构（微信互联基础版）

## 连接架构

```text
┌──────────────┐   HTTPS(密文)   ┌──────────────────┐   WSS 出站(密文)   ┌─────────────────────────┐
│ MP小程序公共版 │ ─────────────▶ │ Relay Gateway     │ ◀──────────────── │ AgentTrustRelayStd 插件 │
│ （用户手机）  │ ◀───────────── │ （公网服务器）     │ ────────────────▶ │ （MoviePilot 容器）      │
└──────────────┘  流式加密分块   └──────────────────┘                   └────────────┬────────────┘
                                                                                       │ 本机 API
                                                                                       ▼
                                                                              MoviePilot v3 :3000
```

## 项目架构

```text
plugins.v3/agenttrustrelaystd/
├─ __init__.py        插件本体：配置/API/连接器/状态页
├─ trust_api.py       共享 API 实现（授信/通知/微信/站点/插件/系统）
├─ relay_core.py      端到端加密 WSS 连接器
├─ gateway_detect.py  网关地址自动识别
├─ selfservice.py     站点签到/保号规则自给执行
├─ vendor/            内置依赖
└─ deps/              内置保号规则
gateway/              Relay Gateway 独立部署源码（app.py、Dockerfile、nginx 配置等）
docs/                 文档
```

## 安全模型

- 设备侧 X25519 密钥对只存小程序本地；请求/响应/SSE 使用 NaCl box 加密。
- Gateway 不保存明文账号密码/JWT/聊天内容；仅保存站点/设备公钥、会话、绑定、配额等元数据。
- 插件只主动出站连接 Gateway，不接受公网入站。
- 仓库脱敏：不包含真实 AppID/AppSecret、域名、模板 ID、API Key。

## 数据流

1. 插件启动 → 解析网关域名 → 探测网关类型 → 建立 WSS 连接并 hello 注册站点。
2. 插件页生成二维码 → 小程序扫码 → Gateway 转发配对信息 → 小程序确认并提交设备公钥。
3. 小程序端请求（登录/会话/API）→ 加密信封 → Gateway `/api/relay/rpc/{site_id}` → WSS → 插件解密并调用 MoviePilot 本机 API → 响应加密回传。
