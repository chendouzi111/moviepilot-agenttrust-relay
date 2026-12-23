"""
MoviePilot Relay Gateway (Phase 1 MVP)

- Single shared WeChat mini program backend
- OpenID-bound sites: a site is only visible to the WeChat users who paired it
- End-to-end encrypted relay: Gateway only sees {site_id, device_id, box(base64)}
- Pairing: plugin page asks Gateway for a QR token; mini program scans it
- Connector: NAS plugin dials outbound WebSocket; Gateway multiplexes requests/SSE

The Gateway never sees MP credentials, JWTs, chat text, subscriptions or notifications.
"""
import asyncio
import base64
import hashlib
import json
import os
import secrets
import sqlite3
import threading
import time
from contextlib import asynccontextmanager
from typing import Any, Dict, Optional, Tuple

import httpx
import qrcode
import qrcode.image.svg
from fastapi import FastAPI, Header, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse, StreamingResponse

DB_PATH = os.environ.get("RELAY_DB", os.path.join(os.path.dirname(__file__), "relay.db"))
WX_APPID = os.environ.get("RELAY_WX_APPID", "")
WX_SECRET = os.environ.get("RELAY_WX_SECRET", "")
WX_TEMPLATE_ID = os.environ.get("RELAY_WX_TEMPLATE_ID", "").strip()
WX_STATE = os.environ.get("RELAY_WX_STATE", "trial").strip() or "trial"
WX_MOCK = os.environ.get("RELAY_WX_MOCK", "0") in ("1", "true", "yes")
PUBLIC_BASE_URL = os.environ.get("RELAY_PUBLIC_BASE_URL", "https://relay.example.com")
SESSION_TTL = int(os.environ.get("RELAY_SESSION_TTL", str(30 * 24 * 3600)))
PAIR_TTL = int(os.environ.get("RELAY_PAIR_TTL", "120"))
REQ_TIMEOUT = float(os.environ.get("RELAY_REQ_TIMEOUT", "90"))
LABEL = "MoviePilot Relay"

_lock = threading.RLock()
_conn: Optional[sqlite3.Connection] = None

# Runtime state (per process)
sites_ws: Dict[str, WebSocket] = {}
sites_ws_lock: Dict[str, asyncio.Lock] = {}
pending_req: Dict[str, asyncio.Future] = {}
pending_pair: Dict[str, asyncio.Future] = {}
stream_queues: Dict[str, asyncio.Queue] = {}


def _db() -> sqlite3.Connection:
    global _conn
    if _conn is None:
        _conn = sqlite3.connect(DB_PATH, check_same_thread=False, isolation_level=None)
        _conn.row_factory = sqlite3.Row
        _conn.execute("PRAGMA journal_mode=WAL")
        _conn.execute("PRAGMA synchronous=NORMAL")
    return _conn


def init_db() -> None:
    with _lock:
        db = _db()
        db.executescript(
            """
            CREATE TABLE IF NOT EXISTS sites(
                site_id TEXT PRIMARY KEY,
                name TEXT NOT NULL DEFAULT '',
                secret_hash TEXT NOT NULL,
                pubkey TEXT NOT NULL,
                fingerprint TEXT NOT NULL,
                created_at REAL NOT NULL,
                last_seen REAL
            );
            CREATE TABLE IF NOT EXISTS sessions(
                token_hash TEXT PRIMARY KEY,
                openid TEXT NOT NULL,
                created_at REAL NOT NULL,
                expires_at REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS memberships(
                openid TEXT NOT NULL,
                site_id TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'member',
                created_at REAL NOT NULL,
                PRIMARY KEY(openid, site_id)
            );
            CREATE TABLE IF NOT EXISTS devices(
                device_id TEXT PRIMARY KEY,
                site_id TEXT NOT NULL,
                openid TEXT NOT NULL,
                pubkey TEXT NOT NULL,
                created_at REAL NOT NULL,
                revoked INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS pair_tokens(
                token_hash TEXT PRIMARY KEY,
                site_id TEXT NOT NULL,
                expires_at REAL NOT NULL,
                used INTEGER NOT NULL DEFAULT 0,
                created_at REAL NOT NULL
            );
            """
        )


