import asyncio
import json
import os
import time
from typing import Optional

import httpx
from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse

UPSTREAM = os.environ.get('MP_UPSTREAM', 'http://127.0.0.1:3000')
PUBLIC_HOST = os.environ.get('MP_PUBLIC_HOST', 'mp.example.com')
GATEWAY_ID = os.environ.get('MP_GATEWAY_ID', 'nas-ipv6')
HOP_BY_HOP = {
    'connection', 'keep-alive', 'proxy-authenticate', 'proxy-authorization',
    'te', 'trailers', 'transfer-encoding', 'upgrade', 'content-length',
}

app = FastAPI(title='MP Gateway', docs_url=None, redoc_url=None, openapi_url=None)
_client: Optional[httpx.AsyncClient] = None


@app.on_event('startup')
async def startup():
    global _client
    _client = httpx.AsyncClient(
        base_url=UPSTREAM,
        timeout=httpx.Timeout(connect=10.0, read=3600.0, write=3600.0, pool=10.0),
        limits=httpx.Limits(max_connections=2000, max_keepalive_connections=500, keepalive_expiry=30.0),
        follow_redirects=False,
        trust_env=False,
    )


@app.on_event('shutdown')
async def shutdown():
    if _client is not None:
        await _client.aclose()


@app.get('/healthz')
async def healthz():
    return JSONResponse({'ok': True, 'gateway': 'mp-gateway', 'via': GATEWAY_ID, 'upstream': 'moviepilot', 't': time.time()})


@app.api_route('/api/v1/{path:path}', methods=['GET', 'POST', 'PUT', 'PATCH', 'DELETE', 'OPTIONS', 'HEAD'])
async def proxy_api(path: str, request: Request):
    target = '/api/v1/' + path
    if request.url.query:
        target += '?' + request.url.query

    fwd_headers = {}
    for k, v in request.headers.items():
        lk = k.lower()
        if lk in HOP_BY_HOP or lk == 'host':
            continue
        fwd_headers[k] = v
    fwd_headers['Host'] = PUBLIC_HOST
    fwd_headers['X-Forwarded-Host'] = PUBLIC_HOST
    fwd_headers['X-Forwarded-Proto'] = request.headers.get('x-forwarded-proto', 'https')
    xff = request.headers.get('x-forwarded-for')
    client_ip = request.client.host if request.client else ''
    fwd_headers['X-Forwarded-For'] = (xff + ', ' + client_ip) if xff else client_ip
    fwd_headers['X-Real-IP'] = client_ip

    body = await request.body()
    req = _client.build_request(request.method, target, headers=fwd_headers, content=body)

    try:
        upstream = await _client.send(req, stream=True)
    except httpx.RequestError as e:
        return JSONResponse({'success': False, 'message': 'gateway upstream error', 'detail': str(e)}, status_code=502)

    resp_headers = {}
    for k, v in upstream.headers.items():
        if k.lower() in HOP_BY_HOP:
            continue
        resp_headers[k] = v
    resp_headers['X-MP-Gateway'] = GATEWAY_ID

    async def body_iter():
        try:
            async for chunk in upstream.aiter_raw():
                if chunk:
                    yield chunk
        finally:
            await upstream.aclose()

    return StreamingResponse(body_iter(), status_code=upstream.status_code, headers=resp_headers)


@app.api_route('/{path:path}', methods=['GET', 'POST', 'PUT', 'PATCH', 'DELETE', 'OPTIONS', 'HEAD'])
async def fallback(path: str, request: Request):
    return JSONResponse({'success': False, 'message': 'not found'}, status_code=404)
