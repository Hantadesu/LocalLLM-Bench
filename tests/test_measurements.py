"""Termination, cache accounting, exact model selection and optional workloads."""

import csv
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from llmbench import cli, engine, report, storage
from llmbench.metrics import cache_state, clean_report
from llmbench.runner import Plan, list_token, select_exact
from llmbench.transport import BenchError
from llmbench.workloads import MAX_TEXT_BYTES, prompt_text, read_private_text
from tests.fixtures import DONE, TEXT, event, serve


def result(*rows, **settings):
    return clean_report(
        dict(demo=False, max_tokens=512, warmups=0, series=[{"runs": list(rows)}], **settings)
    )


class MeasurementTests(unittest.TestCase):
    def test_context_limit_below_client_cap_and_missing_count(self):
        for backend in ("ollama", "openai"):
            for count in (198, None):
                if backend == "openai":
                    reply = (
                        TEXT
                        + event(choices=[{"delta": {}, "finish_reason": "length"}])
                        + event(choices=[], usage={"completion_tokens": count})
                        + DONE
                    )
                else:
                    reply = (
                        json.dumps(
                            dict(message=dict(content="x"), done=True, done_reason="length", eval_count=count)
                        ).encode()
                        + b"\n"
                    )
                with self.subTest(backend=backend, count=count), serve((200, reply)) as (port, _):
                    row = engine.run_once("local", port, max_tokens=512, backend=backend)
                    data = result(row, backend=backend)
                    self.assertEqual(row["finish_reason"], "length")
                    self.assertEqual(data["series"][0]["length_count"], 1)
                    self.assertIn("length", data["warnings"])
                    self.assertNotIn("cap", data["warnings"])
                    self.assertIs(data["series"][0]["runs"][0]["hit_output_cap"], False if count else None)
                    self.assertIn("truncated", report.render(data))
                    self.assertIn("回答可能不完整", report.render(data, "zh"))
                    self.assertEqual(
                        next(csv.DictReader(io.StringIO(storage._csv(data))))["finish_reason"], "length"
                    )
                    with redirect_stdout(io.StringIO()) as out:
                        cli.summary(data, "zh")
                    self.assertIn("截断 1/1", out.getvalue())

    def test_explicit_stop_unknown_and_conflicting_reasons(self):
        stop = event(choices=[{"finish_reason": "stop"}])
        with serve(
            (200, TEXT + stop + DONE),
            (200, TEXT + DONE),
            (200, TEXT + stop + event(choices=[{"finish_reason": "length"}]) + DONE),
        ) as (port, _):
            self.assertEqual(engine.run_once("m", port)["finish_reason"], "stop")
            self.assertEqual(engine.run_once("m", port)["finish_reason"], "unknown")
            with self.assertRaises(BenchError):
                engine.run_once("m", port)

    def test_usage_and_llama_timing_counter_precedence(self):
        for details, timing, expected in [
            (57, 56, 57),
            (None, 57, 57),
            (0, 56, 0),
            (None, 0, 0),
            (None, None, None),
            (True, False, None),
            (59, 59, None),
            (-1, -1, None),
        ]:
            reply = (
                TEXT
                + event(
                    usage={"prompt_tokens": 58, "prompt_tokens_details": {"cached_tokens": details}},
                    timings={"cache_n": timing, "prompt_n": 1},
                )
                + DONE
            )
            with self.subTest(details=details), serve((200, reply)) as (port, requests):
                row = engine.run_once("m", port, no_cache_prompt=True)
                self.assertIs(requests[0][1]["cache_prompt"], False)
                self.assertEqual(row.get("cached_tokens"), expected)
                self.assertEqual(row["evaluated_prompt_tokens"], 1)
                data = result(row, no_cache_prompt=True)
                if expected is None:
                    self.assertIn("cache_unconfirmed", data["warnings"])
                elif expected:
                    self.assertIn("cache_ignored", data["warnings"])
                else:
                    self.assertNotIn("cache_ignored", data["warnings"])

    def test_equal_input_count_with_unequal_cache_depths(self):
        first = dict(ttft_ms=1, elapsed_ms=10, prompt_tokens=58, cached_tokens=57)
        other = dict(first, cached_tokens=4)
        data = result(first, other)
        self.assertEqual(data["series"][0]["cache_state"], "hit")
        self.assertIn("cache_differs", data["warnings"])
        self.assertNotIn("cache_differs", result(first, first)["warnings"])

    def test_cache_status_and_nondefault_payload(self):
        for values, state in [
            ([None, None], "unknown"),
            ([1, None], "partial"),
            ([2, 4], "hit"),
            ([1, 0], "mixed"),
            ([0, 0], "miss"),
        ]:
            self.assertEqual(cache_state([{"cached_tokens": v} for v in values]), state)
        native = b'{"done":true,"message":{"content":"x"},"done_reason":"stop","prompt_eval_count":512}\n'
        with serve((200, native), (200, TEXT + DONE)) as (port, requests):
            row = engine.run_once(
                "m", port, backend="ollama", num_ctx=2048, workload="long", input_tokens=512
            )
            self.assertNotIn("cached_tokens", row)
            self.assertEqual(requests[0][1]["options"]["num_ctx"], 2048)
            self.assertIn("maple", requests[0][1]["messages"][0]["content"])
            engine.run_once("m", port)
            self.assertNotIn("cache_prompt", requests[-1][1])
            self.assertNotIn("num_ctx", requests[-1][1])

    def test_model_verification_tracks_every_event_and_redacts_aliases(self):
        for events, expected in [([], "unknown"), (["m"], "match"), (["m", "other-name", "m"], "different")]:
            reply = TEXT + b"".join(event(model=x) for x in events) + DONE
            with self.subTest(events=events), serve((200, reply)) as (port, _):
                row = engine.run_once("m", port)
                self.assertEqual(row["model_check"], expected)
                self.assertNotIn("other-name", str(row))
                self.assertEqual("model" in result(row)["warnings"], expected == "different")
                if expected == "match":
                    self.assertEqual(engine.run_once("m", port, strict_model=True)["model_check"], "match")
                else:
                    with self.assertRaises(BenchError) as error:
                        engine.run_once("m", port, strict_model=True)
                    self.assertNotIn("other-name", str(error.exception))

    def test_long_target_invalid_combinations(self):
        self.assertGreater(len(prompt_text("long").split()), 4000)
        self.assertGreater(len(prompt_text("long", 131072).split()), 131000)
        for settings in [
            dict(workload="long", input_tokens=255),
            dict(workload="long", input_tokens=131073),
            dict(input_tokens=1024),
            dict(num_ctx=1024),
            dict(backend="ollama", num_ctx=12),
            dict(backend="ollama", no_cache_prompt=True),
            dict(workload="custom"),
            dict(workload="custom", custom_prompt=" "),
            dict(custom_prompt="testing"),
            dict(workload="custom", custom_prompt="文" * MAX_TEXT_BYTES),
            dict(workload="custom", custom_prompt="a\0"),
            dict(monitor=1),
            dict(strict_model=1),
            dict(sample_interval=0.1),
            dict(monitor=True, sample_interval=float("nan")),
        ]:
            with self.assertRaises(BenchError):
                Plan(**settings)
        data = result(dict(ttft_ms=1, elapsed_ms=2, prompt_tokens=800), workload="long", input_tokens=1024)
        self.assertIn("input_short", data["warnings"])
        self.assertNotIn("SECRET", repr(Plan(workload="custom", custom_prompt="SECRET")))


