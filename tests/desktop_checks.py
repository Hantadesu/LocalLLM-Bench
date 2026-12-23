"""Opt-in Tk checks. Run with unittest discovery using -p desktop_checks.py."""

import json
import os
import tempfile
import time
import tkinter as tk
import unittest
from pathlib import Path
from unittest.mock import patch

from llmbench.desktop import FONT_HELP, App
from llmbench.workloads import WORKLOADS
from tests.fixtures import DONE, TEXT, event, serve, trickle

LIST = b'{"data":[{"id":"private-left"},{"id":"private-right"}]}'
REPLY = TEXT + event(usage={"completion_tokens": 10}) + DONE


class DesktopTests(unittest.TestCase):
    def setUp(self):
        clean = tempfile.TemporaryDirectory()
        self.addCleanup(clean.cleanup)
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(clean.name)
        self.root = tk.Tk()
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        with patch("llmbench.desktop._can_display_chinese", return_value=True):
            self.app = App(self.root, "zh")
        self.errors = []
        self.root.report_callback_exception = lambda *args: self.errors.append(args[0].__name__)

    def finish(self):
        end = time.monotonic() + 5
        while self.app.cancel and time.monotonic() < end:
            self.root.update()
            time.sleep(0.005)
        self.assertFalse(self.errors)
        self.assertIsNone(self.app.cancel)

    def test_offline_start_exclusive_save_switch_and_manual_memory(self):
        app = self.app
        with (
            patch("socket.socket", side_effect=AssertionError),
            patch("llmbench.hardware.detect", side_effect=AssertionError),
        ):
            self.assertTrue(app.data["demo"])
            self.assertFalse(Path("reports").exists())
            app._switch()
            self.assertEqual(app.lang, "en")
            app.csv.set(True)
            app._save()
            self.assertTrue(Path("reports/demo-001/metrics.csv").exists())
            app._navigate("memory")
            app.fields["context"].set("")
            app._estimate()
            self.assertIn("Manual", app.status["text"])
            app.fields["bits"].set("private")
            app._estimate()
            self.assertIn("numeric", app.status["text"])
            self.assertNotIn("private", app.status["text"])
            self.assertFalse(self.errors)

    def test_ids_reveal_selection_anonymous_run_compare_and_resume(self):
        app = self.app
        with serve((200, LIST), (200, REPLY)) as (port, requests):
            app.port.set(port)
            app._list()
            self.finish()
            self.assertEqual(app.progress["value"], 0)
            self.assertEqual(app.a.get(), "1")
            app.b.current(2)
            app.reveal.set(True)
            app._choices()
            self.assertIn("private-right", app.b.get())
            app._run()
            self.assertFalse(app.reveal.get())
            self.finish()
        self.assertEqual(len(requests), 9)
        self.assertEqual(app.progress["value"], 1)
        self.assertFalse(app.data["demo"])
        self.assertEqual(app.b.get(), "2")
        self.assertNotIn("private", json.dumps(app.data))
        app._demo()
        self.assertTrue(app.data["demo"])
        app._demo()
        self.assertFalse(app.data["demo"])
        app._save()
        app._navigate("compare")
        app.fields["left"].set("run-001:B")
        app.fields["right"].set("run-001:A")
        app._compare()
        self.assertEqual(app.data["order"], "separate")
        app._save()
        self.assertTrue(Path("reports/compare-001/report.html").is_file())
        self.assertFalse(self.errors)

    def test_changing_endpoint_forgets_ids(self):
        app = self.app
        app.ids = ["private"]
        app.reveal.set(True)
        app._choices()
        app._set_backend("ollama")
        self.assertEqual(app.port.get(), "11434")
        self.assertFalse(app.ids)
        self.assertFalse(app.reveal.get())
        self.assertTrue(app.start.instate(["disabled"]))
        self.assertNotIn("private", app.a.get())
        self.assertFalse(self.errors)

    def test_cancel_keeps_previous_results_and_never_saves(self):
        app = self.app
        with trickle() as (port, started):
            app.port.set(port)
            app.ids = ["fixture"]
            app._choices()
            app._run()
            self.assertTrue(started.wait(2))
            app._stop()
            self.finish()
        self.assertTrue(app.data["demo"])
        self.assertIn("停止", app.status["text"])
        self.assertTrue(app.start.instate(["!disabled"]))
        self.assertFalse(Path("reports").exists())

    def test_failed_connection_and_explicit_probe(self):
        app = self.app
        with serve((500, b"private")) as (port, _):
            app.port.set(port)
            app._list()
            self.finish()
        self.assertTrue(app.start.instate(["disabled"]))
        self.assertNotIn("private", app.status["text"])
        app._navigate("memory")
        app._start(lambda _: {"unified": True, "ram_gib": 16, "vram_gib": []}, 1)
        self.finish()
        self.assertIn("16.00 GiB", app.status["text"])

    def test_language_switch_preserves_plan_and_masks_private_ids(self):
        app = self.app
        app.ids = ["private-one", "private-two", "private-three"]
        app._choices()
        app.a.current(1)
        app.b.current(1)
        app.workload.current(WORKLOADS.index("long"))
        app.order.current(1)
        app.reveal.set(True)
        app._choices()
        dialog = app._advanced()
        app.fields["input_tokens"].set("8192")
        app.fields["extra"].set("3")
        app.options["monitor"].set(True)
        dialog.destroy()
        app._switch()
        self.assertEqual(app.a.get(), "2")
        self.assertEqual(app.b.get(), "1")
        self.assertFalse(app.reveal.get())
        self.assertEqual(app.order.current(), 1)
        self.assertEqual(app.workload.current(), WORKLOADS.index("long"))
        app._navigate("memory")
        app._navigate("run")
        self.assertEqual(app.order.current(), 1)
        self.assertEqual(app.fields["input_tokens"].get(), "8192")
        self.assertEqual(app.fields["extra"].get(), "3")
        self.assertTrue(app.options["monitor"].get())
        app.port.set("5678")
        self.assertFalse(app.ids)
        self.assertFalse(app.fields["extra"].get())

    def test_unavailable_chinese_glyphs_keep_ui_readable(self):
        with patch("llmbench.desktop._can_display_chinese", return_value=False):
            fallback = App(self.root, "zh")
        self.assertEqual(fallback.lang, "en")
        self.assertEqual(fallback.status["text"], FONT_HELP)
        fallback._switch()
        self.assertEqual(fallback.lang, "en")

    def test_three_models_concurrency_monitor_and_history_dialog(self):
        app = self.app
        listing = json.dumps({"data": [{"id": f"private-{i}"} for i in range(3)]}).encode()
        response = (
            TEXT
            + event(choices=[{"finish_reason": "length"}])
            + event(
                usage={
                    "completion_tokens": 12,
                    "prompt_tokens": 520,
                    "prompt_tokens_details": {"cached_tokens": 519},
                }
            )
            + DONE
        )
        with serve((200, listing), (200, response)) as (port, requests):
            app.port.set(port)
            app._list()
            self.finish()
            app.b.current(2)
            app.fields["extra"].set("3")
            app.fields["concurrency"].set("2")
            app.fields["input_tokens"].set("512")
            app.options["no_cache_prompt"].set(True)
            app.options["monitor"].set(True)
            app.workload.current(WORKLOADS.index("long"))
            app._run()
            self.finish()
        self.assertEqual(len(requests), 13)
        self.assertTrue(all(x[1]["cache_prompt"] is False for x in requests[1:]))
        self.assertEqual(app.data["concurrency"], 2)
        self.assertEqual(len(app.data["series"]), 3)
        self.assertIn("cache_ignored", app.data["warnings"])
        self.assertIn("截断", app.status["text"])
        dlg, text = app._details()
        content = text.get("1.0", "end")
        self.assertIn("截断 3/3", content)
        self.assertIn("520", content)
        self.assertIn("519", content)
        self.assertNotIn("private-", content)
        dlg.destroy()
        app._save()
        app._navigate("compare")
        dlg, listing = app._browse()
        self.assertEqual(listing.size(), 3)
        dlg.destroy()
        for key, label in (("left", "A"), ("right", "B"), ("later", "C")):
            app.fields[key].set("run-001:" + label)
        app._compare(True)
        self.assertEqual(app.data["order"], "history")
        app._draw_trend([[100, 300, 10, 5], [90, 250, 10, 6], [110, 200, 10, 7]], 390)
        self.assertEqual(len(app.trend.find_withtag("series")), 3)
        app._draw_trend([[100, 300, 10, None], [90, 250, 10, 6]], 390)
        self.assertEqual(len(app.trend.find_withtag("series")), 2)
        app._save()
        page = Path("reports/history-001/report.html").read_text(encoding="utf-8")
        self.assertIn("<polyline", page)
        self.assertNotIn("private-", page)
        self.assertFalse(self.errors)

    def test_private_file_must_be_chosen_for_each_run(self):
        app = self.app
        path = Path("hidden-file")
        path.write_text("hidden-content", encoding="utf-8")
        app.workload.current(WORKLOADS.index("custom"))
        with (
            serve((200, LIST), (200, REPLY)) as (port, requests),
            patch("llmbench.desktop.filedialog.askopenfilename", side_effect=[str(path), ""]) as dialog,
        ):
            app.port.set(port)
            app._list()
            self.finish()
            app._run()
            self.finish()
            app._run()
            self.assertIsNone(app.cancel)
            self.assertEqual(dialog.call_count, 2)
            self.assertEqual(len(requests), 5)
        self.assertEqual(requests[1][1]["messages"][0]["content"], "hidden-content")
        self.assertNotIn("hidden-", str(app.data) + app.status["text"])
