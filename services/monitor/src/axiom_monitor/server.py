"""Local HTTP server for n8n and the desk: GET /tick?after=<seq>, GET /state and GET /health.

/tick returns outbox items after the cursor and acknowledges (drops) the ones at or below it; it
answers 503 when the compute loop has stopped or its last pass is stale. /state is a pure read.

Binds 127.0.0.1 only. Secrets come from the environment: DHAN_CLIENT_ID, DHAN_TOKEN_FILE (or
DHAN_ACCESS_TOKEN), and optional MONITOR_KEY, which callers must send as X-Monitor-Key. Every
response is scrubbed of those values in case an upstream error echoed one back.
"""

import argparse
import hmac
import json
import os
import threading
from collections.abc import Callable
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, cast
from urllib.parse import parse_qs, urlsplit

from axiom_data.vendors.dhan import DhanClient, TokenProvider
from axiom_data.vendors.dhan_feed import DhanFeed
from axiom_data.vendors.dhan_master import parse_scrip_master

from axiom_monitor.config import load
from axiom_monitor.runtime import Runtime
from axiom_monitor.tick import IST


def scrub(o: Any, secrets: list[str]) -> Any:
    """Replace each secret inside every string of a JSON-shaped value."""
    if isinstance(o, str):
        for s in secrets:
            o = o.replace(s, "<redacted>")
        return o
    if isinstance(o, dict):
        return {scrub(k, secrets): scrub(v, secrets) for k, v in cast(dict[Any, Any], o).items()}
    if isinstance(o, list):
        return [scrub(v, secrets) for v in cast(list[Any], o)]
    return o


def make_handler(
    runtime: Runtime, key: str | None, secrets: Callable[[], list[str]] = list
) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def _send(self, status: int, body: dict[str, Any]) -> None:
            data = json.dumps(scrub(body, [s for s in secrets() if s])).encode()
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
            url = urlsplit(self.path)
            if url.path == "/health":
                self._send(200, {"ok": True})
            elif url.path == "/state":
                self._send(200, runtime.state())
            elif url.path == "/tick":
                raw = parse_qs(url.query).get("after", [None])[0]
                if raw is not None and not raw.isdigit():
                    self._send(400, {"error": "after must be a whole number"})
                    return
                health = runtime.health()
                if not health["ok"]:
                    self._send(503, {"error": health["error"], "loop": health})
                    return
                self._send(200, runtime.drain(None if raw is None else int(raw)))
            else:
                self._send(404, {"error": "use /tick, /state or /health"})

        def log_message(self, format: str, *args: Any) -> None:
            return  # quiet: request lines would only repeat the n8n schedule

    return Handler


def main() -> None:
    ap = argparse.ArgumentParser(description="Read-only Dhan options monitor for n8n")
    ap.add_argument("--config", type=Path, default=Path("services/monitor/monitor.json"))
    ap.add_argument("--port", type=int, default=8787)
    args = ap.parse_args()
    config = load(args.config)
    client_id = os.environ.get("DHAN_CLIENT_ID", "")
    tokens = TokenProvider.from_env()
    key = os.environ.get("MONITOR_KEY") or None
    contracts = (
        parse_scrip_master(config.scrip_master, tuple(u.name for u in config.underlyings))
        if config.scrip_master is not None
        else {}
    )
    runtime = Runtime(DhanClient(client_id, tokens), config, contracts=contracts)
    now = datetime.now(IST)
    runtime.start(now)
    runtime.step(now)  # one pass first, so the feed subscribes to the chain strikes near ATM
    stop = threading.Event()
    feed = DhanFeed(tokens, client_id, runtime.instruments())
    threading.Thread(target=feed.run, args=(runtime.on_event, stop), daemon=True).start()
    runtime.start_loop(stop)

    seen: list[str] = []  # every token read so far: an old one may still sit in an error

    def secrets() -> list[str]:
        try:
            current = tokens.token()
        except OSError:  # token file mid-rotation: scrub the ones already seen
            return [client_id, key or "", *seen]
        if current not in seen:
            seen.append(current)
        return [client_id, key or "", *seen]

    server = ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(runtime, key, secrets))
    print(f"axiom-monitor on http://127.0.0.1:{args.port} (GET /tick?after=<seq>, /state, /health)")
    try:
        server.serve_forever()
    finally:
        stop.set()


if __name__ == "__main__":
    main()
