# 版本功能与区别（微信互联基础版）

## 版本历史

| 版本 | 说明 |
| --- | --- |
| **v1.2.0（当前）** | 移除 Hub 旧 openid 数据迁移相关调用 |
| v1.1.8 | 改名「微信互联基础版」；网关地址只需填域名，自动识别独立网关/插件版网关 |
| v1.1.7 | 优化插件包体积（移除冗余站点规则文件） |
| v1.1.6 | 订阅次数上限 200；绑定安全码回传 |
| v1.1.5 | 连接器上报 plugin_id |
| v1.1.4 | 独立插件 ID `AgentTrustRelayStd`，供与全能版同机共存 |
| v1.0.0 | 集成 AgentTrust 全部能力 |

## 与其他版本的区别

| 版本 | 插件 ID | 连接方式 | 内嵌网关 | ESA |
| --- | --- | --- | --- | --- |
| 微信互联基础版（本仓库） | `AgentTrustRelayStd` | 出站 WSS → 外部 Relay Gateway | 否 | 否 |
| 微信互联网关版 | `AgentTrustRelay` | 内嵌 Relay Gateway（可开关）或外部网关 | 是（默认开） | 可开关，默认关 |
| 微信直连标准版 | `AgentTrust` | 小程序直连 MoviePilot | 否 | 否 |
| 微信直连网关版 | `AgentTrustGateway` | 小程序直连 MoviePilot（可经 ESA 边缘） | 否 | 可开关，默认关 |
