"""Loopback control server: static GUI plus JSON command/status API.

The console talks to the scanner through POST /api/command only; there is no
raw socket access from the browser. Point telemetry is read-only.
"""
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from pathlib import Path
import json
import mimetypes
import urllib.parse

from .scanner import MockScanner, ScannerError

WEB_FILES = {"/": "index.html", "/app.js": "app.js", "/style.css": "style.css"}


def make_handler(scanner: MockScanner, webroot: Path):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def send(self, status, body, kind="application/json"):
            if not isinstance(body, bytes):
                body = json.dumps(body, allow_nan=False).encode()
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            path = urllib.parse.urlsplit(self.path).path
            if path == "/api/status":
                self.send(200, {**scanner.status(), "events": scanner.events_tail(40)})
            elif path == "/api/live":
                self.send(200, scanner.live())
            elif path == "/api/points":
                query = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
                n = min(int(query.get("n", ["1500"])[0]), 3900)
                pts = list(scanner.recent)[-n:]
                self.send(200, {"points": [
                    {"x": p.x, "y": p.y, "z": p.z, "i": p.intensity, "q": p.quality}
                    for p in pts
                ]})
            else:
                name = WEB_FILES.get(path)
                if name is None:
                    self.send(404, {"error": "not found"})
                    return
                file = webroot / name
                if not file.is_file():
                    self.send(404, {"error": "web asset unavailable"})
                    return
                self.send(200, file.read_bytes(),
                          mimetypes.guess_type(str(file))[0] or "text/plain")

        def do_POST(self):
            origin = self.headers.get("Origin")
            if origin and urllib.parse.urlsplit(origin).netloc != self.headers.get("Host"):
                self.send(403, {"error": "cross-origin requests refused"})
                return
            if self.headers.get_content_type() != "application/json":
                self.send(415, {"error": "JSON content type required"})
                return
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 1024 * 1024:
                    raise ValueError("request exceeds allowed size or is empty")
                data = json.loads(self.rfile.read(size))
                if not isinstance(data, dict):
                    raise ValueError("request must be an object")
                path = urllib.parse.urlsplit(self.path).path
                if path == "/api/command":
                    command = data.get("command")
                    if not isinstance(command, str):
                        raise ValueError("command must be a string")
                    params = data.get("params") or {}
                    if not isinstance(params, dict):
                        raise ValueError("params must be an object")
                    self.send(200, scanner.command(command, params))
                else:
                    self.send(404, {"error": "not found"})
            except ScannerError as e:
                self.send(409, {"error": str(e)})
            except (ValueError, TypeError) as e:
                self.send(400, {"error": str(e)})

    return Handler


def serve(host="127.0.0.1", port=8770, udp_target=None):
    scanner = MockScanner(udp_target=udp_target)
    scanner.start()
    webroot = Path(__file__).resolve().parents[2] / "web"
    if not webroot.is_dir():
        raise ValueError("run from the source checkout; web/ assets required")
    server = ThreadingHTTPServer((host, port), make_handler(scanner, webroot))
    print(f"Narwhal Console: http://{host}:{server.server_port}", flush=True)
    if udp_target:
        print(f"NWP1 stream -> {udp_target[0]}:{udp_target[1]}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        scanner.close()
        server.server_close()
