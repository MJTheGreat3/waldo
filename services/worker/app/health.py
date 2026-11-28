"""Small HTTP server for probes and Prometheus, run beside the RQ worker.

/health  200 while Redis answers, 503 otherwise
/metrics Prometheus text format
"""

import json
import logging
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

log = logging.getLogger("waldo.worker.health")


def make_server(redis, port: int) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/health":
                try:
                    ok = bool(redis.ping())
                except Exception:
                    ok = False
                body = json.dumps({"status": "ok" if ok else "unavailable", "redis": ok})
                self._send(200 if ok else 503, body.encode(), "application/json")
            elif self.path == "/metrics":
                self._send(200, generate_latest(), CONTENT_TYPE_LATEST)
            else:
                self._send(404, b"not found", "text/plain")

        def _send(self, status, body, content_type):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):  # keep probe traffic out of the logs
            pass

    return ThreadingHTTPServer(("0.0.0.0", port), Handler)


def start_in_background(redis, port: int) -> ThreadingHTTPServer:
    server = make_server(redis, port)
    threading.Thread(target=server.serve_forever, daemon=True, name="health").start()
    log.info("health server listening", extra={"port": server.server_address[1]})
    return server
