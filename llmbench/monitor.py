"""Opt-in system-wide sampling during measured requests. No device identifiers."""

import math
import os
import sys
import threading
import time
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path

from . import hardware
from .transport import BenchError

DEFAULT_INTERVAL = 0.5
_PROBE_ERRORS = (OSError, ImportError, AttributeError, ValueError, OverflowError, IndexError)


def validate_interval(value):
    if type(value) not in (int, float) or not 0.1 <= value <= 10:
        raise BenchError("Sampling interval must be 0.1–10 seconds.", "采样间隔须为 0.1 到 10 秒。")


def _cpu_ticks():
    if sys.platform == "linux":
        with open("/proc/stat", "rb") as src:
            fields = src.readline(4096).split()
        # Guest and guest_nice are already accounted for in user and nice.
        if fields[0] == b"cpu" and len(fields) >= 6:
            ticks = [int(x) for x in fields[1:9]]
            return sum(ticks), ticks[3] + ticks[4]
    elif sys.platform == "win32":
        import ctypes

        idle, kernel, user = (ctypes.c_uint64() for _ in range(3))
        dll = ctypes.WinDLL("kernel32.dll", winmode=0x800)
        if dll.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)):
            return kernel.value + user.value, idle.value
    elif sys.platform == "darwin":
        import ctypes

        libc = ctypes.CDLL("/usr/lib/libSystem.B.dylib")
        ticks = (ctypes.c_uint32 * 4)()
        count = ctypes.c_uint32(4)
        # HOST_CPU_LOAD_INFO returns user, system, idle, nice.
        port = libc.mach_host_self()
        try:
            if libc.host_statistics(port, 3, ticks, ctypes.byref(count)) == 0 and count.value == 4:
                return sum(ticks), ticks[2]
        finally:
            task = ctypes.c_uint32.in_dll(libc, "mach_task_self_")
            libc.mach_port_deallocate(task, port)
    return None


def _cpu_energy():
    """Package counters only. Nested core/uncore zones would double-count."""
    if sys.platform != "linux":
        return None
    samples = []
    for path in sorted(Path("/sys/class/powercap").glob("*-rapl:*")):
        if path.name.count(":") != 1 or not (path / "name").read_text().strip().startswith("package-"):
            continue
        energy = int((path / "energy_uj").read_text())
        limit = int((path / "max_energy_range_uj").read_text())
        if not 0 <= energy <= limit or not limit:
            return None
        samples.append((energy, limit))
    return tuple(samples) or None


def _safe(probe):
    try:
        return probe()
    except _PROBE_ERRORS:
        return None


def _field(raw, upper=10**8):
    try:
        x = float(raw)
        return x if 0 <= x <= upper else None
    except (ValueError, TypeError, OverflowError):
        return None


def _gpu_summary(rows):
    if not rows:
        return {}
    result = {}
    # Sum occupied memory and board power, average utilization across boards.
    # Do not silently drop a device with unavailable readings.
    for key, col in zip(("gpu_pct", "vram_peak_mib", "gpu_watts"), zip(*rows, strict=True), strict=True):
        if None not in col:
            result[key] = sum(col) / len(col) if key == "gpu_pct" else sum(col)
    return result


def _nvidia(exe):
    lines = hardware._system_lines(
        exe,
        "--query-gpu=utilization.gpu,memory.used,power.draw",
        "--format=csv,noheader,nounits",
        timeout=1.5,
    )
    rows = []
    for line in lines:
        fields = line.split(b",")
        if len(fields) != 3:
            return {}
        rows.append((_field(fields[0], 100), _field(fields[1]), _field(fields[2], 100000)))
    return _gpu_summary(rows)


def _linux_cards():
    # Read-only amdgpu sysfs fallback. Connector entries such as card0-DP-1
    # are excluded and no card numbers are placed in the results.
    def metric(path, scale=1, upper=10**8):
        raw = _safe(lambda: int(path.read_text().strip()))
        return _field(raw / scale, upper) if raw is not None else None

    rows = []
    for card in Path("/sys/class/drm").glob("card[0-9]*"):
        device = card / "device"
        if not card.name[4:].isdigit() or not (device / "mem_info_vram_used").is_file():
            continue
        power = next((device / "hwmon").glob("hwmon*/power1_average"), None)
        rows.append(
            (
                metric(device / "gpu_busy_percent", upper=100),
                metric(device / "mem_info_vram_used", 1024**2),
                metric(power, 10**6, 100000) if power else None,
            )
        )
    return _gpu_summary(rows)


