"""Local, disposable FastAPI previews. No container network or host secrets."""
from __future__ import annotations
import base64
import json
import subprocess
import tempfile
import threading
import time
import uuid
import secrets
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit
from .. import repository
from ..config import settings
from ..security import normalise_path, ValidationError
from .compatibility import repair_pydantic

LOCK = threading.RLock()
RUNS = {}
LIMIT = 2 * 1024 * 1024
WRAPPER = '''import importlib, os
from pathlib import Path
from starlette.staticfiles import StaticFiles
from starlette.responses import FileResponse
backend = importlib.import_module(os.environ['PREVIEW_MODULE']).app
root = next((Path(p) for p in ('web','static','public','.') if Path(p,'index.html').is_file()), None)
static = StaticFiles(directory=str(root), html=True) if root else None
async def app(scope, receive, send):
    if scope['type'] == 'http' and static:
        path = scope['path']
        if path == '/':
            return await FileResponse(root/'index.html')(scope, receive, send)
        if not path.startswith('/api/') and path.endswith(('.js','.css','.png','.svg','.ico','.html','.json','.woff2')):
            relative = path.lstrip('/')
            if relative.split('/')[0] in ('web','static','public'):
                relative = relative.split('/',1)[1]
            candidate = (root / relative).resolve()
            if candidate.is_relative_to(root.resolve()) and candidate.is_file():
                return await FileResponse(candidate)(scope, receive, send)
    return await backend(scope, receive, send)
'''
RELAY = '''import sys,json,http.client,base64
r=json.load(sys.stdin)
c=http.client.HTTPConnection('127.0.0.1',8000,timeout=5)
c.request(r['method'],r['path'],base64.b64decode(r['body']),r['headers'])
a=c.getresponse(); b=a.read(2097153)
if len(b)>2097152: raise ValueError('Response too large')
print(json.dumps({'status':a.status,'type':a.getheader('Content-Type','application/octet-stream'),'body':base64.b64encode(b).decode()}))
'''

def docker(*args, timeout=15, input=None):
    return subprocess.run(['docker', *args], input=input, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=timeout)

class Server(ThreadingHTTPServer):
    daemon_threads = True
    def __init__(self, name):
        self.container = name
        self.slots = threading.BoundedSemaphore(4)
        super().__init__(('127.0.0.1', 0), Handler)

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args): pass
    def handle_request(self):
        host = f'127.0.0.1:{self.server.server_port}'
        origin = self.headers.get('Origin')
        if self.headers.get('Host') != host or (origin and origin != 'http://'+host):
            return self.send_error(403)
        # Embedded documents can report cross-site for their own assets.
        # Require an exact origin for writes; reject foreign-origin reads above.
        if self.headers.get('Sec-Fetch-Site') == 'cross-site' and self.command in ('GET','HEAD'):
            if self.headers.get('Sec-Fetch-Dest') not in ('document','iframe','script','style','image','font') and origin != 'http://'+host:
                return self.send_error(403)
        if self.command not in ('GET','HEAD') and origin != 'http://'+host:
            return self.send_error(403)
        if not self.path.startswith('/') or self.path.startswith('//') or urlsplit(self.path).netloc:
            return self.send_error(400)
        if self.headers.get('Transfer-Encoding'):
            return self.send_error(400)
        try: size = int(self.headers.get('Content-Length','0'))
        except ValueError: return self.send_error(400)
        if not 0 <= size <= LIMIT: return self.send_error(413)
        if not self.server.slots.acquire(blocking=False): return self.send_error(503)
        try:
            self.connection.settimeout(5)
            body = self.rfile.read(size)
            headers = {k:self.headers[k] for k in ('Content-Type','Accept') if k in self.headers}
            r = docker('exec','-i',self.server.container,'python','-I','-c',RELAY, input=json.dumps(dict(method=self.command,path=self.path,body=base64.b64encode(body).decode(),headers=headers)), timeout=10)
            if r.returncode: return self.send_error(502,'Preview backend unavailable')
            data=json.loads(r.stdout); payload=base64.b64decode(data['body'])
            content_type=data['type']
            if '\r' in content_type or '\n' in content_type: content_type='application/octet-stream'
            self.send_response(int(data['status']))
            self.send_header('Content-Type',content_type)
            self.send_header('Content-Length',str(len(payload)))
            self.send_header('Cache-Control','no-store')
            self.send_header('X-Content-Type-Options','nosniff')
            self.send_header('Referrer-Policy','no-referrer')
            self.send_header('Content-Security-Policy',"default-src 'none'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self'; connect-src 'self'; form-action 'self'; base-uri 'none'; object-src 'none'; frame-src 'none'; sandbox allow-scripts allow-forms allow-same-origin")
            self.end_headers()
            if self.command != 'HEAD': self.wfile.write(payload)
        except (OSError,ValueError,KeyError,subprocess.SubprocessError):
            try: self.send_error(502,'Preview request failed')
            except OSError: pass
        finally: self.server.slots.release()
    do_GET=do_HEAD=do_POST=do_PUT=do_PATCH=do_DELETE=handle_request

