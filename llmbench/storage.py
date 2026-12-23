"""Opt-in anonymous exports and offline comparisons of local measurements."""

import csv
import io
import json
import os
import re
import stat
from contextlib import contextmanager, suppress
from pathlib import Path

from . import __version__, report
from .metrics import (
    CACHE_METRICS,
    LETTERS,
    METRICS,
    ORDERS,
    POWER,
    RATES,
    SENSORS,
    SERVER_METRICS,
    centers,
    clean_report,
)
from .transport import BenchError

_ROOT = Path("reports")
_MAX_BYTES = 1024 * 1024
_UNSAFE = "Use regular files and directories under reports. Links are not supported."


def _reject_link(path):
    # lstat also lets us reject Windows junctions on Python 3.10 and 3.11.
    info = path.lstat()
    if (
        stat.S_ISLNK(info.st_mode)
        or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    ):
        raise BenchError(_UNSAFE, "请使用 reports 下的普通文件和目录，不支持链接。")


def _relative(path, fd):
    return path if fd is None else path.name


@contextmanager
def _directory(path, parent=None):
    directory = getattr(os, "O_DIRECTORY", 0)
    nofollow = getattr(os, "O_NOFOLLOW", 0)
    if os.name != "posix" or not directory or not nofollow:
        _reject_link(path)
        if not path.is_dir():
            raise BenchError(_UNSAFE, "请使用普通的报告目录。")
        yield None
        return
    # Keep both directory descriptors pinned throughout the operation.
    try:
        fd = os.open(_relative(path, parent), os.O_RDONLY | directory | nofollow, dir_fd=parent)
    except OSError:
        raise BenchError(_UNSAFE, "无法打开报告目录，请使用可访问的普通目录。") from None
    try:
        yield fd
    finally:
        os.close(fd)


def _csv(data):
    stream = io.StringIO(newline="")
    writer = csv.writer(stream)
    keys = METRICS + SERVER_METRICS + CACHE_METRICS + ("finish_reason", "model_check", "hit_output_cap")
    settings = (
        "demo",
        "version",
        "backend",
        "workload",
        "order",
        "warmups",
        "max_tokens",
        "concurrency",
        "input_tokens",
        "num_ctx",
        "no_cache_prompt",
    )
    totals = ("measured_seconds", *RATES, "samples", *SENSORS, *POWER)
    group_fields = ("strict_model", "sample_interval", "cache_state", "source_order", "legacy")
    measured = ("requests", "elapsed_ms", "samples", *SENSORS)
    writer.writerow(
        [
            "series",
            "run",
            *keys,
            *settings,
            *group_fields,
            "wave",
            *("wave_" + k for k in measured),
            *("series_" + k for k in totals),
        ]
    )
    for group in data["series"]:
        summary = group.get("aggregate", {})
        for n, row in enumerate(group["runs"], 1):
            index = (n - 1) // data.get("concurrency", 1)
            window = group["windows"][index] if "windows" in group else {}
            writer.writerow(
                [
                    group["label"],
                    n,
                    *(row.get(key) for key in keys),
                    *(data.get(key) for key in settings),
                    *(group.get(key) for key in group_fields),
                    index + 1,
                    *(window.get(key) for key in measured),
                    *(summary.get(key) for key in totals),
                ]
            )
    return stream.getvalue()


def _write_files(directory, parent, files):
    created = []
    with _directory(directory, parent) as folder:
        try:
            for name, body in files:
                path = _relative(directory / name, folder)
                flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
                fd = os.open(path, flags, 0o600, dir_fd=folder)
                created.append(path)
                with os.fdopen(fd, "wb") as file:
                    file.write(body.encode("utf-8"))
        except BaseException:
            for path in created:
                with suppress(OSError):
                    os.unlink(path, dir_fd=folder)
            raise


def save_report(data, lang="en", *, include_csv=False):
    """Create exclusive files and roll back only this attempt if writing fails."""
    data = clean_report(data)
    files = [("report.html", report.render(data, lang=lang) + "\n")]
    if include_csv:
        files.append(("metrics.csv", _csv(data)))
    files.append(("metrics.json", json.dumps(data, allow_nan=False, indent=2) + "\n"))
    stem = "demo" if data["demo"] else {"separate": "compare", "history": "history"}.get(data["order"], "run")
    # Path.mkdir(exist_ok=True) would follow an existing link to check its target.
    with suppress(FileExistsError):
        os.mkdir(_ROOT, mode=0o700)
    with _directory(_ROOT) as parent:
        for number in range(1, 10001):
            directory = _ROOT / f"{stem}-{number:03}"
            path = _relative(directory, parent)
            try:
                os.mkdir(path, mode=0o700, dir_fd=parent)
            except FileExistsError:
                continue
            try:
                _write_files(directory, parent, files)
            except BaseException:
                with suppress(OSError):
                    os.rmdir(path, dir_fd=parent)
                raise
            return directory
    raise BenchError("Too many existing reports.", "已有报告过多。")


