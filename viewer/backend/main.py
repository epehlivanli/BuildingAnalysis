"""Local read-only API, FastAPI when installed, standard-library fallback otherwise."""
import json
import mimetypes
import tempfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from .data_access import ROOT, clean, dispatch

FRONTEND=ROOT/"viewer/frontend"

def response(path,query):
    try:
        return 200,clean(dispatch(path,{k:v[0] for k,v in parse_qs(query).items()}))
    except (KeyError,FileNotFoundError) as exc:return 404,{"error":str(exc)}
    except (ValueError,TypeError,OverflowError) as exc:return 400,{"error":str(exc)}

def save_snapshot(mode,data):
    component=mode.startswith('components-')
    if component:
        from .science import building_name
        building_name(mode.removeprefix('components-'))
    elif mode not in ('regional','structural','thermal'):raise ValueError('Unknown snapshot mode')
    if not 8<=len(data)<=10_000_000 or not data.startswith(b'\x89PNG\r\n\x1a\n'):raise ValueError('Only a bounded PNG capture is accepted')
    target=(ROOT/'figures'/'viewer'/'components'/(mode.removeprefix('components-')+'.png')).resolve() if component else (ROOT/'figures'/'viewer'/(mode+'.png')).resolve()
    if not target.is_relative_to(ROOT.resolve()):raise ValueError('Snapshot path escapes project')
    target.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=target.parent,suffix='.png.tmp',delete=False) as handle:
        handle.write(data);temporary=Path(handle.name)
    temporary.replace(target)
    return {'path':str(target.relative_to(ROOT)),'kind':'Captured live SDK scene / Plotly composite; not certified geolocation'}


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        origin=self.headers.get('Origin');host=self.headers.get('Host','').split(':')[0]
        if host not in ('127.0.0.1','localhost') or origin not in (f'http://127.0.0.1:{self.server.server_port}',f'http://localhost:{self.server.server_port}'):
            self.send_error(403);return
        try:
            mode=urlparse(self.path).path.removeprefix('/api/snapshot/')
            size=int(self.headers.get('Content-Length','0'))
            if not self.path.startswith('/api/snapshot/') or self.headers.get('Content-Type')!='image/png' or not 8<=size<=10_000_000:raise ValueError('Unsupported capture request')
            value=save_snapshot(mode,self.rfile.read(size));status=200
        except (ValueError,TypeError,OSError,KeyError) as exc:value={'error':str(exc)};status=400
        data=json.dumps(value).encode();self.send_response(status);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)
    def do_GET(self):
        # Avoid cross-site requests using the loopback service as a data oracle.
        origin=self.headers.get("Origin")
        if origin and origin not in (f"http://127.0.0.1:{self.server.server_port}",f"http://localhost:{self.server.server_port}"):
            self.send_error(403);return
        host=self.headers.get("Host","").split(":")[0]
        if host not in ("127.0.0.1","localhost"):
            self.send_error(403);return
        parsed=urlparse(self.path)
        path=unquote(parsed.path)
        if path.startswith("/api/"):
            status,value=response(path[5:],parsed.query)
            data=json.dumps(value,allow_nan=False).encode();kind="application/json"
        else:
            candidate=(FRONTEND/("index.html" if path=="/" else path.lstrip("/"))).resolve()
            if not candidate.is_relative_to(FRONTEND.resolve()) or not candidate.is_file():
                self.send_error(404);return
            data=candidate.read_bytes();status=200;kind=mimetypes.guess_type(candidate)[0] or "application/octet-stream"
        self.send_response(status)
        self.send_header("Content-Type",kind)
        self.send_header("Content-Length",str(len(data)))
        self.send_header("Cache-Control","no-store")
        self.send_header("X-Content-Type-Options","nosniff")
        self.end_headers();self.wfile.write(data)

    def log_message(self,*args):
        pass

try:
    from fastapi import FastAPI, Request
    from fastapi.responses import JSONResponse
    from fastapi.staticfiles import StaticFiles
    from starlette.middleware.trustedhost import TrustedHostMiddleware
    app=FastAPI(title="3D InSAR Explorer",docs_url="/docs")
    app.add_middleware(TrustedHostMiddleware,allowed_hosts=["127.0.0.1","localhost"])
    @app.get("/api/{path:path}")
    def api(path:str,request:Request):
        status,value=response(path,request.url.query)
        return JSONResponse(value,status_code=status)
    @app.post("/api/snapshot/{mode}")
    async def snapshot(mode:str,request:Request):
        if request.headers.get('origin')!=str(request.base_url).rstrip('/') or request.headers.get('content-type')!='image/png':return JSONResponse({'error':'Same-origin PNG capture only'},status_code=403)
        try:
            if not 8<=int(request.headers.get('content-length','0'))<=10_000_000:return JSONResponse({'error':'Capture size limit'},status_code=400)
            return JSONResponse(save_snapshot(mode,await request.body()))
        except (ValueError,TypeError,OSError,KeyError) as exc:return JSONResponse({'error':str(exc)},status_code=400)
    app.mount("/",StaticFiles(directory=FRONTEND,html=True),name="frontend")
except ImportError:
    app=None

def serve(host="127.0.0.1",port=8765):
    if app is not None:
        import uvicorn
        uvicorn.run(app,host=host,port=port,access_log=False)
    else:
        ThreadingHTTPServer((host,port),Handler).serve_forever()
