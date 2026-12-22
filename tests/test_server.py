import json
import threading
import urllib.request

import pytest

from narwhal_console.scanner import MockScanner
from narwhal_console.server import make_handler
from http.server import ThreadingHTTPServer
from pathlib import Path


@pytest.fixture
def base():
    webroot = Path(__file__).resolve().parents[1] / "web"
    scanner = MockScanner(seed=7)
    scanner.start()
    server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(scanner, webroot))
    port = server.server_port
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{port}"
    server.shutdown()
    scanner.close()


def get(base, path):
    with urllib.request.urlopen(base + path, timeout=5) as r:
        return r.status, json.loads(r.read())


def post(base, path, payload):
    req = urllib.request.Request(
        base + path, data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def test_serves_gui(base):
    with urllib.request.urlopen(base + "/", timeout=5) as r:
        assert b"Narwhal Console" in r.read()


def test_status_and_live(base):
    _, status = get(base, "/api/status")
    assert status["state"] == "SAFE" and status["simulated"]
    _, live = get(base, "/api/live")
    assert "points_per_s" in live


def test_command_flow(base):
    code, r = post(base, "/api/command", {"command": "arm"})
    assert code == 200 and r["state"] == "ARMED"
    code, r = post(base, "/api/command", {"command": "start_scan"})
    assert code == 200 and r["state"] == "SCANNING" and r["emitting"]
    code, err = post(base, "/api/command", {"command": "set_params", "params": {"nope": 1}})
    assert code == 409 and "unknown parameter" in err["error"]


def test_points_endpoint_empty_ok(base):
    _, d = get(base, "/api/points?n=10")
    assert d["points"] == []
