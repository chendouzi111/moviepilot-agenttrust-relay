"""AgentTrustRelayStd：基础版插件（独立插件 ID），把本机 MoviePilot 通过出站 WSS 长连接接到 Relay Gateway。

- NAS 不需要公网 IP
- 端到端加密：Gateway 只转发 {site_id, device_id, 密文}；解密只在本插件与小程序之间
- 配对：插件生成一次性二维码（微信扫码），绑定 openid ↔ 站点设备
"""
import base64
import json
import os
import re
import secrets
import sys
import threading
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from fastapi import Depends

from app.plugins import _PluginBase
from app.schemas.token import TokenPayload
from app.sdk.logging import logger
from app.sdk.security import verify_token

_PKG_DIR = os.path.dirname(os.path.abspath(__file__))
_VENDOR_DIR = os.path.join(_PKG_DIR, "vendor")
if _VENDOR_DIR not in sys.path:
    sys.path.insert(0, _VENDOR_DIR)
if _PKG_DIR not in sys.path:
    sys.path.insert(0, _PKG_DIR)

try:
    from .relay_core import RelayConnectorCore, b64e, fingerprint_of
except Exception:  # pragma: no cover
    from relay_core import RelayConnectorCore, b64e, fingerprint_of

try:
    from .trust_api import TrustApiMixin
except Exception:  # pragma: no cover
    from trust_api import TrustApiMixin

try:
    from .gateway_detect import detect_gateway_settings
except Exception:  # pragma: no cover
    from gateway_detect import detect_gateway_settings


def cron_from_schedule(date_text: str, time_text: str) -> Tuple[str, str]:
    """把用户选择的日期/时间转换为 cron 表达式。返回 (cron, 错误信息)。"""
    time_text = str(time_text or "").strip() or "08:00"
    m = re.match(r"^(\d{1,2}):(\d{2})$", time_text)
    if not m:
        return "", "执行时间格式应为 HH:MM"
    hour = int(m.group(1))
    minute = int(m.group(2))
    if hour < 0 or hour > 23 or minute < 0 or minute > 59:
        return "", "执行时间超出范围"
    date_text = str(date_text or "").strip()
    if date_text:
        try:
            dt = datetime.strptime(date_text, "%Y-%m-%d")
        except ValueError:
            return "", "执行日期格式应为 YYYY-MM-DD"
        return f"{minute} {hour} {dt.day} {dt.month} *", ""
    return f"{minute} {hour} * * *", ""


