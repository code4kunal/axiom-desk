"""Local HTTP server for n8n: GET /tick (one monitor pass) and GET /health.

Binds 127.0.0.1 only. Secrets come from the environment: DHAN_CLIENT_ID, DHAN_ACCESS_TOKEN, and
optional MONITOR_KEY, which callers must send as X-Monitor-Key.
"""

import argparse
import hmac
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from axiom_data.vendors.dhan import DhanClient

from axiom_monitor.config import load
from axiom_monitor.tick import Monitor


def make_handler(monitor: Monitor, key: str | None) -> type[BaseHTTPRequestHandler]:
    lock = threading.Lock()  # one pass at a time; n8n retries never overlap a tick

    class Handler(BaseHTTPRequestHandler):
        def _send(self, status: int, body: dict[str, Any]) -> None:
            data = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:
            if key is not None and not hmac.compare_digest(
                self.headers.get("X-Monitor-Key", ""), key
            ):
                self._send(401, {"error": "bad or missing X-Monitor-Key"})
                return
            if self.path == "/health":
                self._send(200, {"ok": True})
            elif self.path == "/tick":
                with lock:
                    result = monitor.tick()
                self._send(200, result)
            else:
                self._send(404, {"error": "use /tick or /health"})

        def log_message(self, format: str, *args: Any) -> None:
            return  # quiet: request lines would only repeat the n8n schedule

    return Handler


def main() -> None:
    ap = argparse.ArgumentParser(description="Read-only Dhan options monitor for n8n")
    ap.add_argument("--config", type=Path, default=Path("services/monitor/monitor.json"))
    ap.add_argument("--port", type=int, default=8787)
    args = ap.parse_args()
    client = DhanClient(
        os.environ.get("DHAN_CLIENT_ID", ""), os.environ.get("DHAN_ACCESS_TOKEN", "")
    )
    monitor = Monitor(client, load(args.config))
    server = ThreadingHTTPServer(
        ("127.0.0.1", args.port), make_handler(monitor, os.environ.get("MONITOR_KEY") or None)
    )
    print(f"axiom-monitor on http://127.0.0.1:{args.port} (GET /tick, /health)")
    server.serve_forever()


if __name__ == "__main__":
    main()