def _gpu():
    tools = ()
    if sys.platform == "win32":
        tools = hardware._windows()[1]
    elif sys.platform == "linux":
        tools = hardware.LINUX_NVIDIA
    for exe in tools:
        if os.path.isfile(exe):
            gpu = _nvidia(exe)
            if gpu:
                return gpu
    return _linux_cards() if sys.platform == "linux" else {}


@dataclass(frozen=True)
class Snapshot:
    at: float
    ticks: tuple | None
    energy: tuple | None
    gpu: dict


def snapshot():
    gpu = _safe(_gpu) or {}
    ticks = _safe(_cpu_ticks)
    energy = _safe(_cpu_energy)
    return Snapshot(time.perf_counter(), ticks, energy, gpu)


def _tick_delta(left, right):
    if left.ticks and right.ticks:
        total = right.ticks[0] - left.ticks[0]
        idle = right.ticks[1] - left.ticks[1]
        if 0 <= idle <= total:
            return total, idle
    return None


def _interval(left, right):
    dt = right.at - left.at
    result = {}
    if dt <= 0:
        return result
    ticks = _tick_delta(left, right)
    if ticks and ticks[0]:
        result["cpu_pct"] = 100 * (1 - ticks[1] / ticks[0])
    if left.energy and right.energy and len(left.energy) == len(right.energy):
        delta = 0
        for (start, cap), (end, new_cap) in zip(left.energy, right.energy, strict=True):
            if cap != new_cap or cap <= 0:
                break
            delta += end - start if end >= start else cap - start + end
        else:
            watts = delta / dt / 1e6
            if math.isfinite(watts) and 0 < watts <= 100000:
                result["cpu_watts"] = watts
    for key in left.gpu.keys() & right.gpu.keys():
        a, b = left.gpu[key], right.gpu[key]
        result[key] = max(a, b) if key == "vram_peak_mib" else (a + b) / 2
    return result


def summarize(points, start, end):
    """Clip each sampling interval to the measured wave. Never fill gaps."""
    count = sum(start <= p.at <= end for p in points)
    out = {"samples": count}
    if not points or start >= end or points[0].at > start or points[-1].at < end:
        return out
    sums = {}
    keys = None
    total_ticks = idle_ticks = 0.0
    complete_ticks = True
    for left, right in pairwise(points):
        lo, hi = max(start, left.at), min(end, right.at)
        if hi <= lo:
            continue
        # A final sample can arrive within the same OS clock tick as the
        # preceding reading. Zero elapsed ticks contribute no work or time.
        ticks = _tick_delta(left, right)
        if ticks is None:
            complete_ticks = False
        else:
            fraction = (hi - lo) / (right.at - left.at)
            total_ticks += ticks[0] * fraction
            idle_ticks += ticks[1] * fraction
        values = _interval(left, right)
        values.pop("cpu_pct", None)
        keys = set(values) if keys is None else keys.intersection(values)
        for key in keys:
            if key == "vram_peak_mib":
                continue
            value = values[key]
            if key in left.gpu:
                # The average of a linear signal on [lo, hi] is its midpoint.
                part = ((lo - left.at) + (hi - left.at)) / (2 * (right.at - left.at))
                value = left.gpu[key] * (1 - part) + right.gpu[key] * part
            sums[key] = sums.get(key, 0) + value * (hi - lo)
    if complete_ticks and total_ticks:
        out["cpu_pct"] = round(100 * (1 - idle_ticks / total_ticks), 6)
    if not count:
        return out  # Idle readings cannot establish active GPU use or power.
    for key in keys or ():
        if key == "vram_peak_mib":
            value = max(p.gpu[key] for p in points if start <= p.at <= end)
        else:
            value = sums[key] / (end - start)
        out[key] = round(value, 6)
    return out


class Sampler:
    """One sampler per measured wave, shared across all concurrent requests."""

    def __init__(self, interval=DEFAULT_INTERVAL, callback=None):
        validate_interval(interval)
        self.interval = interval
        self.callback = callback
        self.points = []
        self._stop = threading.Event()
        self._worker = threading.Thread(target=self._sample, daemon=True)

    def _sample(self):
        while not self._stop.wait(self.interval):
            point = snapshot()
            self.points.append(point)
            if self.callback and not self._stop.is_set():
                values = _interval(self.points[-2], point)
                values.pop("vram_peak_mib", None)
                if "vram_peak_mib" in point.gpu:
                    values["vram_used_mib"] = point.gpu["vram_peak_mib"]
                self.callback(values)

    def __enter__(self):
        self.points.append(snapshot())
        self._worker.start()
        return self

    def __exit__(self, kind, value, tb):
        self._stop.set()
        self._worker.join()
        if kind is None:
            self.points.append(snapshot())
