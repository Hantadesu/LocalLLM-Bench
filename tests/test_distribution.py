"""Build the portable app in memory and run it outside the checkout."""

import io
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from tools.build_zipapp import PACKAGE_FILES, build


class DistributionTests(unittest.TestCase):
    def test_application_archive_is_reproducible_and_minimal(self):
        raw = build()
        self.assertEqual(raw, build())
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            self.assertEqual(
                set(archive.namelist()),
                {
                    "__main__.py",
                    "LICENSE",
                    *(f"llmbench/{name}" for name in PACKAGE_FILES),
                },
            )
            self.assertIsNone(archive.testzip())
            for entry in archive.infolist():
                self.assertEqual(entry.date_time, (1980, 1, 1, 0, 0, 0))
                self.assertNotIn(str(Path.cwd()).encode(), archive.read(entry.filename))

    def test_single_file_offline_cli_and_report(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)
            application = path / "local demo.pyz"
            application.write_bytes(build())
            cmd = [
                sys.executable,
                "-I",
                "-S",
                "-B",
                str(application),
                "demo",
                "--lang",
                "zh",
                "--save",
                "--json",
            ]
            result = subprocess.run(cmd, check=True, capture_output=True, cwd=path, timeout=30)
            data = json.loads(result.stdout)
            self.assertIs(data["demo"], True)
            folder = path / "reports" / "demo-001"
            self.assertEqual(data, json.loads((folder / "metrics.json").read_bytes()))
            page = (folder / "report.html").read_text(encoding="utf-8")
            self.assertIn("模拟数据", page)
            self.assertIn("@media print", page)
            self.assertNotIn(temp, page)
            self.assertNotIn(temp.encode(), result.stderr)
