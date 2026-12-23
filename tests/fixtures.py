"""Reusable offline HTTP fixtures. All endpoints bind to ephemeral loopback ports."""

import json
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer


def event(**fields):
    return b"data: " + json.dumps(fields).encode() + b"\n"


TEXT = event(choices=[{"delta": {"content": "synthetic-output"}}])
DONE = b"data: [DONE]\n\n"


@contextmanager
def serve(*replies):
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            raw = self.rfile.read(int(self.headers.get("Content-Length", 0)))
            request = json.loads(raw) if raw else None
            requests.append((self.path, request, self.headers))
            status, body = replies[min(len(requests), len(replies)) - 1]
            self.send_response(status)
            self.send_header("Content-Length", str(len(body)))
            if status == 302:
                self.send_header("Location", "/unexpected")
            self.end_headers()
            self.wfile.write(body)

        do_POST = do_GET

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        worker = threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True)
        worker.start()
        try:
            yield server.server_port, requests
        finally:
            server.shutdown()
            worker.join()


@contextmanager
def trickle():
    started = threading.Event()
    finished = threading.Event()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            self.send_response(200)
            self.end_headers()
            started.set()
            for _ in range(500):
                if finished.wait(0.005):
                    break
                try:
                    self.wfile.write(b": still here\n\n")
                except OSError:
                    break

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        worker = threading.Thread(target=server.handle_request, daemon=True)
        worker.start()
        try:
            yield server.server_port, started
        finally:
            finished.set()
            worker.join(3)
