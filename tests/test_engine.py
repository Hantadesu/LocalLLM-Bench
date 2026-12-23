"""Integration tests with synthetic HTTP responses on a random loopback port."""

import json
import os
import threading
import unittest
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest.mock import patch

from llmbench.engine import BenchError, list_models, run_once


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


class EngineTests(unittest.TestCase):
    def test_local_model_list(self):
        names = ["text/a", "text/a", "b", " ", "line\nbreak", "\x1b[m", "x\u202e", None]
        body = json.dumps({"data": [{"id": name} for name in names]}).encode()
        with serve((200, body)) as (port, requests):
            self.assertEqual(list_models(port), ["text/a", "b"])
            self.assertEqual(requests[0][0], "/v1/models")

    def test_measurement(self):
        stream = (
            event(choices=[{"delta": {"role": "assistant"}}])
            + event(choices=[{"delta": {"reasoning_content": "scratch"}}])
            + TEXT
            + event(choices=[{"delta": {}, "finish_reason": "length"}])
            + event(choices=[], usage={"completion_tokens": 40})
            + DONE
        )
        with serve((200, stream)) as (port, requests):
            with patch("llmbench.engine.time") as clock:
                clock.perf_counter.side_effect = [0, 0.1, 0.2, 0.5, 1.8, 1.9, 2]
                result = run_once("synthetic-model", port, max_tokens=50)
        self.assertEqual(result, {
            "ttft_ms": 500.0, "elapsed_ms": 2000.0,
            "completion_tokens": 40, "tokens_per_second": 20.0,
        })
        path, body, headers = requests[0]
        self.assertEqual(path, "/v1/chat/completions")
        self.assertEqual(body["model"], "synthetic-model")
        self.assertEqual(body["max_tokens"], 50)
        self.assertTrue(body["stream"])
        self.assertTrue(body["stream_options"]["include_usage"])
        self.assertNotIn("Authorization", headers)

    def test_fallback_without_token_guessing(self):
        with serve((422, b"Unsupported stream_options"), (200, TEXT + DONE)) as (port, requests):
            result = run_once("local-model", port)
        self.assertEqual(len(requests), 2)
        self.assertNotIn("stream_options", requests[1][1])
        self.assertIsNone(result["completion_tokens"])
        self.assertIsNone(result["tokens_per_second"])

    def test_invalid_token_counts(self):
        for count in (True, 0, -1, "7", 1.5):
            stream = b": heartbeat\r\n\r\n" + TEXT + event(usage={"completion_tokens": count}) + DONE
            with self.subTest(count=count), serve((200, stream)) as (port, _):
                self.assertIsNone(run_once("local-model", port)["tokens_per_second"])

    def test_interrupted_or_bad_stream(self):
        for body in (TEXT, DONE, b"data: not-json\n", event(error="secret") + DONE):
            with self.subTest(body=body), serve((200, body)) as (port, _):
                with self.assertRaises(BenchError) as raised:
                    run_once("private-model", port)
                self.assertNotIn("private-model", str(raised.exception))
                self.assertNotIn("secret", str(raised.exception))

    def test_no_proxy_redirect_or_error_disclosure(self):
        for status in (302, 400, 401, 500):
            with self.subTest(status=status), serve((status, b"sensitive")) as (port, requests):
                with patch.dict(os.environ, {"HTTP_PROXY": "http://127.0.0.1:1", "NO_PROXY": ""}):
                    with self.assertRaises(BenchError) as raised:
                        run_once("private-model", port)
                self.assertNotIn("sensitive", str(raised.exception))
                self.assertEqual(len(requests), 1)

    def test_validation_before_network_access(self):
        with patch("llmbench.engine.http.client.HTTPConnection") as connect:
            for port in (0, 65536, True, "1234", "example.invalid"):
                with self.assertRaises(BenchError):
                    list_models(port)
            for args in ({"model": "bad\nname"}, {"model": "ok", "max_tokens": 0},
                         {"model": "ok", "timeout": float("nan")}):
                with self.assertRaises(BenchError):
                    run_once(**args)
            connect.assert_not_called()


if __name__ == "__main__":
    unittest.main()