class PrivateInputTests(unittest.TestCase):
    def setUp(self):
        clean = tempfile.TemporaryDirectory()
        self.addCleanup(clean.cleanup)
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(clean.name)

    def invoke(self, *args, status=0):
        with redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()) as err:
            self.assertEqual(cli.main(args), status, err.getvalue())
        return out.getvalue(), err.getvalue()

    def test_list_change_rejected_before_generation(self):
        ids = ["private-a", "private-b"]
        with (
            patch("llmbench.engine.list_models", side_effect=[ids, ids[::-1]]),
            patch("llmbench.engine.run_once") as call,
        ):
            out, _ = self.invoke("models", "--show-ids")
            pin = out.strip().split()[-1]
            self.assertEqual(pin, list_token(ids, "openai", 1234))
            self.assertNotEqual(pin, list_token(ids, "openai", 2345))
            self.assertNotEqual(pin, list_token(ids, "ollama", 1234))
            out, err = self.invoke("run", "--models", "1", "--expect-list", pin, "--save", status=1)
            call.assert_not_called()
            self.assertNotIn("private", out + err)
            self.assertIn("changed", err)
        self.assertFalse(Path("reports").exists())

    def test_exact_lookup_errors_and_private_terminal_single_snapshot(self):
        ids = ["private-a", "private-b"]
        self.assertEqual(select_exact(ids, "private-b\r\nprivate-a\n"), [2, 1])
        for bad in ("", "private", "private-a\nprivate-a", "private-a\n\nprivate-b"):
            with self.assertRaises(BenchError):
                select_exact(ids, bad)
        with (
            patch("llmbench.engine.list_models", return_value=ids) as listing,
            patch("llmbench.runner.Plan.measure", return_value=None) as measure,
            patch("sys.stdin.isatty", return_value=True),
            patch("builtins.input", return_value="2 1"),
            patch.object(cli, "_list") as reveal,
        ):
            with redirect_stdout(io.StringIO()) as out, patch.object(out, "isatty", return_value=True):
                self.assertEqual(cli.main(["run", "--pick"]), 0)
            self.assertEqual(listing.call_count, 1)
            self.assertTrue(reveal.call_args.args[1])
            self.assertEqual(measure.call_args.args[:2], (ids, [2, 1]))
        with patch("llmbench.engine.list_models") as query:
            self.invoke("run", "--pick", "--json", status=1)
            self.invoke("run", "--pick", status=1)
            self.invoke("run", "--model-file", "secrets", "--expect-list", "ignored", status=1)
            query.assert_not_called()

    def test_private_workload_and_models_are_absent_from_all_exports(self):
        marker = "PRIVATE_fixture_123"
        ids = [marker + "-first", marker + "-second", marker + "-third"]
        model_file = Path(marker + "-models.txt")
        task_file = Path(marker + "-task.txt")
        model_file.write_text("\n".join(ids) + "\n", encoding="utf-8-sig")
        task_file.write_text("写一首诗 " + marker, encoding="utf-8-sig")
        listing = json.dumps({"data": [{"id": x} for x in reversed(ids)]}).encode()
        replies = [(200, TEXT + event(model=x, usage={"completion_tokens": 8}) + DONE) for x in ids]
        with serve((200, listing), *replies) as (port, requests):
            out, err = self.invoke(
                "run",
                "--model-file",
                str(model_file),
                "--prompt-file",
                str(task_file),
                "--port",
                str(port),
                "--runs",
                "1",
                "--warmups",
                "0",
                "--strict-model",
                "--monitor",
                "--sample-interval",
                "0.1",
                "--save",
                "--json",
                "--csv",
            )
        self.assertEqual([x[1]["model"] for x in requests[1:]], ids)
        self.assertTrue(all(x[1]["messages"][0]["content"] == "写一首诗 " + marker for x in requests[1:]))
        self.assertEqual(json.loads(out)["workload"], "custom")
        self.assertEqual(json.loads(out), clean_report(json.loads(out)))
        self.assertEqual([g["label"] for g in json.loads(out)["series"]], ["A", "B", "C"])
        files = list(Path("reports/run-001").iterdir())
        self.assertEqual(len(files), 3)
        for private in (
            marker,
            "写一首诗",
            str(Path.cwd()),
            "synthetic-output",
            list_token(ids, "openai", port),
        ):
            self.assertNotIn(private, out + err + "".join(x.read_text(encoding="utf-8") for x in files))

    def test_reject_bad_inputs_without_echoing_paths(self):
        path = Path("PRIVATE_marker.txt")
        with patch("llmbench.engine.list_models") as query:
            for content in [b"", b"\xff", b"\0a", b" " * 10, b"a" * (MAX_TEXT_BYTES + 1)]:
                path.write_bytes(content)
                out, err = self.invoke("run", "--models", "1", "--prompt-file", str(path), status=1)
                self.assertNotIn("PRIVATE_marker", out + err)
            for invalid in [".", "missing"]:
                with self.assertRaises(BenchError):
                    read_private_text(invalid)
            if os.name == "posix":
                path.write_text("valid", encoding="utf-8")
                Path("link").symlink_to(path)
                os.mkfifo("pipe")
                for invalid in ["link", "pipe"]:
                    with self.assertRaises(BenchError):
                        read_private_text(invalid)
            query.assert_not_called()
