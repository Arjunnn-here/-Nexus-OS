"""Capability-scoped HTTP gateway for disposable, opaque-origin previews."""
import hmac
import re
from urllib.parse import quote
import httpx
from fastapi import APIRouter, Request, HTTPException
from fastapi.responses import Response
from ..services import preview

router = APIRouter()
METHODS = ['GET','HEAD','POST','PUT','PATCH','DELETE','OPTIONS']

@router.api_route('/preview-session/{project_id}/{token}/{path:path}', methods=METHODS, include_in_schema=False)
async def gateway(project_id: str, token: str, path: str, request: Request):
    with preview.LOCK:
        run = preview.RUNS.get(project_id)
        if not run or not hmac.compare_digest(run['token'], token):
            raise HTTPException(404, 'Preview expired or unavailable')
        port = run['server'].server_port
    if request.headers.get('origin') not in (None, 'null'):
        raise HTTPException(403, 'Foreign preview origin')
    prefix = f'/preview-session/{project_id}/{token}/'
    headers = {'Cache-Control':'no-store', 'Referrer-Policy':'no-referrer', 'X-Content-Type-Options':'nosniff',
               'Access-Control-Allow-Origin':'null', 'Access-Control-Allow-Methods':', '.join(METHODS),
               'Access-Control-Allow-Headers':'Content-Type, Accept', 'Vary':'Origin'}
    # Never grant same-origin access to generated scripts on the workspace host.
    origin = str(request.base_url).rstrip('/')
    scope = origin + prefix
    headers['Content-Security-Policy'] = f"default-src 'none'; script-src {scope} 'unsafe-inline'; style-src {scope} 'unsafe-inline'; img-src {scope} data:; font-src {scope}; connect-src {scope}; form-action {scope}; base-uri {scope}; object-src 'none'; frame-src 'none'; sandbox allow-scripts allow-forms"
    if request.method == 'OPTIONS':
        return Response(status_code=204, headers=headers)
    if path.startswith('/') or '\\' in path or any(p in ('.','..') for p in path.split('/')):
        raise HTTPException(400, 'Invalid preview path')
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > preview.LIMIT:
            raise HTTPException(413, 'Preview request too large')
    target = f'http://127.0.0.1:{port}/' + quote(path, safe='/')
    if request.url.query: target += '?' + request.url.query
    forwarded = {k:request.headers[k] for k in ('content-type','accept') if k in request.headers}
    forwarded['Origin'] = f'http://127.0.0.1:{port}'
    try:
        async with httpx.AsyncClient(timeout=12, trust_env=False, follow_redirects=False) as client:
            result = await client.request(request.method, target, content=bytes(body), headers=forwarded)
    except httpx.HTTPError:
        raise HTTPException(502, 'Preview runtime unavailable')
    content = result.content
    media = result.headers.get('content-type','application/octet-stream')
    if 'text/html' in media and request.method != 'HEAD':
        html = content.decode('utf-8', errors='replace')
        # Common generated apps use root-relative fetch and asset URLs.
        html = re.sub(r'''(?i)(\b(?:src|href|action)\s*=\s*["'])/(?!/)''', lambda m:m[1]+prefix, html)
        bootstrap = '<base href="'+prefix+'"><script>(()=>{const p='+repr(prefix)+';const f=window.fetch.bind(window);window.fetch=(u,o)=>{if(typeof u==="string"&&u.startsWith("/")&&!u.startsWith("//")&&!u.startsWith(p))u=p+u.slice(1);return f(u,{...o,credentials:"omit"})};})();</script>'
        match = re.search(r'<head\b[^>]*>', html, re.I)
        html = html[:match.end()]+bootstrap+html[match.end():] if match else bootstrap+html
        content = html.encode()
    return Response(content, status_code=result.status_code, headers=headers, media_type=media)