def db_row(sql: str, params: Tuple[Any, ...] = ()) -> Optional[sqlite3.Row]:
    with _lock:
        return _db().execute(sql, params).fetchone()


def db_all(sql: str, params: Tuple[Any, ...] = ()):
    with _lock:
        return _db().execute(sql, params).fetchall()


def db_run(sql: str, params: Tuple[Any, ...] = ()) -> None:
    with _lock:
        _db().execute(sql, params)


def sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def confirm_code_of(token: str, site_id: str) -> str:
    """Per-pairing random confirmation code derived from the one-time token."""
    digest = hashlib.sha256(f"{token}:{site_id}".encode("utf-8")).hexdigest().upper()[:8]
    return digest[:4] + "-" + digest[4:]


def fingerprint_of(pubkey_b64: str) -> str:
    """Short human-readable fingerprint of the NAS public key (SHA-256, 4 bytes)."""
    raw = base64.b64decode(pubkey_b64)
    digest = hashlib.sha256(raw).hexdigest().upper()[:8]
    return digest[:4] + "-" + digest[4:]


def get_openid(authorization: Optional[str]) -> str:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="unauthorized")
    token = authorization.split(" ", 1)[1].strip()
    if not token:
        raise HTTPException(status_code=401, detail="unauthorized")
    row = db_row("SELECT openid, expires_at FROM sessions WHERE token_hash=?", (sha256_hex(token),))
    if not row or row["expires_at"] < time.time():
        raise HTTPException(status_code=401, detail="session expired")
    return str(row["openid"])


def new_session(openid: str) -> str:
    token = secrets.token_urlsafe(32)
    now = time.time()
    db_run(
        "INSERT INTO sessions(token_hash, openid, created_at, expires_at) VALUES(?,?,?,?)",
        (sha256_hex(token), openid, now, now + SESSION_TTL),
    )
    return token


def site_public_dict(row: sqlite3.Row) -> Dict[str, Any]:
    return {
        "site_id": row["site_id"],
        "name": row["name"],
        "pubkey": row["pubkey"],
        "fingerprint": row["fingerprint"],
        "online": row["site_id"] in sites_ws,
    }


async def wx_code_to_openid(code: str) -> str:
    if WX_MOCK:
        return "mock_" + sha256_hex(code)[:20]
    if not WX_APPID or not WX_SECRET:
        raise HTTPException(status_code=503, detail="wechat appid/secret not configured")
    url = "https://api.weixin.qq.com/sns/jscode2session"
    async with httpx.AsyncClient(timeout=10, trust_env=False) as client:
        resp = await client.get(
            url,
            params={
                "appid": WX_APPID,
                "secret": WX_SECRET,
                "js_code": code,
                "grant_type": "authorization_code",
            },
        )
    data = resp.json()
    if not data.get("openid"):
        raise HTTPException(status_code=401, detail="wechat login failed: %s" % data.get("errcode"))
    return str(data["openid"])


_wx_access_token = ""
_wx_access_token_exp = 0.0
_wx_access_token_lock = asyncio.Lock()


async def wx_access_token(force: bool = False) -> str:
    """获取并缓存小程序 access_token（AppID/AppSecret 只保存在 Gateway）。"""
    global _wx_access_token, _wx_access_token_exp
    async with _wx_access_token_lock:
        now = time.time()
        if not force and _wx_access_token and now < _wx_access_token_exp - 60:
            return _wx_access_token
        if not WX_APPID or not WX_SECRET:
            raise HTTPException(status_code=503, detail="wechat appid/secret not configured")
        async with httpx.AsyncClient(timeout=10, trust_env=False) as client:
            resp = await client.get(
                "https://api.weixin.qq.com/cgi-bin/token",
                params={
                    "grant_type": "client_credential",
                    "appid": WX_APPID,
                    "secret": WX_SECRET,
                },
            )
        data = resp.json()
        token = str(data.get("access_token") or "")
        if not token:
            raise HTTPException(
                status_code=502,
                detail="get access_token failed: %s %s" % (data.get("errcode"), data.get("errmsg")),
            )
        _wx_access_token = token
        _wx_access_token_exp = now + int(data.get("expires_in") or 7200)
        return token


