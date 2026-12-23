"""Opt-in Tk checks. Run with unittest discovery using -p desktop_checks.py."""

import json
import os
import tempfile
import time
import tkinter as tk
import unittest
from pathlib import Path
from unittest.mock import patch

from llmbench.desktop import App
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
