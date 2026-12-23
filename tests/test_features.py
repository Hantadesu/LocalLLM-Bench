"""CLI privacy defaults, scheduling, rendering and memory budget arithmetic."""

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from llmbench import cli, engine, hardware, report
from llmbench.metrics import centers, p95
from llmbench.runner import Plan, synthetic
from llmbench.transport import BenchError
from tests.fixtures import DONE, TEXT, event, serve


class CommandTests(unittest.TestCase):
    def setUp(self):
        clean = tempfile.TemporaryDirectory()
        self.addCleanup(clean.cleanup)
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(clean.name)

    def invoke(self, *args, status=0):
        stream = io.StringIO()
        with redirect_stdout(stream), redirect_stderr(stream):
            self.assertEqual(cli.main(list(args)), status, stream.getvalue())
        return stream.getvalue()

    def test_masked_by_default_and_explicit_reveal(self):
        with patch("llmbench.engine.list_models", return_value=["fixture-private"]):
            self.assertNotIn("fixture-private", self.invoke("models"))
            self.assertIn("fixture-private", self.invoke("models", "--show-ids"))
            with (
                patch("builtins.input", side_effect=["2", "", "show", "1"]),
                patch("llmbench.engine.run_once", side_effect=BenchError("Stopped")),
            ):
                self.assertIn("fixture-private", self.invoke(status=1))

    def test_parser_never_echoes_unknown_options_or_private_values(self):
        marker = "fixture-private"
        bad = [
            [marker],
            ["run", "--models", marker],
            ["run", "--models", "1", "--port", marker],
            ["models", "--backend", marker],
            ["run", "--models", "1", "--workload", marker],
            ["demo", "--lang", marker],
            ["demo", "--unknown", marker],
            ["memory", "--bits", marker],
        ]
        with patch("http.client.HTTPConnection", side_effect=AssertionError):
            for args in bad:
                with self.subTest(args=args):
                    self.assertNotIn(marker, self.invoke(*args, status=2))
            self.invoke("models", "--show", status=2)
            self.invoke("demo", "--csv", status=1)
            for args in (
                ["--runs", "0"],
                ["--port", "0"],
                ["--max-tokens", "-1"],
                ["--timeout", "nan"],
                ["--warmups", "6"],
                ["1"],
                ["2", "3", "4", "5", "6", "7", "8", "9"],
            ):
                self.invoke("run", "--models", "1", *args, status=1)
        self.assertEqual(list(Path.cwd().iterdir()), [])

    def test_no_key_reads_by_default_or_when_echo_is_possible(self):
        with (
            patch("llmbench.cli.getpass.getpass", side_effect=AssertionError),
            patch("llmbench.engine.list_models", return_value=["test"]),
            patch("sys.stdin.isatty", return_value=False),
        ):
            self.invoke("models")
            self.invoke("models", "--ask-key", status=1)
            self.invoke("models", "--backend", "ollama", "--ask-key", status=1)
        self.assertFalse(Path("reports").exists())

    def test_opt_in_key_is_used_for_listing_and_run_only(self):
        marker = "fixture-private"
        listing = json.dumps({"data": [{"id": "test"}]}).encode()
        with serve((200, listing), (200, TEXT + DONE)) as (port, requests):
            stream = io.StringIO()
            stream.isatty = lambda: True
            with (
                redirect_stdout(stream),
                redirect_stderr(stream),
                patch("sys.stdin.isatty", return_value=True),
                patch("llmbench.cli.getpass.getpass", return_value=marker) as getpass,
            ):
                code = cli.main(
                    [
                        "run",
                        "--models",
                        "1",
                        "--ask-key",
                        "--warmups",
                        "0",
                        "--runs",
                        "1",
                        "--port",
                        str(port),
                        "--save",
                        "--csv",
                    ]
                )
        self.assertEqual(code, 0)
        self.assertEqual(getpass.call_count, 1)
        self.assertEqual(len(requests), 2)
        for _, body, headers in requests:
            self.assertEqual(headers["Authorization"], "Bearer " + marker)
            self.assertNotIn(marker, str(body))
        for file in Path("reports/run-001").iterdir():
            self.assertNotIn(marker, file.read_text(encoding="utf-8") + stream.getvalue())

    def test_native_ollama_and_language(self):
        listing = b'{"models":[{"name":"fake"}]}'
        reply = b'{"message":{"content":"output"},"done":true,"eval_count":7}\n'
        with serve((200, listing), (200, reply)) as (port, requests):
            output = self.invoke(
                "--lang",
                "zh",
                "run",
                "--models",
                "1",
                "--backend",
                "ollama",
                "--port",
                str(port),
                "--workload",
                "code",
                "--save",
                "--csv",
            )
        self.assertIn("本机实测", output)
        self.assertEqual(len(requests), 5)
        self.assertEqual(requests[1][1]["messages"][0]["content"], engine.PROMPTS["code"])
        self.assertIn("首段正文", Path("reports/run-001/report.html").read_text(encoding="utf-8"))
        self.assertTrue(Path("reports/run-001/metrics.csv").is_file())
        self.assertIn("模拟", self.invoke("demo", "--lang=zh"))

    def test_alternation_and_offline_compare(self):
        names = ["left-private", "right-private"]
        listing = json.dumps({"data": [{"id": name} for name in names]}).encode()
        stream = TEXT + event(usage={"completion_tokens": 10}) + DONE
        with serve((200, listing), (200, stream)) as (port, requests):
            output = self.invoke(
                "run",
                "--models",
                "1",
                "2",
                "--order",
                "alternate",
                "--port",
                str(port),
                "--runs",
                "3",
                "--warmups",
                "1",
                "--save",
            )
        self.assertEqual([names.index(r[1]["model"]) for r in requests[1:]], [0, 1, 0, 1, 1, 0, 0, 1])
        self.assertNotIn("private", output)
        with patch("socket.socket", side_effect=AssertionError):
            self.assertIn("SAVED MEASUREMENTS", self.invoke("compare", "run-001:B", "run-001:A", "--save"))
        saved = json.loads(Path("reports/compare-001/metrics.json").read_bytes())
        self.assertEqual(len(saved["series"][0]["runs"]), 3)
        self.assertEqual(saved["order"], "separate")

    def test_error_and_interrupt_leave_no_files(self):
        with (
            patch("llmbench.engine.list_models", return_value=["private"]),
            patch("llmbench.engine.run_once", side_effect=KeyboardInterrupt),
        ):
            self.assertIn("Stopped", self.invoke("run", "--models", "1", "--save", status=130))
        with patch("builtins.input", side_effect=EOFError):
            self.invoke(status=130)
        self.assertEqual(list(Path.cwd().iterdir()), [])

    def test_manual_estimates_do_not_probe(self):
        with patch("llmbench.hardware.detect", side_effect=AssertionError):
            text = self.invoke(
                "memory",
                "--params-b",
                "7",
                "--context",
                "8192",
                "--kv",
                "32",
                "8",
                "128",
                "--reserve-gib",
                "1",
                "--budget-gib",
                "8",
                "--bits",
                "4",
                "8",
            )
            self.assertIn("KV 1.00 GiB", text)
            self.assertIn("+2.74 GiB", text)
            self.assertIn("-0.52 GiB", text)
            self.invoke("memory", "--params-b", "7", "--no-probe")
            self.invoke("memory", "--no-probe", status=1)
            self.invoke("memory", "--params-b", "7", "--context", "100", status=1)
            self.invoke("memory", "--params-b", "7", "--parallel", "-1", status=1)
            self.invoke("memory", "--params-b", "7", "--budget-gib", "nan", status=1)


