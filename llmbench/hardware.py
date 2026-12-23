"""Local capacity probes. No device names, serial numbers or persistent state."""

import math
import os
import subprocess
import sys

_GIB = 1024**3


def weights_gib(params_b: float, bits: float) -> float:
    """Ideal weight size in GiB for billions of parameters and average bits each."""
    error = "Parameter count and bits must be positive, finite numbers."
    try:
        for value in (params_b, bits):
            if type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
                raise ValueError(error)
        size = params_b * (1e9 / (8 * _GIB)) * bits
    except OverflowError:
        raise ValueError(error) from None
    if not math.isfinite(size) or size <= 0:
        raise ValueError(error)
    return size


def kv_cache_gib(
    context: int, layers: int, kv_heads: int, head_dim: int, *, kv_bits: float = 16, parallel: int = 1
) -> float:
    """Dense K and V of equal width, for independent full-context sequences."""
    shape = (context, layers, kv_heads, head_dim, parallel)
    if any(type(n) is not int or not 1 <= n <= 2**31 - 1 for n in shape):
        raise ValueError("Invalid cache shape.")
    if type(kv_bits) not in (int, float) or not 0 < kv_bits <= 64:
        raise ValueError("Invalid cache precision.")
    gib = 2 * math.prod(shape) * kv_bits / (8 * _GIB)
    if not 0 < gib <= 10**12:
        raise ValueError("Invalid cache size.")
    return gib


def estimates(params_b, bits, *, budget=None, cache=0, reserve=0):
    """Return ideal payload and optional budget headroom, all in GiB."""
    for n in (cache, reserve):
        if type(n) not in (int, float) or not 0 <= n <= 10**12:
            raise ValueError("Invalid overhead.")
    if budget is not None and (type(budget) not in (int, float) or not 0 < budget <= 10**12):
        raise ValueError("Invalid memory budget.")
    rows = []
    for width in bits:
        weights = weights_gib(params_b, width)
        total = weights + cache + reserve
        if total > 10**12:
            raise ValueError("Invalid total.")
        rows.append((width, weights, total, None if budget is None else budget - total))
    return rows


def _system_lines(executable: str, *args: str, timeout=3) -> list[bytes]:
    """Run a fixed system tool in its own directory with a minimal environment."""
    if not os.path.isabs(executable):
        return []
    directory = os.path.dirname(executable)
    env = {"LC_ALL": "C", "PATH": directory}
    if sys.platform == "win32":
        env["SystemRoot"] = os.path.dirname(directory)
    try:
        result = subprocess.run(
            [executable, *args],
            cwd=directory,
            env=env,
            timeout=timeout,
            check=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.SubprocessError):
        return []
    return result.stdout.splitlines()


def _query(executable: str, *args: str) -> list[int]:
    """Accept only positive integer capacities."""
    values = []
    for line in _system_lines(executable, *args):
        number = line.strip()
        if number.isdigit() and len(number) <= 20 and int(number) > 0:
            values.append(int(number))
    return values


def _mac_value(key: str) -> int:
    values = _query("/usr/sbin/sysctl", "-n", key)
    return values[0] if len(values) == 1 else 0


def _windows() -> tuple[int, list[str]]:
    import ctypes

    if not hasattr(ctypes, "WinDLL"):
        return 0, []

    class MemoryStatus(ctypes.Structure):
        _fields_ = [
            ("length", ctypes.c_uint32),
            ("load", ctypes.c_uint32),
            ("physical", ctypes.c_uint64),
            ("remaining", ctypes.c_uint64 * 6),
        ]

    # LOAD_LIBRARY_SEARCH_SYSTEM32 keeps the DLL search out of the working directory.
    kernel = ctypes.WinDLL("kernel32.dll", winmode=0x800)
    status = MemoryStatus(length=ctypes.sizeof(MemoryStatus))
    total = status.physical if kernel.GlobalMemoryStatusEx(ctypes.byref(status)) else 0
    directory = ctypes.create_unicode_buffer(32768)
    length = kernel.GetSystemDirectoryW(directory, len(directory))
    if 0 < length < len(directory):
        return total, [os.path.join(directory.value, "nvidia-smi.exe")]
    return total, []


LINUX_NVIDIA = ("/usr/bin/nvidia-smi", "/usr/lib/wsl/lib/nvidia-smi")


def detect() -> dict:
    """Best-effort total capacities, with each NVIDIA GPU reported separately."""
    total, unified = 0, False
    tools: list[str] = []
    if sys.platform == "linux":
        tools = list(LINUX_NVIDIA)
        try:
            pages = os.sysconf("SC_PHYS_PAGES")
            page_size = os.sysconf("SC_PAGE_SIZE")
            if pages > 0 and page_size > 0:
                total = pages * page_size
        except (AttributeError, OSError, ValueError):
            pass
    elif sys.platform == "darwin":
        total = _mac_value("hw.memsize")
        unified = _mac_value("hw.optional.arm64") == 1 or _mac_value("sysctl.proc_translated") == 1
    elif sys.platform == "win32":
        try:
            total, tools = _windows()
        except (ImportError, AttributeError, OSError):
            pass

    devices = []
    for tool in tools:
        devices = _query(tool, "--query-gpu=memory.total", "--format=csv,noheader,nounits")
        if devices:
            break
    return {
        "ram_gib": total / _GIB if total > 0 else None,
        "vram_gib": [mib / 1024 for mib in devices],
        "unified": unified,
    }