def stop(project_id):
    with LOCK:
        run=RUNS.pop(project_id,None)
        if run:
            run['server'].shutdown(); run['server'].server_close()
            try: docker('rm','-f',run['name'])
            finally: run['temp'].cleanup()
        return {'running':False,'url':None,'logs':''}

def status(project_id):
    with LOCK:
        run=RUNS.get(project_id)
        if not run: return {'running':False,'url':None,'logs':''}
        result=docker('inspect','-f','{{.State.Running}}',run['name'])
        logs=docker('logs','--tail','40',run['name'])
        return {'running':result.stdout.strip()=='true','url':run['url'] if result.stdout.strip()=='true' else None,'logs':(logs.stdout+logs.stderr)[-8000:]}

def start(project_id):
    with LOCK:
        stop(project_id)
        if len(RUNS)>=3: raise ValidationError('Stop another preview first (maximum three).')
        files=repository.files_map(project_id)
        module=next((p[:-3].replace('/','.') for p in ('api/main.py','main.py','app/main.py') if p in files),None)
        if not module: raise ValidationError('Preview requires a FastAPI app in api/main.py, main.py or app/main.py.')
        if len(files)>400 or sum(len(v.encode()) for v in files.values())>4_000_000: raise ValidationError('Preview snapshot exceeds limits.')
        temp=tempfile.TemporaryDirectory(prefix='nexus-preview-'); root=Path(temp.name)
        name='nexus-preview-'+uuid.uuid4().hex
        server=None
        try:
            for path,content in files.items():
                path=normalise_path(path)
                if ':' in path or path=='_nexus_preview.py': raise ValidationError('Unsupported preview path.')
                target=root/path; target.parent.mkdir(parents=True,exist_ok=True); target.write_text(repair_pydantic(content) if path.endswith('.py') else content,encoding='utf-8')
            (root/'_nexus_preview.py').write_text(WRAPPER,encoding='utf-8')
            root.chmod(0o755)
            result=docker('run','-d','--name',name,'--network','none','--read-only','--cap-drop','ALL','--security-opt','no-new-privileges','--memory','256m','--cpus','1','--pids-limit','64','--user','65534:65534','--tmpfs','/work:rw,nosuid,nodev,size=64m,mode=1777','--tmpfs','/tmp:rw,nosuid,nodev,size=32m,mode=1777','--mount',f'type=bind,source={root},target=/src,readonly','-e',f'PREVIEW_MODULE={module}','-e','PYTHONDONTWRITEBYTECODE=1','-w','/work',settings.python_image,'sh','-c','cp -R /src/. /work/ && exec timeout 900 python -m uvicorn _nexus_preview:app --host 127.0.0.1 --port 8000',timeout=30)
            if result.returncode: raise ValidationError('Docker preview failed: '+result.stderr[-1000:])
            for _ in range(15):
                check=docker('exec',name,'python','-I','-c','import socket; s=socket.create_connection(("127.0.0.1",8000),1); s.close()',timeout=5)
                if check.returncode==0: break
                time.sleep(.3)
            else:
                logs=docker('logs','--tail','30',name)
                raise ValidationError('App startup failed: '+(logs.stdout+logs.stderr)[-1800:])
            server=Server(name); threading.Thread(target=server.serve_forever,daemon=True).start()
            token=secrets.token_urlsafe(32)
            RUNS[project_id]=dict(name=name,temp=temp,server=server,token=token,url=f'/preview-session/{project_id}/{token}/')
            def expire():
                with LOCK:
                    if RUNS.get(project_id,{}).get('name')==name: stop(project_id)
            timer=threading.Timer(900,expire); timer.daemon=True; timer.start()
            return status(project_id)
        except Exception:
            if server: server.server_close()
            try: docker('rm','-f',name)
            finally: temp.cleanup()
            raise

def close_all():
    for project_id in list(RUNS):
        try: stop(project_id)
        except Exception: pass
