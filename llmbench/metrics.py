"""Fixed export schema, statistics and summaries for all three interfaces."""

import math
from functools import lru_cache
from statistics import mean, median, stdev

from . import __version__
from .monitor import validate_interval
from .transport import PORTS, BenchError
from .workloads import WORKLOADS, input_size, validate_options

METRICS = ("ttft_ms", "elapsed_ms", "completion_tokens", "tokens_per_second")
SERVER_METRICS = ("prompt_tokens", "decode_tokens_per_second")
CACHE_METRICS = ("cached_tokens", "evaluated_prompt_tokens")
ORDERS = ("grouped", "alternate")
FINISHES = ("stop", "length", "unknown")
MODEL_CHECKS = ("match", "different", "unknown")
LETTERS = "ABCDEFGH"
MAX_CONCURRENCY = 16
SENSORS = ("cpu_pct", "gpu_pct", "vram_peak_mib", "gpu_watts", "cpu_watts")
RATES = ("requests_per_second", "aggregate_tokens_per_second")
POWER = ("gpu_joules", "gpu_tokens_per_joule", "cpu_joules", "cpu_tokens_per_joule")
CV_WARNING = 15


def number(value, integer=False):
    """Do not accept booleans, custom formatters, NaN or unbounded numbers."""
    valid_type = type(value) is int or (not integer and type(value) is float)
    if valid_type and 0 <= value <= 10**12 and math.isfinite(value):
        return value
    return None


def _status(value, choices):
    return value if type(value) is str and value in choices else "unknown"


def sample(result):
    """Rebuild a single observation. Never forward a backend's raw strings."""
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
    for key, allowed in (("finish_reason", FINISHES), ("model_check", MODEL_CHECKS)):
        if key in result:
            row[key] = _status(result[key], allowed)
    prompt = number(result.get("prompt_tokens"), integer=True)
    if prompt and prompt < 2**31:
        row["prompt_tokens"] = prompt
    for key in CACHE_METRICS:
        val = number(result.get(key), integer=True)
        if val is not None and val < 2**31:
            if key != "cached_tokens" or "prompt_tokens" not in row or val <= row["prompt_tokens"]:
                row[key] = val
    decode = number(result.get("decode_tokens_per_second"))
    if decode and round(decode, 6):
        row["decode_tokens_per_second"] = round(decode, 6)
    return row


def columns(runs, keys=METRICS):
    """Use the same missing-value rules in the CLI, desktop and HTML views."""
    for key in keys:
        yield [number(row.get(key), key.endswith("_tokens")) for row in runs]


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


def percentile(values, rank):
    if len(values) < 20 or None in values:
        return None
    return sorted(values)[math.ceil(len(values) * rank / 100) - 1]


def p95(values):
    return percentile(values, 95)


