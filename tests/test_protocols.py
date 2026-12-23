"""Loopback-only protocol fixtures. Every identifier and key is synthetic."""

import io
import json
import threading
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

from llmbench import engine
from llmbench.transport import BenchError, Cancellation
from tests.fixtures import DONE, TEXT, event, serve, trickle


def ndjson(*chunks):
    return b"".join(json.dumps(chunk).encode() + b"\n" for chunk in chunks)


class ProtocolTests(unittest.TestCase):
    def test_native_ollama_local_only(self):
        names = [
            {"name": "a:local"},
            {"name": "a:cloud"},
            {"name": "b:2b-cloud"},
            {"name": "not-local", "remote_host": "invalid"},
            {"name": "x", "remote_model": "y"},
            {"name": "a:local"},
            {"name": "b"},
            {"name": 9},
            [],
            None,
        ]
        listing = json.dumps({"models": names}).encode()
        stream = ndjson(
            {"message": {"thinking": "example"}, "done": False},
            {"message": {"content": " "}, "done": False},
            {"message": {"content": "example"}, "done": False},
            {"done": True, "done_reason": "stop", "eval_count": 24, "eval_duration": 1},
        )
        with serve((200, listing), (200, stream)) as (port, requests):
            self.assertEqual(engine.list_models(port, backend="ollama"), ["a:local", "b"])
            with patch("llmbench.engine.time") as clock:
                clock.perf_counter.side_effect = [0, 0.1, 0.2, 0.3, 1.5]
                result = engine.run_once("a:local", port, 64, backend="ollama", workload="chinese")
        self.assertEqual([r[0] for r in requests], ["/api/tags", "/api/chat"])
        body = requests[1][1]
        self.assertEqual(body["options"], {"temperature": 0, "num_predict": 64})
        self.assertEqual(body["messages"][0]["content"], engine.PROMPTS["chinese"])
        self.assertNotIn("stream_options", body)
        self.assertEqual(result["ttft_ms"], 300)
        self.assertEqual(result["tokens_per_second"], 16)
        self.assertEqual(result["elapsed_ms"], 1500)

    def test_ollama_missing_tokens_and_bad_endings(self):
        message = {"message": {"content": "text"}}
        with serve((200, ndjson(dict(message, done=True)))) as (port, _):
            self.assertIsNone(engine.run_once("x", port, backend="ollama")["completion_tokens"])
        for last in (
            {},
            {"done": 1},
            {"done": True, "done_reason": "error"},
            {"error": "fixture"},
            {"message": None},
            None,
        ):
            with self.subTest(last=last), serve((200, ndjson(message, last))) as (port, _):
                with self.assertRaises(BenchError) as error:
                    engine.run_once("x", port, backend="ollama")
                self.assertNotIn("fixture", str(error.exception))

    def test_sse_multiline_bom_crlf_and_whitespace(self):
        stream = (
            b"\xef\xbb\xbf: ping\r\n\r\nevent: message\r\ndata:\r\n"
            + event(choices=[{"delta": {"content": " \n"}}])
            + b'data: {"choices": [\r\ndata: {"delta": {"content": "a"}}]}\r\n\r\n'
            + event(usage={"completion_tokens": 2})
            + DONE
        )
        with serve((200, stream)) as (port, _):
            self.assertEqual(engine.run_once("x", port)["completion_tokens"], 2)
        with serve((200, event(choices=[{"delta": {"content": "\t "}}]) + DONE)) as (port, _):
            with self.assertRaises(BenchError):
                engine.run_once("x", port)

    def test_invalid_sse_responses(self):
        for body in (
            b"data: null\n",
            b"data: {}\n\ndata: oops\n\n",
            event(choices="x"),
            b'event: error\ndata: {"message":"fixture-private"}\n\n',
            event(choices=[{"delta": {"content": True}}]),
            event(choices=[{"delta": "x"}]),
            event(choices=[{"finish_reason": "tool_calls"}]),
            b"data: \xff\n",
        ):
            with self.subTest(body=body), serve((200, TEXT + body + DONE)) as (port, _):
                with self.assertRaises(BenchError):
                    engine.run_once("x", port)

    def test_global_http_debug_does_not_log_request_or_key(self):
        output = io.StringIO()
        with (
            serve((200, TEXT + DONE)) as (port, _),
            patch("http.client.HTTPConnection.debuglevel", 1),
            redirect_stdout(output),
            redirect_stderr(output),
        ):
            engine.run_once("private-example", port, api_key="fixture-only")
        self.assertEqual(output.getvalue(), "")

    def test_hard_deadline_and_manual_stop(self):
        with trickle() as (port, _):
            start = time.monotonic()
            with self.assertRaisesRegex(BenchError, "timed out"):
                engine.run_once("x", port, timeout=0.15)
            self.assertLess(time.monotonic() - start, 2)
        cancel = Cancellation()
        with trickle() as (port, started):

            def stop():
                if started.wait(1):
                    cancel.stop()

            thread = threading.Thread(target=stop)
            thread.start()
            with self.assertRaisesRegex(BenchError, "Stopped"):
                engine.run_once("x", port, timeout=2, cancel=cancel)
            thread.join()
        with patch("http.client.HTTPConnection") as conn:
            with self.assertRaises(BenchError):
                engine.list_models(port, cancel=cancel)
            conn.assert_not_called()

    def test_minimal_authentication_and_errors(self):
        key = "test-only-marker"
        body = json.dumps({"data": [{"id": key}, {"id": "ok"}]}).encode()
        with serve((200, body), (401, key.encode())) as (port, requests):
            self.assertEqual(engine.list_models(port, api_key=key), ["ok"])
            with self.assertRaises(BenchError) as raised:
                engine.run_once("ok", port, api_key=key)
        self.assertNotIn(key, str(raised.exception))
        for _, body, headers in requests:
            self.assertEqual(headers["Authorization"], "Bearer " + key)
            self.assertNotIn(key, str(body))

    def test_limits_and_preflight(self):
        with patch("http.client.HTTPConnection") as connect:
            for opts in (
                {"api_key": "test\nkey"},
                {"api_key": ""},
                {"api_key": "test", "backend": "ollama"},
                {"workload": "other"},
                {"backend": "remote"},
                {"timeout": -1},
            ):
                with self.assertRaises(BenchError):
                    engine.run_once("x", **opts)
            with self.assertRaises(BenchError):
                engine.run_once("foo:2b-cloud")
            connect.assert_not_called()
        for attr, method, args, data in (
            ("_LIMIT", engine.list_models, (), b" " * 101),
            ("_LIMIT", engine.run_once, ("x",), b" " * 101),
            ("_STREAM_LIMIT", engine.run_once, ("x",), b":x\n" * 50),
        ):
            with patch.object(engine, attr, 100), serve((200, data)) as (port, _):
                with self.assertRaisesRegex(BenchError, "too large"):
                    method(*args, port)