def auth_site(x_site_id: Optional[str], x_site_secret: Optional[str]) -> sqlite3.Row:
    if not x_site_id or not x_site_secret:
        raise HTTPException(status_code=401, detail="missing site credentials")
    row = db_row("SELECT * FROM sites WHERE site_id=?", (x_site_id,))
    if not row or row["secret_hash"] != sha256_hex(x_site_secret):
        raise HTTPException(status_code=401, detail="invalid site credentials")
    return row


def make_qr_data_uri(payload: str) -> str:
    img = qrcode.make(payload, image_factory=qrcode.image.svg.SvgPathImage, box_size=8, border=2)
    raw = img.to_string()
    return "data:image/svg+xml;base64," + base64.b64encode(raw).decode("ascii")


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield


app = FastAPI(title=LABEL, lifespan=lifespan)


@app.get("/api/relay/healthz")
async def healthz():
    return {"ok": True, "sites_online": len(sites_ws)}


@app.post("/api/relay/auth/wx")
async def auth_wx(payload: Dict[str, Any]):
    code = str(payload.get("code") or "").strip()
    if not code:
        raise HTTPException(status_code=400, detail="missing code")
    openid = await wx_code_to_openid(code)
    token = new_session(openid)
    rows = db_all(
        """
        SELECT s.site_id, s.name, s.pubkey, s.fingerprint, s.created_at, s.last_seen,
               d.device_id, d.pubkey AS device_pubkey, m.role
        FROM devices d
        JOIN sites s ON s.site_id = d.site_id
        JOIN memberships m ON m.openid = d.openid AND m.site_id = d.site_id
        WHERE d.openid = ? AND d.revoked = 0
        ORDER BY d.created_at ASC
        """,
        (openid,),
    )
    sites = [
        {
            "site_id": r["site_id"],
            "name": r["name"],
            "pubkey": r["pubkey"],
            "fingerprint": r["fingerprint"],
            "device_id": r["device_id"],
            "device_pubkey": r["device_pubkey"],
            "role": r["role"],
            "online": r["site_id"] in sites_ws,
        }
        for r in rows
    ]
    return {"success": True, "data": {"token": token, "sites": sites}}


@app.get("/api/relay/sites")
async def list_sites(authorization: Optional[str] = Header(None)):
    openid = get_openid(authorization)
    rows = db_all(
        """
        SELECT s.site_id, s.name, s.pubkey, s.fingerprint, d.device_id, d.pubkey AS device_pubkey, m.role
        FROM devices d
        JOIN sites s ON s.site_id = d.site_id
        JOIN memberships m ON m.openid = d.openid AND m.site_id = d.site_id
        WHERE d.openid = ? AND d.revoked = 0
        ORDER BY d.created_at ASC
        """,
        (openid,),
    )
    sites = [
        {
            "site_id": r["site_id"],
            "name": r["name"],
            "pubkey": r["pubkey"],
            "fingerprint": r["fingerprint"],
            "device_id": r["device_id"],
            "device_pubkey": r["device_pubkey"],
            "role": r["role"],
            "online": r["site_id"] in sites_ws,
        }
        for r in rows
    ]
    return {"success": True, "data": {"sites": sites}}


@app.get("/api/relay/wx/config")
async def wx_config(
    x_site_id: Optional[str] = Header(None),
    x_site_secret: Optional[str] = Header(None),
):
    """插件查询 Gateway 的微信推送配置是否就绪（不返回任何密钥）。"""
    auth_site(x_site_id, x_site_secret)
    return {
        "success": True,
        "data": {
            "ready": bool(WX_APPID and WX_SECRET and WX_TEMPLATE_ID),
            "state": WX_STATE if WX_STATE in ("developer", "trial", "formal") else "trial",
        },
    }


@app.post("/api/relay/wx/bind")
async def wx_bind(
    payload: Dict[str, Any],
    x_site_id: Optional[str] = Header(None),
    x_site_secret: Optional[str] = Header(None),
):
    """插件代用户用 wx.login code 换 openid；AppID/AppSecret 不离开 Gateway。"""
    auth_site(x_site_id, x_site_secret)
    code = str(payload.get("code") or "").strip()
    if not code:
        raise HTTPException(status_code=400, detail="missing code")
    openid = await wx_code_to_openid(code)
    return {"success": True, "data": {"openid": openid}}


