"""Reproducible statistics, old files, anonymous charts and strict comparability."""

import io
import json
import math
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from html.parser import HTMLParser
from pathlib import Path
from unittest.mock import patch

from llmbench import cli, report, storage
from llmbench.metrics import LETTERS, clean_report, statistics_for
from llmbench.transport import BenchError


def measured(*values, **settings):
    groups = []
    for elapsed in values:
        rows = [
            dict(
                ttft_ms=elapsed / 10,
                elapsed_ms=elapsed,
                completion_tokens=10,
                finish_reason="stop",
                model_check="match",
                prompt_tokens=25,
                cached_tokens=0,
            )
            for _ in range(6)
        ]
        groups.append({"runs": rows})
    return clean_report(dict(demo=False, warmups=1, max_tokens=50, series=groups, **settings))


class StabilityTests(unittest.TestCase):
    def test_cv_tails_and_missing_observations(self):
        self.assertIsNone(statistics_for([1, None, 3]))
        self.assertIsNone(statistics_for([]))
        self.assertEqual(statistics_for([0, 0]), {"median": 0})
        self.assertEqual(statistics_for([9]), {"median": 9})
        self.assertEqual(statistics_for([1, 2, 3]), {"median": 2, "cv_pct": 50})
        self.assertNotIn("median_ci95", statistics_for(list(range(5))))
        self.assertEqual(statistics_for([6, 3, 4, 5, 2, 1])["median_ci95"], [1, 6])
        self.assertNotIn("p95", statistics_for(list(range(19))))
        stats = statistics_for(list(range(20, 0, -1)))
        self.assertEqual(stats["p05"], 1)
        self.assertEqual(stats["p95"], 19)
        self.assertEqual(stats["median_ci95"], [6, 15])

    def test_confidence_coverage_for_entire_supported_range(self):
        for n in range(6, 51):
            lower, upper = statistics_for(list(range(n)))["median_ci95"]
            self.assertEqual(upper, n - 1 - lower)
            tail = sum(math.comb(n, k) for k in range(lower + 1))
            self.assertLessEqual(2 * tail / 2**n, 0.05)
            self.assertGreater(2 * (tail + math.comb(n, lower + 1)) / 2**n, 0.05)

    def test_rebuild_derived_data_and_ignore_spoofed_strings(self):
        private = "sensitive-canary"
        data = measured(100, 300)
        group = data["series"][1]
        group.update(statistics=private, aggregate=private, cache_state=private, label=private)
        group["runs"][0].update(
            finish_reason=private, model_check=private, ttft_ms=280, hit_output_cap=private
        )
        group["runs"][1]["cached_tokens"] = 20
        data["warnings"] = [private]
        clean = clean_report(data)
        self.assertIn("variable", clean["warnings"])
        self.assertIn("cache_differs", clean["warnings"])
        self.assertEqual(clean["series"][1]["cache_state"], "mixed")
        self.assertNotIn(private, str(clean) + storage._csv(clean) + report.render(clean))
        self.assertEqual(clean_report(clean), clean)

    def test_maximum_report_remains_reloadable(self):
        data = measured(*range(100, 108))
        for group in data["series"]:
            group["runs"] = (group["runs"] * 9)[:50]
            group["windows"] = [
                dict(
                    requests=1,
                    elapsed_ms=123.1,
                    samples=6,
                    gpu_pct=30,
                    cpu_pct=25,
                    cpu_watts=55,
                    gpu_watts=45,
                    vram_peak_mib=8192,
                )
                for _ in range(50)
            ]
        clean = clean_report(data)
        self.assertLess(len(json.dumps(clean, indent=2).encode()), storage._MAX_BYTES)
        for lang in ("zh", "en"):
            page = report.render(clean, lang)
            self.assertIn("H · 50", page)
            self.assertIn("P5", page)
            self.assertIn("tok/J", page)
            self.assertIn("GPU", page)


