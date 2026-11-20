import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest
import serve


@pytest.fixture
def server(monkeypatch):
    monkeypatch.setitem(serve.live.JOBS, "report", lambda now: "scorecard text")

    def boom(now):
        raise ValueError("no history")

    monkeypatch.setitem(serve.live.JOBS, "eod", boom)
    monkeypatch.setattr(serve.live, "main", lambda name: serve.live.JOBS[name](None))
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), serve.make_handler("k3y"))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()


def call(url, method="POST", key="k3y"):
    req = urllib.request.Request(url, method=method, data=b"" if method == "POST" else None)
    if key is not None:
        req.add_header("X-Monitor-Key", key)
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, r.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()


def test_jobs_health_and_errors(server):
    assert call(f"{server}/job/report") == (200, "scorecard text")
    assert call(f"{server}/health", "GET") == (200, "ok")
    code, text = call(f"{server}/job/eod")
    assert code == 200 and text == "ERROR in eod: ValueError: no history"
    assert call(f"{server}/job/nope")[0] == 404
    assert call(f"{server}/other")[0] == 404


def test_key_required_when_set(server):
    assert call(f"{server}/job/report", key=None)[0] == 401
    assert call(f"{server}/job/report", key="wrong")[0] == 401
    assert call(f"{server}/health", "GET", key="wrong")[0] == 401


def test_no_key_configured_allows_calls(monkeypatch):
    monkeypatch.setitem(serve.live.JOBS, "report", lambda now: "x")
    monkeypatch.setattr(serve.live, "main", lambda name: serve.live.JOBS[name](None))
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), serve.make_handler(None))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        assert call(f"http://127.0.0.1:{httpd.server_address[1]}/job/report", key=None) == (
            200,
            "x",
        )
    finally:
        httpd.shutdown()
