from types import SimpleNamespace
from unittest.mock import patch
from fastapi import FastAPI
from fastapi.testclient import TestClient
from app.routers.preview_gateway import router
from app.services import preview

app = FastAPI()
app.include_router(router)

def test_invalid_token_and_expired_session():
    with TestClient(app) as client:
        assert client.get('/preview-session/missing/token/').status_code == 404

def test_gateway_scope_and_preflight():
    run = {'token':'secret', 'server':SimpleNamespace(server_port=12345)}
    with patch.dict(preview.RUNS, {'test':run}), TestClient(app) as client:
        url = '/preview-session/test/secret/'
        assert client.get('/preview-session/test/wrong/').status_code == 404
        assert client.options(url, headers={'Origin':'https://evil.example'}).status_code == 403
        response = client.options(url, headers={'Origin':'null'})
        assert response.status_code == 204
        assert response.headers['access-control-allow-origin'] == 'null'
        assert 'allow-same-origin' not in response.headers['content-security-policy']
        assert 'http://testserver/preview-session/test/secret/' in response.headers['content-security-policy']

def test_html_rewriting_and_no_credentials_forwarded():
    import httpx
    from unittest.mock import AsyncMock
    run = {'token':'secret', 'server':SimpleNamespace(server_port=12345)}
    response = httpx.Response(200, headers={'content-type':'text/html'}, content=b'<html><head></head><script src="/app.js"></script></html>')
    with patch.dict(preview.RUNS, {'test':run}), patch('httpx.AsyncClient.request', new_callable=AsyncMock, return_value=response) as call, TestClient(app) as client:
        result = client.get('/preview-session/test/secret/', headers={'Cookie':'private','Authorization':'Basic private'})
        assert result.status_code == 200
        assert 'src="/preview-session/test/secret/app.js"' in result.text
        assert 'credentials:"omit"' in result.text
        assert 'Cookie' not in call.call_args.kwargs['headers']
        assert 'Authorization' not in call.call_args.kwargs['headers']
