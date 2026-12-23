import ctypes
import os
import subprocess
import unittest
from unittest.mock import patch

from llmbench import hardware as hw


class HardwareTests(unittest.TestCase):
    def test_billions_to_gib(self):
        self.assertEqual(hw.weights_gib(8, 4), 4_000_000_000 / 1024**3)
        self.assertAlmostEqual(hw.weights_gib(1.5, 4.5), 843_750_000 / 1024**3)

    def test_invalid_inputs(self):
        for value in (0, -3, float("inf"), float("nan"), True, "4", None, 10**400):
            with self.assertRaises(ValueError):
                hw.weights_gib(value, 4)
            with self.assertRaises(ValueError):
                hw.weights_gib(7, value)
        with self.assertRaises(ValueError):
            hw.weights_gib(1e300, 1e200)

    @patch.object(hw.sys, "platform", "linux")
    @patch.object(hw.os, "sysconf", create=True, side_effect=[2**23, 4096])
    @patch.object(hw, "_query", return_value=[12288, 6144])
    def test_separate_cards(self, query, _):
        self.assertEqual(hw.detect(), {"ram_gib": 32, "vram_gib": [12, 6], "unified": False})
        query.assert_called_once_with(
            "/usr/bin/nvidia-smi", "--query-gpu=memory.total", "--format=csv,noheader,nounits"
        )

    @patch.object(hw.sys, "platform", "linux")
    @patch.object(hw.os, "sysconf", create=True, side_effect=OSError)
    @patch.object(hw, "_query", side_effect=[[], [8192]])
    def test_wsl_fallback(self, query, _):
        self.assertEqual(hw.detect(), {"ram_gib": None, "vram_gib": [8], "unified": False})
        self.assertEqual(query.call_args.args[0], "/usr/lib/wsl/lib/nvidia-smi")

    @patch.object(hw.sys, "platform", "darwin")
    def test_unified_memory_counted_once(self):
        for arm, translated in [(1, 0), (0, 1), (0, 0)]:
            with patch.object(hw, "_mac_value", side_effect=[24 * 1024**3, arm, translated]):
                self.assertEqual(
                    hw.detect(), {"ram_gib": 24, "vram_gib": [], "unified": bool(arm or translated)}
                )

    @patch.object(hw.sys, "platform", "win32")
    @patch.object(ctypes, "WinDLL", create=True)
    @patch.object(hw, "_query", return_value=[12288])
    def test_windows_system_probes(self, query, load):
        def memory_status(pointer):
            self.assertEqual(pointer._obj.length, 64)
            pointer._obj.physical = 32 * 1024**3
            return 1

        def system_directory(buffer, length):
            buffer.value = "System32"
            return len(buffer.value)

        load.return_value.GlobalMemoryStatusEx.side_effect = memory_status
        load.return_value.GetSystemDirectoryW.side_effect = system_directory
        self.assertEqual(hw.detect(), {"ram_gib": 32, "vram_gib": [12], "unified": False})
        load.assert_called_once_with("kernel32.dll", winmode=0x800)
        self.assertEqual(query.call_args.args[0], os.path.join("System32", "nvidia-smi.exe"))

    @patch.object(hw.sys, "platform", "win32")
    @patch.object(hw, "_windows", side_effect=OSError)
    def test_unknown_capacity(self, _):
        self.assertEqual(hw.detect(), {"ram_gib": None, "vram_gib": [], "unified": False})

    @patch.object(hw.subprocess, "run")
    def test_numeric_only_and_no_relative_lookup(self, run):
        self.assertEqual(hw._query("nvidia-smi"), [])
        run.assert_not_called()
        command = os.path.abspath("example")
        run.return_value.stdout = b" 8192 \r\nN/A\n0\n-1\n123 name\n10240\n"
        self.assertEqual(hw._query(command), [8192, 10240])
        options = run.call_args.kwargs
        self.assertFalse(options.get("shell"))
        self.assertEqual(options["cwd"], os.path.dirname(command))
        self.assertEqual(options["stderr"], subprocess.DEVNULL)
        self.assertNotIn("HOME", options["env"])
        self.assertGreater(options["timeout"], 0)

    @patch.object(hw.subprocess, "run")
    def test_probe_errors(self, run):
        errors = (OSError(), subprocess.TimeoutExpired("tool", 3), subprocess.CalledProcessError(1, "tool"))
        for error in errors:
            run.side_effect = error
            self.assertEqual(hw._query(os.path.abspath("example")), [])


if __name__ == "__main__":
    unittest.main()