def _read(directory):
    path = directory / "metrics.json"
    with _directory(_ROOT) as parent, _directory(directory, parent) as folder:
        if folder is None:
            _reject_link(path)
        flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NONBLOCK", 0)
        fd = os.open(_relative(path, folder), flags | getattr(os, "O_NOFOLLOW", 0), dir_fd=folder)
        with os.fdopen(fd, "rb") as file:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise ValueError
            raw = file.read(_MAX_BYTES + 1)
    if len(raw) > _MAX_BYTES:
        raise ValueError
    return json.loads(raw.decode("utf-8"))


def _load_run(folder):
    try:
        raw = _read(_ROOT / folder)
        if (
            type(raw) is not dict
            or raw.get("version") not in (__version__, "0.2.0")
            or raw.get("demo") is not False
            or not {"backend", "workload", "order"} <= raw.keys()
            or raw["order"] not in ORDERS
        ):
            raise ValueError
        data = clean_report(raw)
        if raw["version"] == "0.2.0":
            for group in data["series"]:
                group["legacy"] = True
        return data
    except (OSError, ValueError, RecursionError, OverflowError):
        raise BenchError("Cannot read a compatible local run.", "无法读取兼容的本机实测报告。") from None


def _load(reference):
    match = re.fullmatch(r"(run-[0-9]{3,5})(?::([A-H]))?", reference)
    if not match:
        raise BenchError(
            "Use a report number such as run-001 or run-002:B.", "请使用报告编号，例如 run-001 或 run-002:B。"
        )
    data = _load_run(match[1])
    index = LETTERS.index(match[2] or "A")
    if (len(data["series"]) > 1 and not match[2]) or index >= len(data["series"]):
        raise BenchError(
            "Choose an existing series, e.g. run-001:A or run-001:B.",
            "请指定存在的系列，例如 run-001:A 或 run-001:B。",
        )
    group = data["series"][index]
    return data, group, (match[1], group["label"])


def recent_runs(limit=20):
    """Private, explicitly requested local catalogue. Never scan outside reports."""
    try:
        _ROOT.lstat()
    except FileNotFoundError:
        return []
    with _directory(_ROOT) as folder:
        names = [
            name
            for name in os.listdir(_ROOT if folder is None else folder)
            if re.fullmatch(r"run-[0-9]{3,5}", name)
        ]
    entries = []
    for name in sorted(names, key=lambda x: int(x[4:]), reverse=True)[:limit]:
        try:
            data = _load_run(name)
        except BenchError:
            continue
        for group in data["series"]:
            entries.append(
                {
                    "reference": name + ":" + group["label"],
                    "backend": data["backend"],
                    "workload": data["workload"],
                    "max_tokens": data["max_tokens"],
                    "warmups": data["warmups"],
                    "concurrency": data["concurrency"],
                    "count": len(group["runs"]),
                    "medians": dict(zip(METRICS, centers(group["runs"]), strict=True)),
                }
            )
    return entries


def history(references, *, same_prompt=False, trend=True):
    """Combine compatible runs in the caller's order. No paths or identities retained."""
    if not 2 <= len(references) <= len(LETTERS):
        raise BenchError("Select 2–8 saved series.", "请选择 2 到 8 组已保存的实测结果。")
    loaded = [_load(ref) for ref in references]
    data = loaded[0][0]
    if len({source for _, _, source in loaded}) != len(loaded):
        raise BenchError("Choose different measurements.", "请选择不同的实测结果。")
    keys = (
        "backend",
        "workload",
        "max_tokens",
        "warmups",
        "concurrency",
        "input_tokens",
        "num_ctx",
        "no_cache_prompt",
    )
    if any(d[k] != data[k] for d, _, _ in loaded for k in keys):
        raise BenchError(
            "Match API, workload, limits, warm-ups, concurrency, context and cache settings.",
            "接口、任务、输出上限、预热、并发、上下文及缓存设置须一致。",
        )
    if data["workload"] == "custom" and len({src[0] for _, _, src in loaded}) > 1 and not same_prompt:
        raise BenchError(
            "Private prompts are not stored. Use --same-prompt only after checking they match.",
            "未存储私有提示词。仅在核对一致后，使用 --same-prompt 或勾选确认选项。",
        )
    groups = [dict(group, source_order=d["order"]) for d, group, _ in loaded]
    return clean_report(dict(data, series=groups, order="history" if trend else "separate"))


def compare(left, right, *, same_prompt=False):
    return history([left, right], same_prompt=same_prompt, trend=False)
