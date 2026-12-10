"""HTTP + WebSocket front end (stdlib ThreadingHTTPServer, bound to localhost)."""
import gzip
import json
import mimetypes
import os
import posixpath
import threading
import traceback

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs, unquote

from ..core import errors

from .websocket import WebSocket, accept_key, OP_TEXT, OP_BIN

MIME = {
    ".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".mjs": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8", ".json": "application/json; charset=utf-8", ".png": "image/png", ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg", ".gif": "image/gif", ".svg": "image/svg+xml", ".ico": "image/x-icon", ".txt": "text/plain; charset=utf-8",
    ".wasm": "application/wasm", ".woff2": "font/woff2", ".woff": "font/woff", ".ttf": "font/ttf", ".ogg": "audio/ogg",
    ".wav": "audio/wav", ".mp3": "audio/mpeg", ".map": "application/json",
}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "SentientWorld/1.0"

    def log_message(self, fmt, *args):  # keep the console quiet
        if getattr(self.server, "verbose", False):
            BaseHTTPRequestHandler.log_message(self, fmt, *args)

    # -- helpers -----------------------------------------------------------
    def _send(self, code, body, ctype="application/json; charset=utf-8", extra=None, gz=False):
        if isinstance(body, str):
            body = body.encode("utf-8")
        accept = self.headers.get("Accept-Encoding", "")
        if gz and "gzip" in accept and len(body) > 512:
            body = gzip.compress(body, 5)
            enc = "gzip"
        else:
            enc = None
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        if enc:
            self.send_header("Content-Encoding", enc)
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj, separators=(",", ":")), gz=True)

    def _body_json(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n <= 0:
            return {}
        raw = self.rfile.read(n)
        try:
            return json.loads(raw.decode("utf-8"))
        except ValueError:
            return {}

    # -- routing -----------------------------------------------------------
    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        url = urlparse(self.path)
        path = url.path
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        app = self.server.app
        try:
            if path == "/ws":
                return self._websocket()
            if path == "/chunk":
                return self._chunk(q)
            if path.startswith("/api/"):
                code, obj, ctype = app.http_get(path[5:], q)
                if ctype == "json":
                    return self._json(obj, code)
                return self._send(code, obj, ctype, gz=ctype.startswith("text") or ctype.startswith("application/json"))
            return self._static(path)
        except BrokenPipeError:
            pass
        except Exception as e:
            errors.report("serving " + self.path.split("?")[0])
            try:
                self._json({"error": str(e)}, 500)
            except Exception:
                pass

    def do_POST(self):
        url = urlparse(self.path)
        app = self.server.app
        try:
            if url.path.startswith("/api/"):
                body = self._body_json()
                code, obj, ctype = app.http_post(url.path[5:], body)
                if ctype == "json":
                    return self._json(obj, code)
                return self._send(code, obj, ctype)
            self._json({"error": "not found"}, 404)
        except BrokenPipeError:
            pass
        except Exception as e:
            errors.report("serving " + self.path.split("?")[0])
            try:
                self._json({"error": str(e)}, 500)
            except Exception:
                pass

    def _static(self, path):
        root = self.server.web_root
        if path in ("", "/"):
            path = "/index.html"
        path = posixpath.normpath(unquote(path)).lstrip("/")
        if path.startswith("..") or "/../" in path:
            return self._json({"error": "forbidden"}, 403)
        full = os.path.join(root, *path.split("/"))
        if not os.path.abspath(full).startswith(os.path.abspath(root)) or not os.path.isfile(full):
            return self._json({"error": "not found", "path": path}, 404)
        ext = os.path.splitext(full)[1].lower()
        ctype = MIME.get(ext) or mimetypes.guess_type(full)[0] or "application/octet-stream"
        with open(full, "rb") as f:
            data = f.read()
        self._send(200, data, ctype, gz=ext in (".js", ".css", ".html", ".json", ".svg", ".txt", ".mjs"))

    def _chunk(self, q):
        app = self.server.app
        sess = app.session
        if sess is None:
            return self._json({"error": "no world"}, 404)
        cx, cz = int(q.get("cx", 0)), int(q.get("cz", 0))
        payload = sess.world.client_payload(cx, cz, wait=float(q.get("wait", 2.0)))
        if payload is None:
            return self._send(202, b"pending", "text/plain")
        self._send(200, payload, "application/octet-stream", gz=True)

    def _websocket(self):
        key = self.headers.get("Sec-WebSocket-Key")
        if not key or "websocket" not in self.headers.get("Upgrade", "").lower():
            return self._json({"error": "upgrade required"}, 426)
        self.send_response(101, "Switching Protocols")
        self.send_header("Upgrade", "websocket")
        self.send_header("Connection", "Upgrade")
        self.send_header("Sec-WebSocket-Accept", accept_key(key))
        self.end_headers()
        self.wfile.flush()
        ws = WebSocket(self.connection, self.rfile)
        app = self.server.app
        conn = app.connect(ws)
        try:
            while not ws.closed:
                op, data = ws.recv()
                if op is None:
                    break
                if op == OP_TEXT:
                    try:
                        msg = json.loads(data.decode("utf-8"))
                    except ValueError:
                        continue
                    app.on_message(conn, msg)
        finally:
            app.disconnect(conn)
            ws.close()
            ws.flush(1.0)                     # let the close frame go out before the socket is closed
            self.close_connection = True


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, addr, app, web_root, verbose=False):
        super().__init__(addr, Handler)
        self.app = app
        self.web_root = web_root
        self.verbose = verbose


def serve(app, web_root, host="127.0.0.1", port=8765, verbose=False):
    """Bind to the first free port starting at `port`; returns (server, thread, actual_port)."""
    last = None
    for p in range(port, port + 40):
        try:
            srv = Server((host, p), app, web_root, verbose)
            th = threading.Thread(target=srv.serve_forever, name="http", daemon=True)
            th.start()
            return srv, th, p
        except OSError as e:
            last = e
    raise last
