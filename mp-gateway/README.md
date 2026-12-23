# MP Gateway (Edge HTTP reverse proxy)

A small FastAPI/uvicorn reverse proxy that exposes MoviePilot's `/api/v1/*` API on a public HTTPS domain through an edge CDN (e.g. Aliyun ESA → IPv6 origin). It forwards streaming responses (SSE) without buffering, sets forwarding headers, and returns `X-MP-Gateway` on responses.

## Endpoints

- `GET /healthz` — gateway health marker
- `/api/v1/*` — proxied to `MP_UPSTREAM` (default `http://127.0.0.1:3000`)
- everything else — 404 JSON

## Environment

- `MP_UPSTREAM` — MoviePilot API base URL (default `http://127.0.0.1:3000`)
- `MP_PUBLIC_HOST` — public domain forwarded as Host/X-Forwarded-Host (default `mp.example.com`)
- `MP_GATEWAY_ID` — value of the `X-MP-Gateway` response header (default `origin`)

## Run

```bash
python3 -m venv /opt/mp-gateway/venv
/opt/mp-gateway/venv/bin/pip install fastapi uvicorn httpx
MP_PUBLIC_HOST=mp.example.com /opt/mp-gateway/venv/bin/uvicorn mp_gateway:app --host :: --port 8443 --workers 2 --timeout-keep-alive 65 --no-access-log
```

Or use `mp-gateway.service.example` as a systemd unit. Configure the edge CDN origin to `http://<origin-ipv6>:8443` (HTTP origin, HTTPS terminated at the edge) and issue a certificate for the public hostname. Keep the origin host port open only to the edge's back-to-origin ranges if possible.

## Notes

- `trust_env=False` is intentional: the host may export HTTP(S)/ALL_PROXY for a local Clash proxy, and an `ALL_PROXY=socks5://...` without `socksio` makes httpx fail at startup.
- SSE works because the response is streamed with `StreamingResponse` and upstream `aiter_raw()`. Verify an actual `/api/v1/message/agent/stream` request after deployment.
- This gateway does not add authentication; MoviePilot's own JWT/API permissions remain the security boundary. Exposing `/api/v1/*` publicly means login and API endpoints are reachable, so use strong MP passwords and monitor access logs.
