"""End-to-end tests for the entry point, persistence and data minimization."""

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import bench
from tests.fixtures import DONE, TEXT, event, serve


class LauncherTests(unittest.TestCase):
    def setUp(self):
        clean = tempfile.TemporaryDirectory()
        self.addCleanup(clean.cleanup)
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(clean.name)

    def invoke(self, *args, status=0):
        stream = io.StringIO()
        with redirect_stdout(stream), redirect_stderr(stream):
            self.assertEqual(bench.main(list(args)), status, stream.getvalue())
        return stream.getvalue()

    def test_demo_offline_and_save_is_opt_in(self):
        with (
            patch("socket.socket", side_effect=AssertionError),
            patch("bench.hardware.detect", side_effect=AssertionError),
        ):
            self.assertIn("SYNTHETIC", self.invoke("demo"))
            self.assertEqual(list(Path.cwd().iterdir()), [])
            self.invoke("demo", "--save")
            self.invoke("demo", "--save")
        for number in ("001", "002"):
            path = Path("reports") / f"demo-{number}"
            self.assertIn("Synthetic demo", (path / "report.html").read_text(encoding="utf-8"))
            data = json.loads((path / "metrics.json").read_text(encoding="utf-8"))
            self.assertEqual(data, bench.synthetic())

    def test_complete_comparison_is_anonymous(self):
        ids = ["private-folder/alpha", "local-path/beta"]
        listing = json.dumps({"data": [{"id": name} for name in ids]}).encode()
        response = TEXT + event(usage={"completion_tokens": 10}, extra="private-data") + DONE
        with serve((200, listing), (200, response)) as (port, requests):
            terminal = self.invoke(
                "run", "--models", "1", "2", "--runs", "2", "--warmups", "1", "--port", str(port), "--save"
            )
        self.assertEqual([r[1]["model"] for r in requests[1:]], [ids[0]] * 3 + [ids[1]] * 3)
        dest = Path("reports/run-001")
        output = (dest / "metrics.json").read_text(encoding="utf-8")
        page = (dest / "report.html").read_text(encoding="utf-8")
        for marker in [*ids, "synthetic-output", "private-data", "paper airplane", str(Path.cwd())]:
            self.assertNotIn(marker, terminal + output + page)
        data = json.loads(output)
        self.assertFalse(data["demo"])
        self.assertEqual([s["label"] for s in data["series"]], ["A", "B"])
        for series in data["series"]:
            self.assertEqual(len(series["runs"]), 2)
            for run in series["runs"]:
                self.assertEqual(
                    set(run), set(bench.METRICS) | {"finish_reason", "model_check", "hit_output_cap"}
                )
                self.assertIs(run["hit_output_cap"], False)
                self.assertEqual((run["finish_reason"], run["model_check"]), ("unknown", "unknown"))
                self.assertEqual(run["completion_tokens"], 10)

    def test_missing_usage(self):
        with serve((200, b'{"data":[{"id":"test"}]}'), (200, TEXT + DONE)) as (port, _):
            self.assertIn("N/A", self.invoke("run", "--models", "1", "--port", str(port), "--save"))
        body = json.loads(Path("reports/run-001/metrics.json").read_text(encoding="utf-8"))
        self.assertIsNone(body["series"][0]["runs"][0]["tokens_per_second"])

    def test_invalid_selection_never_generates(self):
        with patch("bench.engine.list_models", return_value=["test"]), patch("bench.engine.run_once") as call:
            for args in (["0"], ["1", "1"], ["2"], ["1", "--runs", "0"], ["1", "--warmups", "6"]):
                self.invoke("run", "--models", *args, status=1)
            call.assert_not_called()

    def test_server_failure_leaves_no_report(self):
        with serve((200, b'{"data":[{"id":"secret-id"}]}'), (500, b"secret-error")) as (port, _):
            text = self.invoke("run", "--models", "1", "--port", str(port), "--save", status=1)
        self.assertNotIn("secret", text)
        self.assertFalse(Path("reports").exists())

    def test_menu(self):
        with patch("builtins.input", side_effect=["1", "n"]):
            self.assertIn("SYNTHETIC", self.invoke())
        self.assertFalse(Path("reports").exists())
        with (
            patch("builtins.input", side_effect=["2", "", "1"]),
            patch("bench.engine.list_models", return_value=["example"]),
            patch("bench.engine.run_once", side_effect=bench.BenchError("Stopped")),
        ):
            self.assertIn("Stopped", self.invoke(status=1))

    def test_capacity_calculation(self):
        info = {"ram_gib": 16, "unified": True, "vram_gib": []}
        with patch("bench.hardware.detect", return_value=info):
            text = self.invoke("memory", "--params-b", "7", "--bits", "4", "8")
            self.assertIn("3.26 GiB", text)
            self.assertIn("Unified", text)
            self.assertNotIn("VRAM", text)
            self.invoke("memory", "--params-b", "nan", status=1)

    def test_unknown_data_filtered(self):
        row = dict(zip(bench.METRICS, [0.1, 200, 1, 5], strict=True))
        self.assertEqual(bench.sample(dict(row, label="hidden")), row)
        with self.assertRaises(bench.BenchError):
            bench.sample(dict(row, ttft_ms="private"))


if __name__ == "__main__":
    unittest.main()
