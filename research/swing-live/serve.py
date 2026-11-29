"""HTTP trigger for n8n: POST /job/<open|close|eod|report|bootstrap> runs live.main, GET /health.

Same conventions as services/monitor (axiom-monitor) so one n8n drives both: binds 127.0.0.1
only, and when MONITOR_KEY is set every request must send it as X-Monitor-Key. Port 8788
(axiom-monitor uses 8787), or SWING_PORT. Job errors come back as 200 with an "ERROR" line so
n8n still forwards them to Telegram.
"""

import hmac
import os
import threading
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import live

LOCK = threading.Lock()  # one job at a time: jobs share the ledger files


def run_job(name):
    if name not in live.JOBS:
        return 404, f"unknown job {name!r}; one of {sorted(live.JOBS)}"
    with LOCK:
        try:
            return 200, live.main(name)
        except Exception as exc:  # report every failure to the operator instead of dying silently
            traceback.print_exc()
            return 200, f"ERROR in {name}: {type(exc).__name__}: {str(exc)[:300]}"


def make_handler(key):
    class Handler(BaseHTTPRequestHandler):
        def _send(self, code, text):
            body = text.encode()
            self.send_response(code)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _authorised(self):
            if key is None or hmac.compare_digest(self.headers.get("X-Monitor-Key", ""), key):
                return True
            self._send(401, "bad or missing X-Monitor-Key")
            return False

        def do_GET(self):
            if self._authorised():
                self._send(*((200, "ok") if self.path == "/health" else (404, "use /health")))

        def do_POST(self):
            if not self._authorised():
                return
            parts = self.path.strip("/").split("/")
            ok = len(parts) == 2 and parts[0] == "job"
            self._send(*(run_job(parts[1]) if ok else (404, "use /job/<name>")))

        def log_message(self, format, *args):
            return  # quiet: request lines would only repeat the n8n schedule

    return Handler


def main():
    port = int(os.environ.get("SWING_PORT", 8788))
    server = ThreadingHTTPServer(
        ("127.0.0.1", port), make_handler(os.environ.get("MONITOR_KEY") or None)
    )
    print(f"swing-live on http://127.0.0.1:{port} (POST /job/<name>, GET /health)")
    server.serve_forever()


if __name__ == "__main__":
    main()
