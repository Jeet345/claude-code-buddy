#!/usr/bin/env python3
"""The socket Claude Code's side talks to him over.

    any  POST /ping   {}               <- {ok}      is he running?
    any  POST /cue    {cue: "wave"}    <- {ok}
    mod  POST /tag    {session_id}     <- {ok, name, dot}   how he labels this session

He only listens for small talk here. Nothing on this socket can answer, allow or
deny anything: a permission prompt is answered in the terminal. A mod from an
older version that still asks is told 404, and falls back to its own dialog.

The socket is created mode 0600 in a directory only you can enter. No GTK here;
`cue` runs on the server's thread and must hand over to the main loop itself.
"""

import json
import os
import socket
import socketserver
import stat
import threading
from http.server import BaseHTTPRequestHandler

BODY_MAX = 64 * 1024    # bytes; a request is a few hundred


# ------------------------------------------------------------------ the server
class _Server(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True
    allow_reuse_address = True


def _handler(bridge):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *_a):          # the default wants a TCP address
            pass

        def _reply(self, code, obj):
            body = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):  # noqa: N802 - http.server's spelling
            try:
                n = int(self.headers.get("content-length") or 0)
            except ValueError:
                n = 0
            if n > BODY_MAX:
                return self._reply(413, {"error": "too large"})
            try:
                d = json.loads(self.rfile.read(n) or b"{}") if n else {}
            except ValueError:
                return self._reply(400, {"error": "bad json"})
            if not isinstance(d, dict):
                return self._reply(400, {"error": "bad json"})
            try:
                out = bridge.route(self.path, d)
            except Exception as exc:          # never take the server down
                print(f"bridge: {self.path} failed: {exc}", flush=True)
                return self._reply(500, {"error": "failed"})
            if out is None:
                return self._reply(404, {"error": "no such route"})
            return self._reply(200, out)

        def do_GET(self):  # noqa: N802
            return self.do_POST()

    return Handler


class Bridge:
    """The socket. `cue(d)` and `tag(d)` are the daemon's to supply."""

    def __init__(self, path, cue=None, tag=None):
        self.path = str(path)
        self.cue = cue or (lambda d: {"ok": False})
        self.tag = tag or (lambda d: {"ok": False})
        self._server = None

    def route(self, path, d):
        if path == "/ping":
            return {"ok": True}
        if path == "/tag":
            return self.tag(d)
        if path == "/cue":
            return self.cue(d)
        return None

    def start(self):
        """Bind and serve on a thread. Returns self, or None if it could not."""
        directory = os.path.dirname(self.path)
        try:
            os.makedirs(directory, mode=0o700, exist_ok=True)
            os.chmod(directory, 0o700)
        except OSError as exc:
            print(f"bridge: cannot prepare {directory}: {exc}", flush=True)
            return None
        if os.path.exists(self.path):
            if _alive(self.path):
                print(f"bridge: {self.path} is served by someone else", flush=True)
                return None
            try:
                os.unlink(self.path)
            except OSError:
                pass
        old = os.umask(0o177)                 # the socket is born 0600
        try:
            self._server = _Server(self.path, _handler(self))
        except OSError as exc:
            print(f"bridge: cannot bind {self.path}: {exc}", flush=True)
            return None
        finally:
            os.umask(old)
        try:
            os.chmod(self.path, stat.S_IRUSR | stat.S_IWUSR)
        except OSError:
            pass
        threading.Thread(target=self._server.serve_forever, name="bridge",
                         daemon=True).start()
        print(f"bridge: listening on {self.path}", flush=True)
        return self

    def stop(self):
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
            try:
                os.unlink(self.path)
            except OSError:
                pass


def _alive(path):
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(0.5)
    try:
        s.connect(path)
        return True
    except OSError:
        return False
    finally:
        s.close()