@lru_cache(maxsize=51)
def _confidence_offset(n):
    # Invert the two-sided sign test for a median. Use exact integer binomial
    # tails and the narrowest symmetric interval with at least 95% coverage.
    tail = 0
    for k in range(n // 2 + 1):
        tail += math.comb(n, k)
        if 40 * tail > 2**n:
            return k - 1 if k else None
    return None


def statistics_for(values):
    if not values or None in values:
        return None
    result = {"median": median(values)}
    n = len(values)
    avg = mean(values)
    if n > 1 and avg:
        result["cv_pct"] = round(100 * stdev(values) / avg, 4)
    if n >= 20:
        result["p05"] = percentile(values, 5)
        result["p95"] = p95(values)
    offset = _confidence_offset(n)
    if offset is not None:
        ordered = sorted(values)
        result["median_ci95"] = [ordered[offset], ordered[-1 - offset]]
    return result


def statistics_for_runs(runs):
    return {key: statistics_for(col) for key, col in zip(METRICS, columns(runs), strict=True)}


def cache_state(runs):
    values = [number(row.get("cached_tokens"), True) for row in runs]
    if not values or all(v is None for v in values):
        return "unknown"
    if None in values:
        return "partial"
    if not any(values):
        return "miss"
    if not all(values):
        return "mixed"
    return "hit"


def warnings_for(data):
    """Derive fixed warning codes from sanitized numbers. No backend prose."""
    groups = data["series"]
    if data.get("demo"):
        return []
    rows = [r for g in groups for r in g["runs"]]
    flags = []
    if any(r.get("finish_reason") == "length" for r in rows):
        flags.append("length")
    if reached_cap(data):
        flags.append("cap")
    if any(r.get("model_check") == "different" for r in rows):
        flags.append("model")
    states = {cache_state(g["runs"]) for g in groups}
    # Two requests can both hit the cache but reuse very different prefixes.
    # Only compare counts directly for prompts with the same reported length.
    depths = {}
    for row in rows:
        prompt = number(row.get("prompt_tokens"), True)
        reused = number(row.get("cached_tokens"), True)
        if prompt and reused is not None:
            depths.setdefault(prompt, set()).add(reused)
    if (
        "mixed" in states
        or "partial" in states
        or len(states) > 1
        or any(len(d) > 1 for d in depths.values())
    ):
        flags.append("cache_differs")
    if data.get("no_cache_prompt"):
        if any(number(r.get("cached_tokens"), True) for r in rows):
            flags.append("cache_ignored")
        elif states != {"miss"}:
            flags.append("cache_unconfirmed")
    elif states == {"hit"}:
        flags.append("cached")
    if data.get("workload") == "custom":
        flags.append("private")
    if data.get("workload") == "long":
        target = number(data.get("input_tokens"), True)
        if target and any((number(r.get("prompt_tokens"), True) or 0) < target * 0.9 for r in rows):
            flags.append("input_short")
    if any(g.get("legacy") is True for g in groups):
        flags.append("legacy")
    if len({g.get("source_order") for g in groups if type(g.get("source_order")) is str}) > 1:
        flags.append("orders")
    if len({number(g.get("sample_interval")) for g in groups}) > 1:
        flags.append("sampling_differs")
    if any(len(g["runs"]) < 6 for g in groups):
        flags.append("few")
    if any(
        (statistics_for(col) or {}).get("cv_pct", 0) >= CV_WARNING
        for g in groups
        for col in columns(g["runs"], ("ttft_ms", "elapsed_ms", "tokens_per_second"))
    ):
        flags.append("variable")
    if any(w.get("samples") == 0 for g in groups for w in g.get("windows", ())):
        flags.append("sampling")
    return flags


def _choice(value, choices):
    if type(value) is str and value in choices:
        return value
    raise BenchError("Invalid report setting.", "报告设置无效。")


def validate_width(width, runs):
    if type(width) is not int or not 1 <= width <= min(MAX_CONCURRENCY, runs):
        raise BenchError(
            "Concurrency must be 1–16 and no greater than the measured request count.",
            "并发数须为 1 到 16，且不能超过正式请求数。",
        )


def _windows(raw, rows, width):
    """Validate wave boundaries before deriving time-weighted aggregates."""
    error = BenchError("Invalid measurement windows.", "测量时间段无效。")
    if type(raw) is not list or len(raw) != math.ceil(len(rows) / width):
        raise error
    windows = []
    for i, win in enumerate(raw):
        batch = rows[i * width : (i + 1) * width]
        if type(win) is not dict or number(win.get("requests"), True) != len(batch):
            raise error
        elapsed = number(win.get("elapsed_ms"))
        if not elapsed or round(elapsed, 6) < max(r["elapsed_ms"] for r in batch):
            raise error
        item = {"requests": len(batch), "elapsed_ms": round(elapsed, 6)}
        num = number(win.get("samples"), True)
        if num is not None:
            item["samples"] = num
            for key in SENSORS:
                if not num and key != "cpu_pct":
                    continue
                val = number(win.get(key))
                if val is not None and (not key.endswith("_pct") or val <= 100):
                    item[key] = round(val, 6)
        windows.append(item)
    return windows


def aggregate(rows, windows):
    """Rates use total wall time of measured waves. Warm-ups and idle gaps are excluded."""
    seconds = sum(w["elapsed_ms"] for w in windows) / 1000
    counts = [row["completion_tokens"] for row in rows]
    tokens = sum(counts) if None not in counts else None
    out = {"measured_seconds": round(seconds, 9), "requests_per_second": round(len(rows) / seconds, 6)}
    if tokens is not None:
        out["aggregate_tokens_per_second"] = round(tokens / seconds, 6)
    if any("samples" in w for w in windows):
        out["samples"] = sum(w.get("samples", 0) for w in windows)
    for key in SENSORS:
        if not all(key in w for w in windows):
            continue
        if key == "vram_peak_mib":
            out[key] = max(w[key] for w in windows)
            continue
        integral = sum(w[key] * w["elapsed_ms"] / 1000 for w in windows)
        out[key] = round(integral / seconds, 6)
        if key.endswith("_watts") and round(integral, 6) > 0:
            source = key.split("_")[0]
            out[source + "_joules"] = round(integral, 6)
            if tokens is not None:
                out[source + "_tokens_per_joule"] = round(tokens / integral, 6)
    return out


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
    if type(series) is not list or not 1 <= len(series) <= len(LETTERS):
        raise error
    width = data.get("concurrency", 1)
    backend = "demo" if data["demo"] else _choice(data.get("backend", "openai"), PORTS)
    workload = _choice(data.get("workload", "paper"), WORKLOADS)
    cache_off = data.get("no_cache_prompt", False)
    context = data.get("num_ctx")
    validate_options(backend, cache_off, context)
    size = input_size(workload, data.get("input_tokens"))
    groups = []
    for letter, group in zip(LETTERS, series, strict=False):
        rows = group.get("runs") if type(group) is dict else None
        if type(rows) is not list or not 1 <= len(rows) <= 50:
            raise error
        validate_width(width, len(rows))
        cleaned = [sample(row) for row in rows]
        strict, interval = group.get("strict_model", False), group.get("sample_interval")
        if type(strict) is not bool or (strict and any(r.get("model_check") != "match" for r in cleaned)):
            raise error
        if interval is not None:
            validate_interval(interval)
        if not data["demo"]:
            for row in cleaned:
                row.setdefault("finish_reason", "unknown")
                row.setdefault("model_check", "unknown")
                count = row["completion_tokens"]
                row["hit_output_cap"] = None if count is None else count >= limit
        result = {
            "label": letter,
            "runs": cleaned,
            "statistics": statistics_for_runs(cleaned),
            "sample_interval": interval,
            "strict_model": strict,
        }
        if group.get("legacy") is True:
            result["legacy"] = True
        if "source_order" in group:
            result["source_order"] = _choice(group["source_order"], ORDERS)
        result["cache_state"] = cache_state(cleaned)
        result["length_count"] = sum(row.get("finish_reason") == "length" for row in cleaned)
        if "windows" in group or width > 1:
            windows = _windows(group.get("windows"), cleaned, width)
            result.update(windows=windows, aggregate=aggregate(cleaned, windows))
        groups.append(result)
    report = {
        "version": __version__,
        "demo": data["demo"],
        "backend": backend,
        "workload": workload,
        "order": _choice(data.get("order", "grouped"), (*ORDERS, "separate", "history")),
        "warmups": warmups,
        "max_tokens": limit,
        "concurrency": width,
        "input_tokens": size,
        "num_ctx": context,
        "no_cache_prompt": cache_off,
        "series": groups,
    }
    report["warnings"] = warnings_for(report)
    return report