@app.post("/api/relay/wx/subscribe/send")
async def wx_subscribe_send(
    payload: Dict[str, Any],
    x_site_id: Optional[str] = Header(None),
    x_site_secret: Optional[str] = Header(None),
):
    """插件请求发送微信订阅消息；模板 ID、跳转版本、access_token 都由 Gateway 管理。"""
    auth_site(x_site_id, x_site_secret)
    if not (WX_APPID and WX_SECRET and WX_TEMPLATE_ID):
        raise HTTPException(status_code=503, detail="wechat subscribe not configured")
    openid = str(payload.get("openid") or "").strip()
    data = payload.get("data")
    if not openid or not isinstance(data, dict):
        raise HTTPException(status_code=400, detail="missing openid or data")
    if len(json.dumps(data, ensure_ascii=False)) > 4096:
        raise HTTPException(status_code=413, detail="subscribe data too large")
    state = WX_STATE if WX_STATE in ("developer", "trial", "formal") else "trial"
    body = {
        "touser": openid,
        "template_id": WX_TEMPLATE_ID,
        "page": "pages/chat/chat",
        "miniprogram_state": state,
        "lang": "zh_CN",
        "data": data,
    }
    last = {"errcode": -1, "errmsg": ""}
    for attempt in range(2):
        token = await wx_access_token(force=attempt == 1)
        try:
            async with httpx.AsyncClient(timeout=10, trust_env=False) as client:
                resp = await client.post(
                    "https://api.weixin.qq.com/cgi-bin/message/subscribe/send",
                    params={"access_token": token},
                    json=body,
                )
            result = resp.json()
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(status_code=502, detail=f"wechat api error: {exc}")
        code = int(result.get("errcode") or 0)
        last = {"errcode": code, "errmsg": str(result.get("errmsg") or "")}
        if code in (40001, 42001) and attempt == 0:
            continue
        return {"success": True, "data": last}
    return {"success": True, "data": last}


@app.post("/api/relay/site/unbind")
async def site_unbind(payload: Dict[str, Any], authorization: Optional[str] = Header(None)):
    """小程序解绑当前微信号下的某个 NAS：撤销网关绑定并通知 Connector 移除设备公钥。"""
    openid = get_openid(authorization)
    site_id = str(payload.get("site_id") or "").strip()
    if not site_id:
        raise HTTPException(status_code=400, detail="missing site_id")
    with _lock:
        db = _db()
        rows = db.execute(
            "SELECT device_id FROM devices WHERE openid=? AND site_id=? AND revoked=0",
            (openid, site_id),
        ).fetchall()
        device_ids = [r["device_id"] for r in rows]
        db.execute("DELETE FROM devices WHERE openid=? AND site_id=?", (openid, site_id))
        db.execute("DELETE FROM memberships WHERE openid=? AND site_id=?", (openid, site_id))
    if site_id in sites_ws:
        for device_id in device_ids:
            try:
                await ws_send(site_id, {"type": "unpair_device", "device_id": device_id})
            except Exception:  # noqa: BLE001
                pass
    return {
        "success": True,
        "data": {"site_id": site_id, "removed_devices": len(device_ids)},
    }