class HistoryTests(unittest.TestCase):
    def setUp(self):
        clean = tempfile.TemporaryDirectory()
        self.addCleanup(clean.cleanup)
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(clean.name)
        no_network = patch("socket.socket", side_effect=AssertionError)
        no_network.start()
        self.addCleanup(no_network.stop)

    def test_listing_series_order_and_static_charts(self):
        self.assertEqual(storage.recent_runs(), [])
        storage.save_report(measured(100, 200, 300, 400, 500, 600, 700, 800))
        storage.save_report(measured(120))
        entries = storage.recent_runs()
        self.assertEqual(len(entries), 9)
        self.assertEqual(entries[0]["reference"], "run-002:A")
        self.assertEqual(entries[-1]["reference"], "run-001:H")
        refs = [entry["reference"] for entry in entries[:8]]
        data = storage.history(refs)
        self.assertEqual(data["order"], "history")
        self.assertEqual("".join(g["label"] for g in data["series"]), LETTERS)
        self.assertEqual(data["series"][0]["statistics"]["elapsed_ms"]["median"], 120)
        self.assertEqual(data["series"][-1]["statistics"]["elapsed_ms"]["median"], 700)
        for lang in ("en", "zh"):
            folder = storage.save_report(data, lang, include_csv=True)
            self.assertTrue(folder.name.startswith("history-"))
            page = (folder / "report.html").read_text(encoding="utf-8")
            HTMLParser().feed(page)
            self.assertEqual(page.count("<polyline"), 3)
            self.assertIn("H · 06", page)
            for forbidden in (
                "<script",
                "<img",
                "href=",
                "src=",
                "url(",
                "@import",
                "http://",
                "https://",
                "run-001",
            ):
                self.assertNotIn(forbidden, page.lower())
            for path in folder.iterdir():
                self.assertNotIn("run-002", path.read_text(encoding="utf-8"))
        self.assertEqual(storage.recent_runs(limit=1), entries[:1])

    def test_private_prompts_must_be_confirmed_and_refs_cannot_repeat(self):
        storage.save_report(measured(120, 130, workload="custom"))
        storage.save_report(measured(135, workload="custom"))
        self.assertEqual(storage.compare("run-001:A", "run-001:B")["order"], "separate")
        for refs in (["run-001:A", "run-002"], ["run-002", "run-002:A"], ["run-001"], [], ["run-002"] * 9):
            with self.assertRaises(BenchError):
                storage.history(refs)
        self.assertEqual(storage.compare("run-001:B", "run-002", same_prompt=True)["workload"], "custom")
        self.assertIn("private", storage.history(["run-001:B", "run-002"], same_prompt=True)["warnings"])

    def test_settings_mismatch_and_cache_comparability(self):
        storage.save_report(measured(100, workload="long", input_tokens=2048))
        for options in (
            {"input_tokens": 512},
            {"no_cache_prompt": True},
            {"workload": "code"},
            {"backend": "ollama"},
            {"backend": "ollama", "num_ctx": 4096},
            {"warmups": 0},
        ):
            candidate = measured(200, workload="long", input_tokens=2048)
            candidate.update(options)
            if options.get("workload") == "code":
                candidate["input_tokens"] = None
            folder = storage.save_report(candidate)
            with self.assertRaises(BenchError):
                storage.compare("run-001", folder.name)
        other = measured(120, workload="long", input_tokens=2048, order="alternate")
        for row in other["series"][0]["runs"]:
            row["cached_tokens"] = 15
        other["series"][0]["sample_interval"] = 0.5
        folder = storage.save_report(other)
        flags = storage.compare("run-001", folder.name)["warnings"]
        self.assertTrue({"cache_differs", "orders", "sampling_differs"} <= set(flags))

    def test_legacy_and_invalid_files_are_distinguished(self):
        folder = Path("reports/run-001")
        folder.mkdir(parents=True)
        old = {
            "version": "0.2.0",
            "demo": False,
            "workload": "paper",
            "backend": "openai",
            "order": "grouped",
            "warmups": 1,
            "max_tokens": 50,
            "series": [
                {
                    "label": "A",
                    "runs": [
                        {"ttft_ms": 10, "elapsed_ms": 100, "completion_tokens": 12, "tokens_per_second": 120}
                    ],
                }
            ],
        }
        (folder / "metrics.json").write_text(json.dumps(old), encoding="utf-8")
        storage.save_report(measured(200))
        invalid = Path("reports/run-003")
        invalid.mkdir()
        (invalid / "metrics.json").write_bytes(b"bad")
        self.assertEqual(len(storage.recent_runs()), 2)
        data = storage.history(["run-001", "run-002"])
        self.assertIn("legacy", data["warnings"])
        self.assertIn("0.2.0", report.render(data))
        self.assertEqual(data["series"][0]["cache_state"], "unknown")
        row = data["series"][0]["runs"][0]
        self.assertEqual((row["finish_reason"], row["model_check"]), ("unknown", "unknown"))

    def test_history_cli_local_json_listing_and_new_report(self):
        for i in range(3):
            storage.save_report(measured(200 + i))
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(cli.main(["history", "--json"]), 0)
        self.assertEqual(len(json.loads(out.getvalue())), 3)
        with redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()):
            self.assertEqual(cli.main(["history", "run-001", "run-002", "run-003", "--save", "--json"]), 0)
        self.assertEqual(json.loads(out.getvalue())["order"], "history")
        self.assertTrue(Path("reports/history-001/report.html").exists())
