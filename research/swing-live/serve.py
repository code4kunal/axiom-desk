"""HTTP trigger for n8n: POST /job/<open|close|eod|report> runs live.main and returns its text.

Errors come back as 200 with an "ERROR" line so n8n still forwards them to Telegram.
Listens on the compose network only (docker-compose.yml publishes no port for it).
"""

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


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        parts = self.path.strip("/").split("/")
        ok = len(parts) == 2 and parts[0] == "job"
        code, text = run_job(parts[1]) if ok else (404, "use /job/<name>")
        body = text.encode()
        self.send_response(code)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 8000), Handler).serve_forever()