class AgentTrustRelayStd(TrustApiMixin, _PluginBase):
    """MoviePilot 微信小程序连接器（端到端加密）+ 小程序整套管理能力（授信/通知/推送/站点/插件/系统）。"""

    plugin_name = "微信互联标准版"
    plugin_desc = "MP小程序公共版配套插件：端到端加密连接 Relay Gateway，并内置授信/通知/微信推送/站点签到保号/插件与系统管理（仅管理员）等全部小程序能力。"
    plugin_icon = "agenttrustrelay.png"
    plugin_version = "1.5.3"
    plugin_label = "工具,微信,中转"
    plugin_author = "chendouzi"
    author_url = "https://github.com/chendouzi111"
    plugin_config_prefix = "agenttrustrelaystd_"
    plugin_order = 101
    auth_level = 1

    _enabled = False
    _gateway_url = ""
    _gateway_api_base = ""
    _gateway_ws_url = ""
    _gateway_mode = ""
    _gateway_detected = False
    _site_name = ""
    _core: Optional[RelayConnectorCore] = None
    _identity: Dict[str, str] = {}
    _devices: Dict[str, str] = {}
    _auto_signin_enabled = False
    _auto_signin_date = ""
    _auto_signin_time = "08:00"
    _auto_signin_cron = ""
    _lock = threading.RLock()

    def init_plugin(self, config: Optional[dict] = None):
        self.stop_service()
        self._enabled = False
        self._gateway_url = ""
        self._gateway_api_base = ""
        self._gateway_ws_url = ""
        self._gateway_mode = ""
        self._gateway_detected = False
        self._site_name = ""
        self._auto_signin_enabled = False
        self._auto_signin_date = ""
        self._auto_signin_time = "08:00"
        self._auto_signin_cron = ""
        if not config:
            self.init_trust_config({})
            return
        legacy_wx_keys = [
            key for key in ("wechat_appid", "wechat_appsecret", "wechat_template_id", "wechat_state")
            if key in config
        ]
        if legacy_wx_keys:
            clean_config = {key: value for key, value in config.items() if key not in legacy_wx_keys}
            try:
                self.update_config(clean_config)
                logger.info(f"微信互联标准版：已从插件配置移除旧版微信密钥项 {legacy_wx_keys}")
            except Exception as error:  # noqa: BLE001
                logger.warning(f"微信互联标准版：清理旧版微信配置失败：{error}")
            config = clean_config
        self._enabled = bool(config.get("enabled"))
        self._gateway_url = str(config.get("gateway_url") or "").strip()
        self._resolve_gateway()
        self._site_name = str(config.get("site_name") or "").strip()[:64]
        self._auto_signin_enabled = bool(config.get("auto_signin_enabled"))
        self._auto_signin_date = str(config.get("auto_signin_date") or "").strip()
        self._auto_signin_time = str(config.get("auto_signin_time") or "08:00").strip() or "08:00"
        self._auto_signin_cron = ""
        if self._auto_signin_enabled:
            cron, err = cron_from_schedule(self._auto_signin_date, self._auto_signin_time)
            if err:
                logger.warning(f"微信互联标准版：自动签到时间配置无效：{err}")
            else:
                self._auto_signin_cron = cron
        self.init_trust_config(config)
        self._prepare_identity()
        if self._enabled and self._gateway_url:
            self._start_core()

    def get_state(self) -> bool:
        return self._enabled

    def _prepare_identity(self) -> None:
        """加载或生成站点身份（X25519 密钥对 + site_id + secret），持久化到插件数据。"""
        try:
            data = self.get_data("identity") or {}
        except Exception:
            data = {}
        if isinstance(data, dict) and data.get("site_id") and data.get("priv") and data.get("secret"):
            self._identity = dict(data)
            if self._site_name and self._identity.get("name") != self._site_name:
                self._identity["name"] = self._site_name
                try:
                    self.save_data("identity", self._identity)
                except Exception:
                    pass
        else:
            from nacl.public import PrivateKey

            priv = PrivateKey.generate()
            pub = base64.b64encode(bytes(priv.public_key)).decode("ascii")
            self._identity = {
                "site_id": "site_" + secrets.token_hex(8),
                "secret": secrets.token_urlsafe(24),
                "priv": base64.b64encode(bytes(priv)).decode("ascii"),
                "pub": pub,
                "name": self._site_name or "MoviePilot NAS",
            }
            try:
                self.save_data("identity", self._identity)
            except Exception as error:  # noqa: BLE001
                logger.error(f"微信互联标准版：保存站点身份失败：{error}")
        if not self._identity.get("name"):
            self._identity["name"] = "MoviePilot NAS"
        try:
            devs = self.get_data("devices") or {}
            self._devices = {str(k): str(v) for k, v in devs.items()} if isinstance(devs, dict) else {}
        except Exception:
            self._devices = {}

    def _save_devices(self, devices: Dict[str, str]) -> None:
        self._devices = dict(devices)
        try:
            self.save_data("devices", self._devices)
        except Exception as error:  # noqa: BLE001
            logger.error(f"微信互联标准版：保存设备列表失败：{error}")

    def _resolve_gateway(self) -> None:
        """只填域名时自动识别独立网关或插件版网关，并缓存 API/WS 地址。"""
        self._gateway_api_base = ""
        self._gateway_ws_url = ""
        self._gateway_mode = ""
        self._gateway_detected = False
        if not self._gateway_url:
            return
        try:
            info = detect_gateway_settings(self._gateway_url)
            self._gateway_mode = str(info.get("mode") or "standalone")
            self._gateway_detected = bool(info.get("detected"))
            self._gateway_api_base = str(info.get("api_base") or "")
            self._gateway_ws_url = str(info.get("ws_url") or "")
            if self._gateway_detected:
                logger.info(f"微信互联标准版：已识别网关类型 {self._gateway_mode}，接口 {self._gateway_api_base}")
            else:
                logger.warning(f"微信互联标准版：自动识别网关类型失败（{self._gateway_url}），暂按独立网关连接")
        except Exception as error:  # noqa: BLE001
            logger.warning(f"微信互联标准版：网关地址解析失败：{error}")

    def _start_core(self) -> None:
        if not self._gateway_ws_url and self._gateway_url:
            self._resolve_gateway()
        if not self._gateway_ws_url:
            logger.warning("微信互联标准版：网关地址无效，跳过连接器启动")
            return
        with self._lock:
            if self._core is not None and self._core.is_alive():
                return
            self._core = RelayConnectorCore(
                gateway_url=self._gateway_ws_url,
                identity=self._identity,
                devices=self._devices,
                save_devices=self._save_devices,
                plugin_id=self.__class__.__name__,
            )
            self._core.start()
            logger.info(f"微信互联标准版：连接器已启动 site_id={self._core.site_id} 指纹={self._core.share_code}")

    def _ensure_core(self) -> None:
        if not (self._enabled and self._gateway_url):
            return
        if not self._gateway_ws_url:
            self._resolve_gateway()
        elif not self._gateway_detected and not (self._core and self._core.connected):
            # 启动时网关暂时不可达（按独立网关兜底）；守护周期重试识别，识别到插件版网关时切换连接地址。
            old_ws = self._gateway_ws_url
            self._resolve_gateway()
            if self._gateway_ws_url and old_ws and self._gateway_ws_url != old_ws:
                self.stop_service()
        if self._core is None or not self._core.is_alive():
            self._start_core()

    def auto_signin_tick(self) -> None:
        """每分钟检查一次自动签到计划，命中 cron 且当天未执行时触发签到。"""
        if not (self._enabled and self._auto_signin_enabled and self._auto_signin_cron):
            return
        parts = self._auto_signin_cron.split()
        if len(parts) != 5:
            return
        try:
            minute, hour = int(parts[0]), int(parts[1])
        except ValueError:
            return
        dom, month = parts[2], parts[3]
        now = datetime.now()
        today = now.strftime("%Y-%m-%d")
        if self._auto_signin_date and today != self._auto_signin_date:
            return
        if now.minute != minute or now.hour != hour:
            return
        if dom != "*" and dom != str(now.day):
            return
        if month != "*" and month != str(now.month):
            return
        key = today + " " + now.strftime("%H:%M")
        if self.get_data("auto_signin_last") == key:
            return
        try:
            try:
                from . import selfservice as _ss
            except Exception:  # pragma: no cover
                import selfservice as _ss  # type: ignore
            started, message = _ss.signin_start(False, inst=self)
            self.save_data("auto_signin_last", key)
            self.save_data("auto_signin_result", {"time": key, "started": bool(started), "message": str(message)})
            logger.info(f"微信互联标准版：定时自动签到已触发 {key} ({message})")
        except Exception as error:  # noqa: BLE001
            logger.error(f"微信互联标准版：定时自动签到失败：{error}")

    def get_service(self) -> Optional[List[Dict[str, Any]]]:
        services: List[Dict[str, Any]] = []
        try:
            from apscheduler.triggers.interval import IntervalTrigger

            if self._enabled and self._gateway_url:
                services.append(
                    {
                        "id": "AgentTrustRelayStd.Watchdog",
                        "name": "微信互联标准版 - 连接守护",
                        "trigger": IntervalTrigger(seconds=30),
                        "func": self._ensure_core,
                        "kwargs": {},
                    }
                )
            if self._enabled and self._auto_signin_enabled and self._auto_signin_cron:
                services.append(
                    {
                        "id": "AgentTrustRelayStd.AutoSignIn",
                        "name": "微信互联标准版 - 定时自动站点签到",
                        "trigger": IntervalTrigger(seconds=30),
                        "func": self.auto_signin_tick,
                        "kwargs": {},
                    }
                )
            if self._enabled and self._gateway_url:
                services.append(
                    {
                        "id": "AgentTrustRelayStd.WxSubscribePush",
                        "name": "微信互联标准版 - 微信订阅消息推送",
                        "trigger": IntervalTrigger(seconds=15),
                        "func": self.wx_push_pending,
                        "kwargs": {},
                    }
                )
        except Exception as error:  # noqa: BLE001
            logger.error(f"微信互联标准版：注册后台服务失败：{error}")
        return services

    def stop_service(self) -> None:
        with self._lock:
            core = self._core
            self._core = None
        if core is not None:
            try:
                core.stop()
            except Exception:
                pass

    # ------------------------------------------------------------------ gateway HTTP helpers
    def _http_base(self) -> str:
        if self._gateway_api_base:
            return self._gateway_api_base
        if not self._gateway_url:
            return ""
        url = self._gateway_url
        if "://" not in url:
            url = "https://" + url
        if url.startswith("wss://"):
            url = "https://" + url[6:]
        elif url.startswith("ws://"):
            url = "http://" + url[5:]
        parsed = urllib.parse.urlparse(url)
        return f"{parsed.scheme}://{parsed.netloc}"

    def _create_pair_qr(self) -> Dict[str, Any]:
        if not self._identity.get("site_id"):
            self._prepare_identity()
        # 配置了 site_name 时同步更新
        if self._site_name and self._core is not None:
            self._core.identity["name"] = self._site_name
        url = self._http_base() + "/api/relay/site/pair/create"
        req = urllib.request.Request(
            url,
            method="POST",
            data=b"{}",
            headers={
                "Content-Type": "application/json",
                "X-Site-Id": self._identity["site_id"],
                "X-Site-Secret": self._identity["secret"],
            },
        )
        # 不走系统代理，直连 Gateway（NAS 可直连公网）
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            with opener.open(req, timeout=8) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as error:
            try:
                body = json.loads(error.read().decode("utf-8"))
                detail = body.get("detail") or body.get("message") or str(error.code)
            except Exception:
                detail = str(error.code)
            raise RuntimeError(str(detail))
        if not data.get("success"):
            raise RuntimeError(str(data.get("message") or "生成绑定码失败"))
        return data.get("data") or {}

    # ------------------------------------------------------------------ API
    @staticmethod
    def _is_admin(payload: TokenPayload) -> bool:
        return bool(payload and payload.super_user)

    def _status_dict(self) -> Dict[str, Any]:
        core = self._core
        self._prepare_identity()
        connected = bool(core and core.connected)
        return {
            "enabled": self._enabled,
            "gateway_url": self._gateway_url,
            "gateway_mode": self._gateway_mode,
            "gateway_api_base": self._gateway_api_base,
            "gateway_ws_url": self._gateway_ws_url,
            "site_id": self._identity.get("site_id"),
            "share_code": fingerprint_of(self._identity.get("pub", "")),
            "site_name": self._identity.get("name"),
            "connected": connected,
            "devices": len(self._devices),
            "last_error": (core.last_error if core else ""),
        }

    def api_relay_status(self, payload: TokenPayload = Depends(verify_token)) -> Dict[str, Any]:
        if not self._is_admin(payload):
            return {"success": False, "message": "暂不可用"}
        return {"success": True, "data": self._status_dict()}

    def api_relay_pair_qr(self, payload: TokenPayload = Depends(verify_token)) -> Dict[str, Any]:
        if not self._is_admin(payload):
            return {"success": False, "message": "暂不可用"}
        if not (self._enabled and self._gateway_url):
            return {"success": False, "message": "插件未启用或未配置 Gateway 地址"}
        if not str(self._site_name or "").strip():
            return {"success": False, "message": "站点名称不能为空，请在插件配置中填写站点显示名称"}
        if not self._devices and self._core is not None and not self._core.connected:
            # 首次配对需要 Connector 在线注册站点
            return {"success": False, "message": "连接器尚未连上 Gateway，请稍后重试"}
        try:
            data = self._create_pair_qr()
        except Exception as error:  # noqa: BLE001
            return {"success": False, "message": f"生成绑定二维码失败：{error}"}
        data["share_code"] = fingerprint_of(self._identity.get("pub", ""))
        # 本次绑定二维码专属的随机安全码（每次生成都不同，120 秒过期）
        data["confirm_code"] = data.get("confirm_code") or ""
        data["site_id"] = self._identity.get("site_id")
        data["connected"] = bool(self._core and self._core.connected)
        return {"success": True, "data": data}

    def api_relay_unpair(self, device_id: str = "", payload: TokenPayload = Depends(verify_token)) -> Dict[str, Any]:
        if not self._is_admin(payload):
            return {"success": False, "message": "暂不可用"}
        device_id = str(device_id or "").strip()
        if not device_id or device_id not in self._devices:
            return {"success": False, "message": "设备不存在"}
        devs = dict(self._devices)
        devs.pop(device_id, None)
        self._save_devices(devs)
        if self._core is not None:
            self._core.devices = dict(devs)
        return {"success": True, "message": "已解绑设备"}

    def get_api(self) -> List[Dict[str, Any]]:
        return [
            {
                "path": "/relay/status",
                "endpoint": self.api_relay_status,
                "methods": ["GET"],
                "auth": "bear",
                "summary": "中转连接状态（仅管理员）",
            },
            {
                "path": "/relay/pair/qr",
                "endpoint": self.api_relay_pair_qr,
                "methods": ["GET"],
                "auth": "bear",
                "summary": "生成微信绑定二维码（仅管理员）",
            },
            {
                "path": "/relay/unpair",
                "endpoint": self.api_relay_unpair,
                "methods": ["POST"],
                "auth": "bear",
                "summary": "解绑设备（仅管理员）",
            },
            {
                "path": "/trusted",
                "endpoint": self.api_trusted,
                "methods": ["GET"],
                "auth": "apikey",
                "summary": "查询授信用户名单",
            },
            {
                "path": "/check",
                "endpoint": self.api_check,
                "methods": ["GET"],
                "auth": "bear",
                "summary": "校验当前登录用户是否可使用智能体",
            },
            {
                "path": "/notifications",
                "endpoint": self.api_notifications,
                "methods": ["GET"],
                "auth": "bear",
                "summary": "查询当前登录用户的最近通知",
            },
            {
                "path": "/wx/bind",
                "endpoint": self.api_wx_bind,
                "methods": ["POST"],
                "auth": "bear",
                "summary": "绑定当前用户的微信 openid（wx.login code 换取）",
            },
            {
                "path": "/wx/quota",
                "endpoint": self.api_wx_quota,
                "methods": ["POST"],
                "auth": "bear",
                "summary": "上报微信订阅消息授权次数",
            },
            {
                "path": "/wx/status",
                "endpoint": self.api_wx_status,
                "methods": ["GET"],
                "auth": "bear",
                "summary": "查询微信绑定与剩余推送次数",
            },
            {
                "path": "/site/status",
                "endpoint": self.api_site_status,
                "methods": ["GET"],
                "auth": "bear",
                "summary": "站点状态与用户数据（仅管理员）",
            },
            {
                "path": "/site/signin/start",
                "endpoint": self.api_site_signin_start,
                "methods": ["POST"],
                "auth": "bear",
                "summary": "开始站点签到（仅管理员）",
            },
            {
                "path": "/site/signin/result",
                "endpoint": self.api_site_signin_result,
                "methods": ["GET"],
                "auth": "bear",
                "summary": "查询站点签到结果（仅管理员）",
            },
            {
                "path": "/site/refresh/start",
                "endpoint": self.api_site_refresh_start,
                "methods": ["POST"],
                "auth": "bear",
                "summary": "开始站点刷新（连接测试 + 用户数据，仅管理员）",
            },
            {
                "path": "/site/refresh/result",
                "endpoint": self.api_site_refresh_result,
                "methods": ["GET"],
                "auth": "bear",
                "summary": "查询站点刷新结果（仅管理员）",
            },
            {
                "path": "/site/keep/start",
                "endpoint": self.api_site_keep_start,
                "methods": ["POST"],
                "auth": "bear",
                "summary": "开始保号现场查询：刷新站点用户数据并计算缺口（仅管理员）",
            },
            {
                "path": "/site/keep/result",
                "endpoint": self.api_site_keep_result,
                "methods": ["GET"],
                "auth": "bear",
                "summary": "查询保号现场查询结果（仅管理员）",
            },
            {
                "path": "/admin/plugins",
                "endpoint": self.api_admin_plugins,
                "methods": ["GET"],
                "auth": "bear",
                "summary": "已安装插件列表（仅管理员）",
            },
            {
                "path": "/admin/plugin/toggle",
                "endpoint": self.api_admin_plugin_toggle,
                "methods": ["POST"],
                "auth": "bear",
                "summary": "启用/停用插件（仅管理员）",
            },
            {
                "path": "/admin/plugin/reload",
                "endpoint": self.api_admin_plugin_reload,
                "methods": ["POST"],
                "auth": "bear",
                "summary": "重载插件（仅管理员）",
            },
            {
                "path": "/admin/system",
                "endpoint": self.api_admin_system,
                "methods": ["GET"],
                "auth": "bear",
                "summary": "系统状态摘要（仅管理员）",
            },
            {
                "path": "/admin/logs",
                "endpoint": self.api_admin_logs,
                "methods": ["GET"],
                "auth": "bear",
                "summary": "读取系统日志（仅管理员）",
            },
            {
                "path": "/net/check",
                "endpoint": self.api_net_check,
                "methods": ["POST"],
                "auth": "bear",
                "summary": "网络状态检测：GitHub 等（仅管理员）",
            },
        ]

    # ------------------------------------------------------------------ UI
    def get_form(self) -> Tuple[Optional[List[dict]], Dict[str, Any]]:
        return [
            {
                "component": "VForm",
                "content": [
                    {
                        "component": "VRow",
                        "content": [
                            {
                                "component": "VCol",
                                "props": {"cols": 12, "md": 6},
                                "content": [
                                    {
                                        "component": "VSwitch",
                                        "props": {
                                            "model": "enabled",
                                            "label": "启用插件",
                                            "hint": "启用后自动连接 Relay Gateway",
                                            "persistent-hint": True,
                                        },
                                    }
                                ],
                            },
                            {
                                "component": "VCol",
                                "props": {"cols": 12, "md": 6},
                                "content": [
                                    {
                                        "component": "VTextField",
                                        "props": {
                                            "model": "gateway_url",
                                            "label": "网关域名",
                                            "placeholder": "relay.example.com",
                                            "hint": "只填域名即可，自动识别独立网关或插件版网关",
                                            "persistent-hint": True,
                                        },
                                    }
                                ],
                            },
                            {
                                "component": "VCol",
                                "props": {"cols": 12, "md": 6},
                                "content": [
                                    {
                                        "component": "VTextField",
                                        "props": {
                                            "model": "site_name",
                                            "label": "站点显示名称",
                                            "placeholder": "我家的 NAS",
                                        },
                                    }
                                ],
                            },
                        ],
                    },
                    {
                        "component": "VRow",
                        "content": [
                            {
                                "component": "VCol",
                                "props": {"cols": 12, "md": 4},
                                "content": [
                                    {
                                        "component": "VSwitch",
                                        "props": {
                                            "model": "auto_signin_enabled",
                                            "label": "定时自动站点签到",
                                            "hint": "开启后按下面日期时间自动执行站点签到",
                                            "persistent-hint": True,
                                        },
                                    }
                                ],
                            },
                            {
                                "component": "VCol",
                                "props": {"cols": 12, "md": 4},
                                "content": [
                                    {
                                        "component": "VTextField",
                                        "props": {
                                            "model": "auto_signin_date",
                                            "label": "执行日期（留空=每天）",
                                            "type": "date",
                                            "hint": "留空表示每天执行；选择日期后仅在当天执行一次",
                                            "persistent-hint": True,
                                        },
                                    }
                                ],
                            },
                            {
                                "component": "VCol",
                                "props": {"cols": 12, "md": 4},
                                "content": [
                                    {
                                        "component": "VTextField",
                                        "props": {
                                            "model": "auto_signin_time",
                                            "label": "执行时间",
                                            "type": "time",
                                            "hint": "保存后自动转换为 cron 表达式执行",
                                            "persistent-hint": True,
                                        },
                                    }
                                ],
                            },
                        ],
                    },
                ],
            },
        ] + self.get_trust_form_fields(), {
            "enabled": False,
            "gateway_url": "",
            "site_name": "我家的 NAS",
            "auto_signin_enabled": False,
            "auto_signin_date": "",
            "auto_signin_time": "08:00",
            "trusted_users": [],
        }

    def get_page(self) -> Optional[List[dict]]:
        if not self._enabled:
            return [
                {
                    "component": "VAlert",
                    "props": {"type": "warning", "variant": "tonal", "text": "插件未启用。"},
                }
            ]
        status = self._status_dict()
        comps: List[dict] = [
            {
                "component": "VAlert",
                "props": {
                    "type": "success" if status["connected"] else "warning",
                    "variant": "tonal",
                    "text": f"Gateway 连接：{'已连接' if status['connected'] else '未连接'} · 站点 {status['site_id']} · 已绑定设备 {status['devices']} 台",
                },
            }
        ]
        if not status["connected"]:
            comps.append(
                {
                    "component": "VAlert",
                    "props": {
                        "type": "info",
                        "variant": "tonal",
                        "text": "正在连接 Gateway（检查 Gateway 地址与网络）。连接成功后刷新本页即可生成绑定二维码。",
                    },
                }
            )
            return comps
        try:
            data = self._create_pair_qr()
            comps.append(
                {
                    "component": "VAlert",
                    "props": {
                        "type": "info",
                        "variant": "tonal",
                        "text": f"请用微信打开「MP小程序公共版」小程序，点「绑定 NAS」扫描下方二维码。本次安全码：{data.get('confirm_code') or '-'}（每次刷新随机生成，有效期 {data.get('expires_in', 120)} 秒），请与小程序里显示的安全码核对一致后确认绑定。",
                    },
                }
            )
            comps.append(
                {
                    "component": "VImg",
                    "props": {
                        "src": data.get("qr_data_uri") or "",
                        "width": 240,
                        "height": 240,
                        "alt": "微信绑定二维码",
                    },
                }
            )
        except Exception as error:  # noqa: BLE001
            comps.append(
                {
                    "component": "VAlert",
                    "props": {
                        "type": "error",
                        "variant": "tonal",
                        "text": f"生成绑定二维码失败：{error}",
                    },
                }
            )
        if self._auto_signin_enabled and self._auto_signin_cron:
            date_text = self._auto_signin_date or "每天"
            schedule_text = f"定时自动签到：{date_text} {self._auto_signin_time} 执行（cron: {self._auto_signin_cron}）"
            last = self.get_data("auto_signin_result")
            if isinstance(last, dict) and last.get("time"):
                schedule_text += f"；最近触发：{last.get('time')}（{last.get('message')}）"
        elif self._auto_signin_enabled:
            schedule_text = "定时自动签到配置无效：请检查执行日期与时间格式。"
        else:
            schedule_text = "定时自动签到：未开启"
        comps.append({"component": "VAlert", "props": {"type": "info", "variant": "tonal", "text": schedule_text}})
        try:
            members_resp = self._gateway_request("/api/relay/site/members", timeout=5)
            mdata = members_resp.get("data") or {}
            members = mdata.get("members") or []
            comps.append({
                "component": "VAlert",
                "props": {
                    "type": "info",
                    "variant": "tonal",
                    "text": f"站点已绑定用户：{len(members)} / 上限 {mdata.get('max_openids', 1)} 人",
                },
            })
            if members:
                auth_text = {"inherit": "跟随站点", "pending": "待授权", "approved": "允许", "denied": "禁止"}
                rows = []
                for member in members:
                    rows.append({
                        "component": "tr",
                        "content": [
                            {"component": "td", "text": str(member.get("openid") or "")},
                            {"component": "td", "text": auth_text.get(str(member.get("auth_status") or "inherit"), "跟随站点")},
                            {"component": "td", "text": str(member.get("devices") or 0)},
                        ],
                    })
                comps.append({
                    "component": "VTable",
                    "props": {"hover": True},
                    "content": [
                        {"component": "thead", "content": [{"component": "tr", "content": [
                            {"component": "th", "text": "已绑定用户标识"},
                            {"component": "th", "text": "用户授权"},
                            {"component": "th", "text": "设备数"},
                        ]}]},
                        {"component": "tbody", "content": rows},
                    ],
                })
        except Exception as error:  # noqa: BLE001
            comps.append({
                "component": "VAlert",
                "props": {"type": "warning", "variant": "tonal", "text": f"读取已绑定用户列表失败：{error}"},
            })
        comps.extend(self.get_trust_page_components())
        return comps
