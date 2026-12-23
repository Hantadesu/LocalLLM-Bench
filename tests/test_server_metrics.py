"""Backend rates are optional and distinct from the user-visible end-to-end rate."""

import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

from llmbench import cli, engine, report, storage
from llmbench.metrics import SERVER_METRICS, centers, clean_report
from llmbench.runner import synthetic
from tests.fixtures import DONE, TEXT, event, serve


class ServerMetricsTests(unittest.TestCase):
    def test_backend_duration_fields(self):
        stream = (
            TEXT
            + event(
                usage={"completion_tokens": 40, "prompt_tokens": 3},
                timings={"predicted_n": 40, "predicted_ms": 1000, "private": "marker"},
            )
            + DONE
        )
        with serve((200, stream)) as (port, _), patch("llmbench.engine.time") as clock:
            clock.perf_counter.side_effect = [0, 0.1, 1.8, 2]
            row = engine.run_once("local", port)
        self.assertEqual(row["tokens_per_second"], 20)
        self.assertEqual(row["decode_tokens_per_second"], 40)
        self.assertEqual(row["prompt_tokens"], 3)
        self.assertNotIn("marker", str(row))

    def test_no_rate_from_invalid_or_incomplete_timing_fields(self):
        for count, elapsed in [
            (0, 7),
            ("9", 10),
            (9, False),
            (9, -1),
            (9, 0),
            (9, None),
            (9, float("inf")),
            (9, 1e-300),
            (True, 1),
        ]:
            with self.subTest(count=count, elapsed=elapsed):
                self.assertIsNone(engine._decode_rate(count, elapsed, 1000))

    def test_native_json_stdout_and_csv(self):
        listing = b'{"models":[{"name":"fixture-private"}]}'
        response = (
            json.dumps(
                {
                    "message": {"content": "fixture-text"},
                    "done": True,
                    "eval_count": 8,
                    "eval_duration": 200000000,
                    "prompt_eval_count": 5,
                    "extra": "fixture-private",
                }
            ).encode()
            + b"\n"
        )
        stdout, stderr = io.StringIO(), io.StringIO()
        with (
            serve((200, listing), (200, response)) as (port, _),
            redirect_stdout(stdout),
            redirect_stderr(stderr),
            patch("llmbench.cli.save_report") as save,
        ):
            status = cli.main(
                [
                    "run",
                    "--backend",
                    "ollama",
                    "--port",
                    str(port),
                    "--models",
                    "1",
                    "--json",
                    "--max-tokens",
                    "8",
                ]
            )
        self.assertEqual(status, 0)
        save.assert_not_called()
        self.assertEqual(stderr.getvalue(), "")
        self.assertNotIn("fixture", stdout.getvalue())
        data = json.loads(stdout.getvalue())
        self.assertEqual(data, clean_report(data))
        self.assertEqual(centers(data["series"][0]["runs"], SERVER_METRICS), [5, 40])
        self.assertIn("reached the output cap", report.render(data))
        self.assertIn("解码", report.render(data, lang="zh"))
        self.assertIn("prompt_tokens,decode_tokens_per_second", storage._csv(data))
        with redirect_stdout(stdout):
            cli.summary(data)
        self.assertIn("Decode tok/s", stdout.getvalue())

    def test_partial_server_fields_and_numeric_filter(self):
        data = synthetic()
        private = "private-content"
        runs = data["series"][0]["runs"]
        runs[0].update(prompt_tokens=5, decode_tokens_per_second=10)
        runs[1].update(prompt_tokens=private, decode_tokens_per_second=float("nan"))
        data = clean_report(data)
        self.assertEqual(centers(data["series"][0]["runs"], SERVER_METRICS), [None, None])
        self.assertNotIn(private, str(data) + report.render(data) + storage._csv(data))
        self.assertNotIn("nan", str(data))