@app.post("/api/relay/site/pair/create")
async def site_pair_create(
    x_site_id: Optional[str] = Header(None),
    x_site_secret: Optional[str] = Header(None),
):
    """Called by the NAS plugin backend (site credentials) to mint one pairing token + QR."""
    if not x_site_id or not x_site_secret:
        raise HTTPException(status_code=401, detail="missing site credentials")
    row = db_row("SELECT * FROM sites WHERE site_id=?", (x_site_id,))
    if not row or row["secret_hash"] != sha256_hex(x_site_secret):
        raise HTTPException(status_code=401, detail="invalid site credentials")
    if x_site_id not in sites_ws:
        raise HTTPException(status_code=503, detail="connector offline")
    token = secrets.token_urlsafe(16)
    # 每次绑定二维码都附带一个新的随机安全码（不随站点固定），
    # 用于扫码后与插件页面对照，防止别人伪造二维码把你绑到他的站点。
    # 安全码由 token 的 SHA-256 前 8 位十六进制生成（4-4 分组），
    # 插件和网关用同一个 token 可各自算出相同的安全码；token 一次性、120 秒过期。
    confirm_code = confirm_code_of(token, x_site_id)
    now = time.time()
    db_run(
        "INSERT INTO pair_tokens(token_hash, site_id, expires_at, used, created_at) VALUES(?,?,?,0,?)",
        (sha256_hex(token), x_site_id, now + PAIR_TTL, now),
    )
    payload = json.dumps({"v": 1, "u": PUBLIC_BASE_URL, "s": x_site_id, "t": token}, separators=(",", ":"))
    return {
        "success": True,
        "data": {
            "token": token,
            "expires_in": PAIR_TTL,
            "fingerprint": row["fingerprint"],
            "confirm_code": confirm_code,
            "site_id": x_site_id,
            "site_name": row["name"],
            "qr_payload": payload,
            "qr_data_uri": make_qr_data_uri(payload),
        },
    }


@app.post("/api/relay/pair/info")
async def pair_info(payload: Dict[str, Any], authorization: Optional[str] = Header(None)):
    get_openid(authorization)
    token = str(payload.get("token") or "").strip()
    if not token:
        raise HTTPException(status_code=400, detail="missing token")
    pt = db_row("SELECT * FROM pair_tokens WHERE token_hash=?", (sha256_hex(token),))
    now = time.time()
    if not pt or pt["used"] or pt["expires_at"] < now:
        raise HTTPException(status_code=410, detail="pair token expired or used")
    site = db_row("SELECT * FROM sites WHERE site_id=?", (pt["site_id"],))
    if not site:
        raise HTTPException(status_code=404, detail="site not found")
    return {
        "success": True,
        "data": {
            "site_id": site["site_id"],
            "name": site["name"],
            "pubkey": site["pubkey"],
            "fingerprint": site["fingerprint"],
            "confirm_code": confirm_code_of(token, site["site_id"]),
            "expires_in": int(max(0, pt["expires_at"] - now)),
            "online": site["site_id"] in sites_ws,
        },
    }


async def ws_send(site_id: str, message: Dict[str, Any]) -> None:
    ws = sites_ws.get(site_id)
    if ws is None:
        raise HTTPException(status_code=503, detail="connector offline")
    lock = sites_ws_lock.setdefault(site_id, asyncio.Lock())
    async with lock:
        await ws.send_text(json.dumps(message, separators=(",", ":")))


