"""Opt-in, local-only exports and comparison of two saved measurements."""

import csv
import io
import json
import os
import re
import stat
from contextlib import contextmanager, suppress
from pathlib import Path

from . import __version__, report
from .metrics import METRICS, SERVER_METRICS, clean_report, has_server_metrics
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
    keys = METRICS + SERVER_METRICS if has_server_metrics(data["series"]) else METRICS
    # Keep demo provenance and test settings even if the table is copied alone.
    settings = ("demo", "version", "backend", "workload", "order", "warmups", "max_tokens")
    writer.writerow(["series", "run", *keys, *settings])
    for group in data["series"]:
        for n, row in enumerate(group["runs"], 1):
            writer.writerow(
                [group["label"], n, *(row.get(key) for key in keys), *(data[key] for key in settings)]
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
    stem = "demo" if data["demo"] else "compare" if data["order"] == "separate" else "run"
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


def _load(reference):
    match = re.fullmatch(r"(run-[0-9]{3,5})(?::([AB]))?", reference)
    if not match:
        raise BenchError(
            "Use a report number such as run-001 or run-002:B.", "请使用报告编号，例如 run-001 或 run-002:B。"
        )
    try:
        raw = _read(_ROOT / match[1])
        if (
            type(raw) is not dict
            or raw.get("version") != __version__
            or raw.get("demo") is not False
            or not {"backend", "workload", "order"} <= raw.keys()
            or raw["order"] == "separate"
        ):
            raise ValueError
        data = clean_report(raw)
    except (OSError, ValueError, RecursionError, OverflowError):
        raise BenchError(
            "Cannot read a compatible local run from this version.", "无法读取由当前版本保存的本机实测报告。"
        ) from None
    if (len(data["series"]) == 2 and not match[2]) or (len(data["series"]) == 1 and match[2] == "B"):
        raise BenchError(
            "Choose an existing series, e.g. run-001:A or run-001:B.",
            "请指定存在的系列，例如 run-001:A 或 run-001:B。",
        )
    group = data["series"][int(match[2] == "B")]
    return data, group, (match[1], group["label"])


def compare(left, right):
    """Read only fixed local report names. Never export source paths or IDs."""
    a, first, source_a = _load(left)
    b, second, source_b = _load(right)
    if source_a == source_b:
        raise BenchError("Choose two different measurements.", "请选择两组不同的实测结果。")
    if any(a[k] != b[k] for k in ("backend", "workload", "max_tokens", "warmups")):
        raise BenchError(
            "Use the same API, workload, output cap and warm-up count.",
            "两份报告的接口、任务、输出上限和预热次数须一致。",
        )
    return clean_report(dict(a, series=[first, second], order="separate"))
