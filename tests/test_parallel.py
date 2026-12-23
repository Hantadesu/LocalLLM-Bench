"""Concurrent requests, cancellation, sampling and independent arithmetic checks."""

import math
import os
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from llmbench import insights, monitor
from llmbench.metrics import aggregate, clean_report
from llmbench.monitor import Sampler, Snapshot, summarize
from llmbench.runner import Plan
from llmbench.transport import BenchError, Cancellation
from tests.fixtures import DONE, TEXT, event, serve


@contextmanager
def parallel_server(width, hang=False, reject=False):
    """No response is allowed until every client in a wave has connected."""
    barrier = threading.Barrier(width, timeout=5)
    active = threading.Event()
    release = threading.Event()
    arrivals = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            arrivals.append(1)
            try:
                index = barrier.wait()
            except threading.BrokenBarrierError:
                return
            active.set()
            if reject and index == 0:
                self.send_response(503)
                self.end_headers()
                return
            self.send_response(200)
            self.end_headers()
            if hang:
                release.wait(5)
                return
            self.wfile.write(TEXT + event(usage={"completion_tokens": 12}) + DONE)

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        worker = threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True)
        worker.start()
        try:
            yield server.server_port, active, arrivals
        finally:
            release.set()
            barrier.abort()
            server.shutdown()
            worker.join(3)


class ParallelTests(unittest.TestCase):
    def test_interrupted_or_delayed_reads_without_socket_shutdown(self):
        # Model a Windows socket wait which is not woken up by shutdown.
        with (
            patch("llmbench.transport._POLL_IO", True),
            patch("llmbench.transport._shutdown"),
            parallel_server(2, hang=True) as (port, active, _),
            ThreadPoolExecutor(max_workers=1) as pool,
        ):
            token = Cancellation()
            plan = Plan(port=port, runs=2, concurrency=2, warmups=0, timeout=15)
            future = pool.submit(plan.measure, ["m"], [1], cancel=token)
            self.assertTrue(active.wait(3))
            time.sleep(0.25)
            self.assertFalse(future.done())
            token.stop()
            with self.assertRaisesRegex(BenchError, "Stopped"):
                future.result(timeout=3)
        with (
            patch("llmbench.transport._POLL_IO", True),
            patch("llmbench.transport._shutdown"),
            parallel_server(1, hang=True) as (port, _, _),
        ):
            with self.assertRaisesRegex(BenchError, "timed out"):
                Plan(port=port, runs=1, warmups=0, timeout=0.25).measure(["m"], [1])

    def test_requests_overlap_and_totals_use_real_wall_time(self):
        with parallel_server(3) as (port, _, arrivals):
            result = Plan(port=port, runs=6, warmups=0, concurrency=3).measure(["model"], [1])
        self.assertEqual(len(arrivals), 6)
        g = result["series"][0]
        self.assertEqual([w["requests"] for w in g["windows"]], [3, 3])
        self.assertEqual(len(g["runs"]), 6)
        self.assertEqual(result, clean_report(result))
        seconds = sum(w["elapsed_ms"] for w in g["windows"]) / 1000
        self.assertAlmostEqual(g["aggregate"]["requests_per_second"], 6 / seconds, places=5)
        self.assertAlmostEqual(g["aggregate"]["aggregate_tokens_per_second"], 72 / seconds, places=5)
        self.assertNotIn("samples", g["aggregate"])

    def test_cancel_unblocks_all_sockets_and_first_error_does_not_wait(self):
        for reject in (True, False):
            with (
                self.subTest(reject=reject),
                parallel_server(3, hang=True, reject=reject) as (port, active, arrivals),
                ThreadPoolExecutor(max_workers=1) as pool,
            ):
                token = Cancellation()
                job = Plan(port=port, runs=3, concurrency=3, warmups=0, timeout=15)
                future = pool.submit(job.measure, ["test"], [1], cancel=token)
                self.assertTrue(active.wait(3))
                if not reject:
                    token.stop()
                with self.assertRaises(BenchError) as error:
                    future.result(timeout=3)
                self.assertEqual(len(arrivals), 3)
                self.assertIn("rejected" if reject else "Stopped", str(error.exception))
                self.assertFalse(token._sockets)

    def test_reverse_schedule_last_wave_and_serial_warmups(self):
        plan = Plan(runs=5, warmups=1, concurrency=2, order="alternate")
        order = list(plan.schedule(3))
        self.assertEqual(order[:3], [(0, True, 1), (1, True, 1), (2, True, 1)])
        self.assertEqual([x[0] for x in order[3:]], [0, 1, 2, 2, 1, 0, 0, 1, 2])
        calls = []

        def fixture(model, **kwargs):
            calls.append(model)
            time.sleep(0.002)
            return {"ttft_ms": 0.1, "elapsed_ms": 1, "completion_tokens": 4}

        with patch("llmbench.engine.run_once", side_effect=fixture):
            data = plan.measure(["one", "two", "three"], [1, 2, 3])
        self.assertEqual(len(calls), 18)
        for group in data["series"]:
            self.assertEqual([w["requests"] for w in group["windows"]], [2, 2, 1])
            self.assertEqual(len(group["runs"]), 5)

    def test_concurrency_and_window_bounds(self):
        for invalid in [True, 0, 17, 4, -1]:
            with self.assertRaises(BenchError):
                Plan(concurrency=invalid, runs=3)
        rows = [{"ttft_ms": 2, "elapsed_ms": 100}] * 2
        for windows in (
            [],
            [{}],
            [{"requests": 2, "elapsed_ms": 99}],
            [{"requests": 1, "elapsed_ms": 102}],
            [{"requests": 2, "elapsed_ms": math.inf}],
        ):
            with self.assertRaises(BenchError):
                clean_report(
                    dict(
                        demo=False,
                        warmups=0,
                        max_tokens=1,
                        concurrency=2,
                        series=[dict(runs=rows, windows=windows)],
                    )
                )
        with self.assertRaises(BenchError):
            Plan().measure(["same", "same"], [1, 2])