@app.post("/api/relay/pair/complete")
async def pair_complete(payload: Dict[str, Any], authorization: Optional[str] = Header(None)):
    openid = get_openid(authorization)
    token = str(payload.get("token") or "").strip()
    device_id = str(payload.get("device_id") or "").strip()
    device_pubkey = str(payload.get("device_pubkey") or "").strip()
    if not token or not device_id or not device_pubkey:
        raise HTTPException(status_code=400, detail="missing fields")
    if not (8 <= len(device_id) <= 64) or not all(c.isalnum() or c in "-_" for c in device_id):
        raise HTTPException(status_code=400, detail="invalid device_id")
    try:
        raw_pub = base64.b64decode(device_pubkey)
    except Exception:
        raise HTTPException(status_code=400, detail="invalid device_pubkey")
    if len(raw_pub) != 32:
        raise HTTPException(status_code=400, detail="invalid device_pubkey size")
    now = time.time()
    with _lock:
        db = _db()
        pt = db.execute("SELECT * FROM pair_tokens WHERE token_hash=?", (sha256_hex(token),)).fetchone()
        if not pt or pt["used"] or pt["expires_at"] < now:
            raise HTTPException(status_code=410, detail="pair token expired or used")
        site_id = pt["site_id"]
        if site_id not in sites_ws:
            raise HTTPException(status_code=503, detail="connector offline")
        existing = db.execute("SELECT * FROM devices WHERE device_id=?", (device_id,)).fetchone()
        if existing and (existing["openid"] != openid or existing["site_id"] != site_id):
            raise HTTPException(status_code=409, detail="device_id already bound")
    # Ask connector to install device public key (requires connector online)
    pair_id = secrets.token_hex(12)
    fut: asyncio.Future = asyncio.get_event_loop().create_future()
    pending_pair[pair_id] = fut
    try:
        await ws_send(site_id, {"type": "pair_device", "req_id": pair_id, "device_id": device_id, "pubkey": device_pubkey})
        ack = await asyncio.wait_for(fut, timeout=10.0)
    except asyncio.TimeoutError:
        raise HTTPException(status_code=504, detail="connector pair timeout")
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=502, detail="connector error")
    finally:
        pending_pair.pop(pair_id, None)
    if not ack.get("ok"):
        raise HTTPException(status_code=502, detail="connector rejected pairing")
    with _lock:
        db = _db()
        row = db.execute("SELECT * FROM memberships WHERE openid=? AND site_id=?", (openid, site_id)).fetchone()
        any_member = db.execute("SELECT 1 FROM memberships WHERE site_id=? LIMIT 1", (site_id,)).fetchone()
        if not row:
            db.execute(
                "INSERT INTO memberships(openid, site_id, role, created_at) VALUES(?,?,?,?)",
                (openid, site_id, "owner" if not any_member else "member", now),
            )
        if existing:
            db.execute("UPDATE devices SET pubkey=?, revoked=0 WHERE device_id=?", (device_pubkey, device_id))
        else:
            db.execute(
                "INSERT INTO devices(device_id, site_id, openid, pubkey, created_at, revoked) VALUES(?,?,?,?,?,0)",
                (device_id, site_id, openid, device_pubkey, now),
            )
        db.execute("UPDATE pair_tokens SET used=1 WHERE token_hash=?", (sha256_hex(token),))
    site = db_row("SELECT * FROM sites WHERE site_id=?", (site_id,))
    return {
        "success": True,
        "data": {
            "site_id": site_id,
            "name": site["name"],
            "pubkey": site["pubkey"],
            "fingerprint": site["fingerprint"],
            "device_id": device_id,
        },
    }


def check_device(openid: str, site_id: str, device_id: str) -> None:
    member = db_row("SELECT 1 FROM memberships WHERE openid=? AND site_id=?", (openid, site_id))
    if not member:
        raise HTTPException(status_code=403, detail="not allowed")
    dev = db_row(
        "SELECT 1 FROM devices WHERE device_id=? AND site_id=? AND openid=? AND revoked=0",
        (device_id, site_id, openid),
    )
    if not dev:
        raise HTTPException(status_code=403, detail="device not allowed")


@app.post("/api/relay/rpc/{site_id}")
async def relay_rpc(site_id: str, request: Request, authorization: Optional[str] = Header(None)):
    openid = get_openid(authorization)
    try:
        body = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="invalid json")
    device_id = str(body.get("device_id") or "")
    box = str(body.get("box") or "")
    is_stream = bool(body.get("stream"))
    if not device_id or not box:
        raise HTTPException(status_code=400, detail="missing device_id or box")
    if len(box) > 4 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="payload too large")
    check_device(openid, site_id, device_id)
    if site_id not in sites_ws:
        raise HTTPException(status_code=503, detail="connector offline")

    rid = secrets.token_hex(12)
    if not is_stream:
        fut: asyncio.Future = asyncio.get_event_loop().create_future()
        pending_req[rid] = fut
        try:
            await ws_send(site_id, {"type": "http_req", "rid": rid, "device_id": device_id, "box": box})
            reply = await asyncio.wait_for(fut, timeout=REQ_TIMEOUT)
        except asyncio.TimeoutError:
            raise HTTPException(status_code=504, detail="relay timeout")
        finally:
            pending_req.pop(rid, None)
        if "error" in reply:
            raise HTTPException(status_code=502, detail=str(reply.get("error")))
        return {"success": True, "data": {"box": reply["box"]}}

    queue: asyncio.Queue = asyncio.Queue()
    stream_queues[rid] = queue
    try:
        await ws_send(site_id, {"type": "http_req", "rid": rid, "device_id": device_id, "box": box})
    except HTTPException:
        stream_queues.pop(rid, None)
        raise

    async def gen():
        try:
            while True:
                item = await queue.get()
                if item is None:
                    break
                if item.get("type") == "res_start":
                    yield json.dumps({"box": item["box"]}, separators=(",", ":")) + "\n"
                elif item.get("type") == "res_chunk":
                    yield json.dumps({"box": item["box"]}, separators=(",", ":")) + "\n"
                elif item.get("type") == "res_end":
                    break
                elif item.get("type") == "res_error":
                    yield json.dumps({"error": item.get("message") or "connector error"}) + "\n"
                    break
        finally:
            stream_queues.pop(rid, None)
            try:
                await ws_send(site_id, {"type": "http_cancel", "rid": rid})
            except Exception:
                pass

    return StreamingResponse(gen(), media_type="application/x-ndjson")


