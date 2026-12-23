"""Verify every export path with synthetic privacy canaries."""

import csv
import json
import os
import stat
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from llmbench import storage
from llmbench.metrics import METRICS, clean_report
from llmbench.runner import synthetic
from llmbench.transport import BenchError


def measured():
    return clean_report(dict(synthetic(), demo=False, backend="openai"))


class StorageTests(unittest.TestCase):
    def setUp(self):
        clean = tempfile.TemporaryDirectory()
        self.addCleanup(clean.cleanup)
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(clean.name)

    def test_only_allowlisted_data_reaches_any_export(self):
        sentinel = "=PRIVATE_EXAMPLE()"
        raw = measured()
        raw.update(version=sentinel, path=sentinel, hardware=sentinel, hostname=sentinel)
        for group in raw["series"]:
            group.update(label=sentinel, model=sentinel)
            for row in group["runs"]:
                row.update(prompt=sentinel, tokens_per_second=sentinel, response=sentinel)
        folder = storage.save_report(raw, "zh", include_csv=True)
        for file in folder.iterdir():
            content = file.read_text(encoding="utf-8")
            self.assertNotIn(sentinel, content)
            self.assertNotIn(str(Path.cwd()), content)
        self.assertEqual(json.loads((folder / "metrics.json").read_bytes()), measured())
        with (folder / "metrics.csv").open(encoding="utf-8", newline="") as file:
            csv_rows = list(csv.reader(file))
        self.assertEqual(csv_rows[0][:6], ["series", "run", *METRICS])
        self.assertEqual(csv_rows[1][csv_rows[0].index("demo")], "False")
        self.assertEqual(csv_rows[1][:5], ["A", "1", "305", "4400", "128"])
        self.assertEqual(len(csv_rows), 7)

    def test_csv_retains_synthetic_provenance(self):
        path = storage.save_report(synthetic(), include_csv=True) / "metrics.csv"
        with path.open(encoding="utf-8", newline="") as stream:
            for row in csv.DictReader(stream):
                self.assertEqual(row["demo"], "True")
                self.assertEqual(row["backend"], "demo")
                self.assertEqual(row["max_tokens"], "128")

    def test_invalid_export_fails_before_writing(self):
        for key, value in [
            ("backend", "elsewhere"),
            ("order", "unknown"),
            ("workload", "unknown-task"),
            ("warmups", False),
            ("max_tokens", float("inf")),
            ("series", []),
            ("demo", 1),
        ]:
            data = measured()
            data[key] = value
            with self.subTest(key=key), self.assertRaises(BenchError):
                storage.save_report(data)
        for key, value in [
            ("ttft_ms", True),
            ("elapsed_ms", 0),
            ("ttft_ms", 5000),
            ("ttft_ms", float("nan")),
            ("completion_tokens", 0.1),
        ]:
            data = measured()
            data["series"][0]["runs"][0][key] = value
            with self.subTest(key=key), self.assertRaises(BenchError):
                storage.save_report(data)
        self.assertFalse(Path("reports").exists())

    @unittest.skipUnless(os.name == "posix", "POSIX permissions")
    def test_permissions_even_with_permissive_umask(self):
        previous = os.umask(0)
        try:
            folder = storage.save_report(synthetic(), include_csv=True)
        finally:
            os.umask(previous)
        for path in (folder.parent, folder, *folder.iterdir()):
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o700 if path.is_dir() else 0o600)

    def test_no_partial_output_or_old_file_damage_on_failure(self):
        first = storage.save_report(synthetic())
        old = (first / "metrics.json").read_bytes()
        original = os.open

        def fail_json(path, *args, **kwargs):
            if Path(path).name == "metrics.json":
                raise OSError("fixture disk full")
            return original(path, *args, **kwargs)

        with patch("os.open", side_effect=fail_json), self.assertRaises(OSError):
            storage.save_report(synthetic(), include_csv=True)
        self.assertEqual((first / "metrics.json").read_bytes(), old)
        self.assertEqual(list(Path("reports").iterdir()), [first])
        self.assertEqual(storage.save_report(synthetic()).name, "demo-002")

    def test_exclusive_concurrent_saves(self):
        with ThreadPoolExecutor(max_workers=4) as executor:
            paths = list(executor.map(storage.save_report, [synthetic() for _ in range(10)]))
        self.assertEqual(len(set(paths)), 10)
        for folder in paths:
            self.assertEqual(json.loads((folder / "metrics.json").read_bytes()), synthetic())
            self.assertTrue((folder / "report.html").is_file())
            self.assertFalse((folder / "metrics.csv").exists())

    @unittest.skipUnless(os.name == "posix", "POSIX symbolic links")
    def test_linked_reports_and_imports_refused(self):
        other = Path("other")
        other.mkdir()
        root = Path("reports")
        root.symlink_to(other, target_is_directory=True)
        with self.assertRaises(BenchError):
            storage.save_report(measured())
        self.assertFalse(list(other.iterdir()))
        root.unlink()
        source = storage.save_report(measured())
        (root / "run-002").symlink_to(source.resolve(), target_is_directory=True)
        self.assertEqual(storage.save_report(measured()).name, "run-003")
        with self.assertRaises(BenchError):
            storage.compare("run-001:A", "run-002:B")
        path = root / "run-004"
        path.mkdir()
        (path / "metrics.json").symlink_to((source / "metrics.json").resolve())
        with self.assertRaises(BenchError):
            storage.compare("run-001:A", "run-004:B")

    def test_reparse_point_guard(self):
        with patch.object(Path, "lstat") as info, self.assertRaises(BenchError):
            info.return_value.st_mode = stat.S_IFDIR
            info.return_value.st_file_attributes = stat.FILE_ATTRIBUTE_REPARSE_POINT
            storage._reject_link(Path("reports"))

    def test_offline_comparison_is_new_and_anonymous(self):
        first = measured()
        second = measured()
        second["series"] = second["series"][:1]
        source = storage.save_report(first)
        storage.save_report(second)
        path = source / "metrics.json"
        path.write_text(json.dumps(dict(first, source="fixture-private")), encoding="utf-8")
        with (
            patch("socket.socket", side_effect=AssertionError),
            patch("llmbench.hardware.detect", side_effect=AssertionError),
        ):
            result = storage.compare("run-001:B", "run-002")
        self.assertEqual(result["order"], "separate")
        self.assertEqual(result["series"][0]["runs"], first["series"][1]["runs"])
        self.assertEqual([g["label"] for g in result["series"]], ["A", "B"])
        folder = storage.save_report(result)
        self.assertEqual(folder.name, "compare-001")
        for file in folder.iterdir():
            text = file.read_text(encoding="utf-8")
            for marker in ("run-001", "run-002", "fixture-private"):
                self.assertNotIn(marker, text)
        self.assertIn("fixture-private", path.read_text(encoding="utf-8"))

    def test_refuse_arbitrary_files_mismatches_and_oversized_input(self):
        storage.save_report(measured())
        right = storage.save_report(dict(measured(), max_tokens=1024))
        for ref in (
            "../run-001",
            "run-001/metrics.json",
            "demo-001",
            "run-001",
            "run-001:A",
            "run-001:C",
            "run-002:B",
            "run-404",
            "run-001:A\n",
            "run-001:A/../B",
        ):
            with self.subTest(ref=ref), self.assertRaises(BenchError):
                storage.compare("run-001:A", ref)
        for content in (
            b"[]",
            b"invalid",
            b"\xff",
            b" " * (1024 * 1024 + 1),
            json.dumps(synthetic()).encode(),
        ):
            (right / "metrics.json").write_bytes(content)
            with self.assertRaises(BenchError):
                storage.compare("run-001:A", "run-002:B")

    def test_report_idempotence_and_missing_rate(self):
        data = measured()
        data["series"][0]["runs"][0].update(completion_tokens=None, tokens_per_second=123)
        clean = clean_report(data)
        self.assertIsNone(clean["series"][0]["runs"][0]["tokens_per_second"])
        self.assertEqual(clean_report(clean), clean)
