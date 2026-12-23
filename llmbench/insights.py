"""Language-aware measurement details shared across CLI, Tk and static HTML."""

from .labels import COLUMNS, SENSOR_LABELS, WARNINGS, name, translator
from .metrics import (
    CACHE_METRICS,
    LETTERS,
    METRICS,
    cache_state,
    centers,
    number,
    statistics_for_runs,
    warnings_for,
)


def fmt(value, digits=2):
    if number(value) is None:
        return "N/A"
    return f"{value:.{digits}f}" if digits else f"{value:g}"


def warnings(data, lang):
    codes = warnings_for(data)
    if "length" in codes and "cap" in codes:
        codes.remove("cap")
    return [WARNINGS[code][lang == "zh"] for code in codes]


def live_text(values, lang):
    labels_now = {"vram_used_mib": ("VRAM MiB", "当前显存 MiB"), **SENSOR_LABELS}
    return "    ".join(
        f"{labels[lang == 'zh']} {fmt(values[k], 1)}" for k, labels in labels_now.items() if k in values
    )


def diagnostics(group, lang):
    t = translator(lang)
    rows = group["runs"]
    truncated = sum(r.get("finish_reason") == "length" for r in rows)
    unspecified = sum(r.get("finish_reason") not in ("length", "stop") for r in rows)
    checks = [r.get("model_check", "unknown") for r in rows]
    check = (
        "different" if "different" in checks else "match" if all(c == "match" for c in checks) else "unknown"
    )
    cached, evaluated = centers(rows, CACHE_METRICS)
    cap = sum(r.get("hit_output_cap") is True for r in rows)
    cap_text = f"{cap}/{len(rows)}" if all(type(r.get("hit_output_cap")) is bool for r in rows) else "N/A"
    return [
        (t("Truncated", "截断"), f"{truncated}/{len(rows)}"),
        (t("At output cap", "达到输出上限"), cap_text),
        (t("Unknown finish", "结束未知"), f"{unspecified}/{len(rows)}"),
        (t("Model ID", "模型核对"), name(check, lang)),
        (
            t("Strict ID", "严格核验"),
            t("On", "开启") if group.get("strict_model") is True else t("Off", "关闭"),
        ),
        (t("Prompt tokens", "输入 token 数"), fmt(centers(rows, ("prompt_tokens",))[0], 0)),
        (t("Cache", "缓存"), name(cache_state(rows), lang)),
        (t("Cached tokens", "命中 token"), fmt(cached, 0)),
        (t("Evaluated tokens", "新处理 token"), fmt(evaluated, 0)),
    ]


def rates(group, lang):
    if "aggregate" not in group:
        return []
    t = translator(lang)
    agg = group["aggregate"]
    items = [
        (t("Measured s", "计时秒数"), fmt(agg.get("measured_seconds"), 3)),
        (t("Requests/s", "请求/秒"), fmt(agg.get("requests_per_second"))),
        (t("Aggregate tok/s", "总吞吐 tok/s"), fmt(agg.get("aggregate_tokens_per_second"))),
    ]
    if "samples" in agg:
        items.append((t("Interval (s)", "采样间隔（秒）"), fmt(group.get("sample_interval"), 2)))
        items.append((t("Active samples", "运行中采样数"), fmt(agg["samples"], 0)))
        items.extend((label[lang == "zh"], fmt(agg.get(key))) for key, label in SENSOR_LABELS.items())
    return items


def stability(runs, lang):
    stats = statistics_for_runs(runs)
    for i, key in enumerate(METRICS):
        if key == "completion_tokens":
            continue
        entry = stats[key] or {}
        interval = entry.get("median_ci95")
        text = f"{fmt(interval[0])} – {fmt(interval[1])}" if interval else "N/A"
        yield COLUMNS[lang][i], fmt(entry.get("cv_pct")), text, fmt(entry.get("p05")), fmt(entry.get("p95"))


def details(data, lang):
    """Plain-text detail pane for the interactive and desktop interfaces."""
    t = translator(lang)
    for text in warnings(data, lang):
        yield "! " + text
    if data["demo"]:
        return
    for letter, group in zip(LETTERS, data["series"], strict=False):
        yield f"\n{letter}  ·  " + t(f"{len(group['runs'])} requests", f"{len(group['runs'])} 次请求")
        for parts in (diagnostics(group, lang), rates(group, lang)):
            for i in range(0, len(parts), 3):
                yield "   ".join(f"{key} {value}" for key, value in parts[i : i + 3])
        for title, cv, ci, p05, p95 in stability(group["runs"], lang):
            yield (
                f"{title}   CV(%) {cv}   "
                + t("Median 95% CI", "中位数 95% 区间")
                + f" {ci}   P5 {p05}   P95 {p95}"
            )
    if any("samples" in g.get("aggregate", {}) for g in data["series"]):
        yield t(
            "System-wide estimates. Missing power or token counts suppress efficiency.",
            "监控为系统级估算，功率或 token 数缺失时不计算能效。",
        )
