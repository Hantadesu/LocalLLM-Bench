"""Shared numeric validation, statistics and the on-disk report allowlist."""

import math
from statistics import median

from . import __version__
from .engine import PROMPTS
from .transport import PORTS, BenchError

METRICS = ("ttft_ms", "elapsed_ms", "completion_tokens", "tokens_per_second")
SERVER_METRICS = ("prompt_tokens", "decode_tokens_per_second")
ORDERS = ("grouped", "alternate")


def number(value, integer=False):
    """Do not accept booleans, custom formatters, NaN or unbounded numbers."""
    valid_type = type(value) is int or (not integer and type(value) is float)
    if valid_type and 0 <= value <= 10**12 and math.isfinite(value):
        return value
    return None


def sample(result):
    """Build a row from scratch. Recompute the rate from the exported duration."""
    invalid = BenchError("Invalid measurement received.", "测量值无效。")
    if type(result) is not dict:
        raise invalid
    first = number(result.get("ttft_ms"))
    total = number(result.get("elapsed_ms"))
    if first is None or total is None or first > total or round(total, 6) <= 0:
        raise invalid
    first, total = round(first, 6), round(total, 6)
    count = result.get("completion_tokens")
    rate = None
    if count is not None:
        if type(count) is not int or not 1 <= count <= 2**31 - 1:
            raise invalid
        rate = number(round(1000 * count / total, 6))
        if rate is None:
            raise invalid
    row = dict(zip(METRICS, (first, total, count, rate), strict=True))
    prompt = number(result.get("prompt_tokens"), integer=True)
    if prompt and prompt < 2**31:
        row["prompt_tokens"] = prompt
    decode = number(result.get("decode_tokens_per_second"))
    if decode and round(decode, 6):
        row["decode_tokens_per_second"] = round(decode, 6)
    return row


def _choice(value, choices):
    if type(value) is str and value in choices:
        return value
    raise BenchError("Invalid report setting.", "报告设置无效。")


def clean_report(data):
    """The sole export schema. Never serialize a caller's dictionary directly."""
    error = BenchError("Invalid report data.", "报告数据无效。")
    if type(data) is not dict or type(data.get("demo")) is not bool:
        raise error
    warmups = data.get("warmups")
    limit = data.get("max_tokens")
    if type(warmups) is not int or not 0 <= warmups <= 5:
        raise error
    if type(limit) is not int or not 1 <= limit <= 65536:
        raise error
    series = data.get("series")
    if type(series) is not list or not 1 <= len(series) <= 2:
        raise error
    groups = []
    for letter, group in zip("AB", series, strict=False):
        rows = group.get("runs") if type(group) is dict else None
        if type(rows) is not list or not 1 <= len(rows) <= 50:
            raise error
        groups.append({"label": letter, "runs": [sample(row) for row in rows]})
    return {
        "version": __version__,
        "demo": data["demo"],
        "backend": "demo" if data["demo"] else _choice(data.get("backend", "openai"), PORTS),
        "workload": _choice(data.get("workload", "paper"), PROMPTS),
        "order": _choice(data.get("order", "grouped"), (*ORDERS, "separate")),
        "warmups": warmups,
        "max_tokens": limit,
        "series": groups,
    }


def columns(runs, keys=METRICS):
    """Use the same missing-value rules in the CLI, desktop and HTML views."""
    for key in keys:
        yield [number(row.get(key), key in ("completion_tokens", "prompt_tokens")) for row in runs]


def centers(runs, keys=METRICS):
    return [median(col) if col and None not in col else None for col in columns(runs, keys)]


def has_server_metrics(series):
    return any(key in row for group in series for row in group["runs"] for key in SERVER_METRICS)


def reached_cap(data):
    limit = number(data.get("max_tokens"), integer=True)
    return bool(
        limit
        and any(
            (number(row.get("completion_tokens"), True) or 0) >= limit
            for group in data["series"]
            for row in group["runs"]
        )
    )


def relative_change(left, right):
    if not left or right is None or not math.isfinite(100 * right / left):
        return None
    return right / left - 1


def p95(values):
    """Nearest rank. With fewer than 20 samples this would just be the maximum."""
    if len(values) < 20 or None in values:
        return None
    return sorted(values)[math.ceil(len(values) * 0.95) - 1]