@app.websocket("/api/relay/connector/ws")
async def connector_ws(ws: WebSocket):
    await ws.accept()
    site_id = ""
    try:
        raw = await asyncio.wait_for(ws.receive_text(), timeout=10)
        hello = json.loads(raw)
        if hello.get("type") != "hello":
            await ws.close(code=4001)
            return
        site_id = str(hello.get("site_id") or "").strip()
        secret = str(hello.get("secret") or "").strip()
        name = str(hello.get("name") or "").strip()[:64]
        pubkey = str(hello.get("pubkey") or "").strip()
        if not site_id or not secret or len(site_id) > 64 or not pubkey:
            await ws.close(code=4002)
            return
        try:
            if len(base64.b64decode(pubkey)) != 32:
                await ws.close(code=4002)
                return
        except Exception:
            await ws.close(code=4002)
            return
        fp = fingerprint_of(pubkey)
        existing = db_row("SELECT * FROM sites WHERE site_id=?", (site_id,))
        if existing:
            if existing["secret_hash"] != sha256_hex(secret):
                await ws.close(code=4003)
                return
            db_run(
                "UPDATE sites SET name=?, pubkey=?, fingerprint=?, last_seen=? WHERE site_id=?",
                (name or existing["name"], pubkey, fp, time.time(), site_id),
            )
        else:
            db_run(
                "INSERT INTO sites(site_id, name, secret_hash, pubkey, fingerprint, created_at, last_seen) VALUES(?,?,?,?,?,?,?)",
                (site_id, name or site_id, sha256_hex(secret), pubkey, fp, time.time(), time.time()),
            )
        sites_ws[site_id] = ws
        sites_ws_lock.setdefault(site_id, asyncio.Lock())
        await ws.send_text(json.dumps({"type": "hello_ok", "site_id": site_id, "fingerprint": fp}))
        while True:
            text = await ws.receive_text()
            msg = json.loads(text)
            mtype = msg.get("type")
            rid = msg.get("rid") or msg.get("req_id")
            if mtype == "http_res":
                fut = pending_req.get(rid)
                if fut and not fut.done():
                    fut.set_result(msg)
            elif mtype == "res_error":
                fut = pending_req.get(rid)
                if fut and not fut.done():
                    fut.set_result({"error": msg.get("message") or "connector error"})
                q = stream_queues.get(rid)
                if q is not None:
                    await q.put(msg)
            elif mtype in ("res_start", "res_chunk", "res_end"):
                q = stream_queues.get(rid)
                if q is not None:
                    await q.put(msg)
            elif mtype == "pair_ack":
                fut = pending_pair.get(rid)
                if fut and not fut.done():
                    fut.set_result(msg)
            elif mtype == "ping":
                await ws.send_text(json.dumps({"type": "pong"}))
    except WebSocketDisconnect:
        pass
    except Exception:
        pass
    finally:
        if site_id and sites_ws.get(site_id) is ws:
            sites_ws.pop(site_id, None)
            # fail pending requests for this site? no site mapping kept; let timeouts handle
            try:
                db_run("UPDATE sites SET last_seen=? WHERE site_id=?", (time.time(), site_id))
            except Exception:
                pass


@app.exception_handler(HTTPException)
async def http_exc_handler(request: Request, exc: HTTPException):
    return JSONResponse(status_code=exc.status_code, content={"success": False, "detail": exc.detail})