class SamplingTests(unittest.TestCase):
    def test_readouts_aggregate_by_device_and_never_fill_missing_devices(self):
        lines = [b"10, 1024, 20.25", b"90, 512, 10.75"]
        with patch("llmbench.hardware._system_lines", return_value=lines) as query:
            self.assertEqual(
                monitor._nvidia("/fixed"), {"gpu_pct": 50, "vram_peak_mib": 1536, "gpu_watts": 31}
            )
            self.assertIn("memory.used", query.call_args.args[1])
        lines = [b"N/A, 100, [Not Supported]", b"90, 512, 10.75"]
        with patch("llmbench.hardware._system_lines", return_value=lines):
            self.assertEqual(monitor._nvidia("/fixed"), {"vram_peak_mib": 612})
        for lines in ([], [b"malformed"], [b"101, -5, nan"]):
            with patch("llmbench.hardware._system_lines", return_value=lines):
                self.assertEqual(monitor._nvidia("/fixed"), {})

    def test_active_vram_cpu_ticks_correct_wrap_and_time_weighted_integration(self):
        points = [
            Snapshot(
                0, (100, 60), ((80000000, 100000000),), {"gpu_pct": 0, "gpu_watts": 10, "vram_peak_mib": 5000}
            ),
            Snapshot(
                1,
                (200, 80),
                ((10000000, 100000000),),
                {"gpu_pct": 60, "gpu_watts": 20, "vram_peak_mib": 1024},
            ),
            Snapshot(
                3,
                (400, 180),
                ((30000000, 100000000),),
                {"gpu_pct": 60, "gpu_watts": 40, "vram_peak_mib": 4000},
            ),
        ]
        # [.5, 1] + [1, 2.5]. GPU power is linear from 15 W to 35 W.
        win = summarize(points, 0.5, 2.5)
        self.assertEqual(
            win, dict(samples=1, cpu_pct=57.5, cpu_watts=15, gpu_watts=25, vram_peak_mib=1024, gpu_pct=56.25)
        )
        partial = summarize(points, 1.1, 2.1)
        self.assertEqual(partial, {"samples": 0, "cpu_pct": 50})
        self.assertEqual(summarize([], 0, 1), {"samples": 0})
        self.assertEqual(summarize(points, -2, 3), {"samples": 3})
        self.assertEqual(summarize(points, 3, 1), {"samples": 0})

    def test_measurement_ending_between_cpu_tick_updates(self):
        points = [
            Snapshot(0, (0, 0), None, {}),
            Snapshot(0.5, (50, 10), None, {}),
            Snapshot(1, (100, 25), None, {}),
            Snapshot(1.001, (100, 25), None, {}),
        ]
        self.assertEqual(summarize(points, 0, 1.0005)["cpu_pct"], 75)
        self.assertNotIn("cpu_pct", summarize(points, 1, 1.001))
        points[1] = Snapshot(0.5, None, None, {})
        self.assertNotIn("cpu_pct", summarize(points, 0, 1.0005))

    def test_no_interpolation_through_unavailable_counters(self):
        points = [
            Snapshot(0, (40, 20), ((10, 20),), {"gpu_watts": 25}),
            Snapshot(1, (45, 50), ((19, 25),), {}),
            Snapshot(2, None, None, {"gpu_watts": 30}),
        ]
        self.assertEqual(summarize(points, 0, 2), {"samples": 3})
        self.assertEqual(monitor._interval(points[1], points[0]), {})
        for exc in (OSError, ValueError, AttributeError, ImportError):
            self.assertIsNone(monitor._safe(lambda e=exc: (_ for _ in ()).throw(e)))

    def test_complete_wave_requirement_and_energy(self):
        windows = [
            dict(
                requests=2,
                elapsed_ms=1000,
                samples=1,
                cpu_pct=60,
                gpu_watts=40,
                cpu_watts=12,
                vram_peak_mib=30,
            ),
            dict(
                requests=1,
                elapsed_ms=3000,
                samples=3,
                cpu_pct=20,
                gpu_watts=20,
                cpu_watts=4,
                vram_peak_mib=10,
            ),
        ]
        rows = [{"completion_tokens": 40} for _ in range(3)]
        data = aggregate(rows, windows)
        self.assertEqual(data["gpu_joules"], 100)
        self.assertEqual(data["gpu_tokens_per_joule"], 1.2)
        self.assertEqual(data["cpu_joules"], 24)
        self.assertEqual(data["cpu_tokens_per_joule"], 5)
        self.assertEqual(data["cpu_pct"], 30)
        self.assertEqual(data["gpu_watts"], 25)
        self.assertEqual(data["vram_peak_mib"], 30)
        self.assertEqual(data["aggregate_tokens_per_second"], 30)
        self.assertEqual(data["requests_per_second"], 0.75)
        rows[-1]["completion_tokens"] = None
        del windows[0]["cpu_watts"]
        data = aggregate(rows, windows)
        for key in ["cpu_watts", "cpu_joules", "gpu_tokens_per_joule", "aggregate_tokens_per_second"]:
            self.assertNotIn(key, data)

    def test_live_vram_displays_current_value_instead_of_a_past_peak(self):
        observed = threading.Event()
        readings = []

        def capture(values):
            readings.append(values)
            observed.set()

        first = {"vram_peak_mib": 2048}
        current = {"vram_peak_mib": 512}
        with patch("llmbench.monitor._gpu", side_effect=lambda: current if sampled.points else first):
            sampled = Sampler(0.1, capture)
            with sampled:
                self.assertTrue(observed.wait(3))
        self.assertEqual(readings[0]["vram_used_mib"], 512)
        self.assertNotIn("vram_peak_mib", readings[0])
        self.assertIn("当前显存 MiB 512", insights.live_text(readings[0], "zh"))
        self.assertIn("Peak VRAM", insights.live_text(first, "en"))

    def test_defaults_do_not_probe_and_sampling_stops_on_exception(self):
        with (
            patch("llmbench.monitor.snapshot", side_effect=AssertionError),
            serve((200, TEXT + DONE)) as (port, _),
        ):
            Plan(port=port, runs=1, warmups=0).measure(["m"], [1])
        observed = threading.Event()
        with patch("llmbench.monitor._gpu", return_value={"gpu_pct": 10}):
            sampler = Sampler(0.1, lambda values: observed.set())
            with self.assertRaises(BenchError), sampler:
                self.assertTrue(observed.wait(3))
                raise BenchError("stop")
            self.assertFalse(sampler._worker.is_alive())

    @unittest.skipIf(os.name == "nt", "Linux paths use colon separators")
    def test_linux_amdgpu_and_rapl_fixtures(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            dev = root / "card0/device"
            (dev / "hwmon/hwmon0").mkdir(parents=True)
            (dev / "hwmon/hwmon0/power1_average").write_text("25000000")
            (dev / "gpu_busy_percent").write_text("42")
            (dev / "mem_info_vram_used").write_text("2097152")
            package = root / "intel-rapl:0"
            package.mkdir()
            (package / "name").write_text("package-0")
            (package / "energy_uj").write_text("20")
            (package / "max_energy_range_uj").write_text("100")
            with (
                patch("llmbench.monitor.Path", return_value=root),
                patch("llmbench.monitor.sys.platform", "linux"),
            ):
                self.assertEqual(monitor._linux_cards(), {"gpu_pct": 42, "vram_peak_mib": 2, "gpu_watts": 25})
                self.assertEqual(monitor._cpu_energy(), ((20, 100),))