class MeasurementTests(unittest.TestCase):
    def test_plan_rejects_bad_settings(self):
        for args in (
            {"backend": "other"},
            {"order": "other"},
            {"workload": "other"},
            {"warmups": True},
            {"runs": 51},
            {"timeout": float("inf")},
        ):
            with self.assertRaises(BenchError):
                Plan(**args)

    def test_gqa_and_budget_math(self):
        self.assertEqual(hardware.kv_cache_gib(8192, 32, 8, 128), 1)
        self.assertEqual(hardware.kv_cache_gib(4096, 32, 8, 128, kv_bits=8, parallel=4), 1)
        for bad in (-1, 0, 1.5, True, float("inf"), float("nan")):
            with self.assertRaises(ValueError):
                hardware.kv_cache_gib(bad, 32, 8, 128)
        with self.assertRaises(ValueError):
            hardware.kv_cache_gib(100, 32, 8, 128, kv_bits=0)
        with self.assertRaises(ValueError):
            hardware.estimates(7, [4], reserve=float("nan"))

    def test_distribution_and_card_content(self):
        self.assertIsNone(p95(list(range(19))))
        self.assertIsNone(p95([1] * 20 + [None]))
        self.assertEqual(p95(list(reversed(range(1, 21)))), 19)
        self.assertEqual(p95(list(range(1, 22))), 20)
        data = synthetic()
        self.assertIn("85.00 ms earlier", report.render(data))
        self.assertIn("提前 85.00 ms", report.render(data, lang="zh"))
        self.assertNotIn('class="p95"', report.render(data))
        data["series"][0]["runs"] *= 7
        self.assertIn('class="p95"', report.render(data))
        data["series"][0]["runs"][0].update(completion_tokens=None, tokens_per_second=None)
        self.assertEqual(centers(data["series"][0]["runs"])[2:], [None, None])

    def test_standalone_html(self):
        for lang in ("zh", "en"):
            page = report.render(synthetic(), lang)
            for marker in (
                "<script",
                "<img",
                "<link",
                "url(",
                "@import",
                "<iframe",
                "src=",
                "href=",
                "http://",
                "https://",
            ):
                self.assertNotIn(marker, page.lower())
            self.assertIn("default-src 'none'", page)
            self.assertIn("@media print", page)
