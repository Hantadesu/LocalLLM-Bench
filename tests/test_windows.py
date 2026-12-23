"""The Windows builder only parses its pinned dependency and ships installed files."""

import io
import unittest
import zipfile
from unittest.mock import patch

from tools import build_windows as win
from tools.check_windows import inspect_bundle


class PackagingTests(unittest.TestCase):
    def test_explicit_download_and_hash_check_before_parsing(self):
        with (
            patch("tarfile.open", side_effect=AssertionError),
            patch("urllib.request.urlopen", side_effect=AssertionError),
        ):
            with self.assertRaises(ValueError):
                win.build_windows(b"invalid")
            with patch.object(win, "SIZE", 7), self.assertRaises(ValueError):
                win.build_windows(b"invalid")

    def test_select_runtime_not_build_or_user_files(self):
        for name in ("../bad", "/tmp/test", r"python\other", "python/install/C:/x", "python/./oops"):
            with self.assertRaises(ValueError):
                win.runtime_path(name)
        for name in (
            "Lib/site-packages/pkg.py",
            "Lib/__pycache__/x.pyc",
            "Lib/test/test_something.py",
            "Lib/ensurepip/__init__.py",
            "DLLs/_testcapi.pyd",
            "Scripts/pip.exe",
            "python.pdb",
            "unrelated",
        ):
            self.assertIsNone(win.runtime_path("python/install/" + name))
        for name in win.REQUIRED:
            source = (
                name if name.startswith("python/licenses/") else name.replace("python/", "python/install/", 1)
            )
            self.assertEqual(win.runtime_path(source), name)

    def test_archive_structure_and_reproducibility(self):
        with patch.object(
            win, "_members", side_effect=lambda raw: ((name, b"test") for name in sorted(win.REQUIRED))
        ):
            data = win.build_windows(b"fixture")
            self.assertEqual(data, win.build_windows(b"fixture"))
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            inspect_bundle(archive)
            launcher = archive.read(win.FOLDER + "/Start-Windows-ZH.cmd")
            self.assertIn(b"gui --lang zh", launcher)
            self.assertIn(b"-I -S -B", launcher)
            self.assertIn(b"\r\n", launcher)
            self.assertNotIn(b"pip install", launcher)
