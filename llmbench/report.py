"""Standalone HTML. Only fixed labels and validated numbers reach the document."""

from importlib.resources import files

from . import __version__, insights
from .labels import COLUMNS, name, translator
from .metrics import (
    CACHE_METRICS,
    LETTERS,
    SERVER_METRICS,
    centers,
    columns,
    has_server_metrics,
    number,
    p95,
    relative_change,
)

_HEAD = """<!doctype html>
<html lang="{}"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<meta name="referrer" content="no-referrer">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>LocalLLM-Bench · {}</title><style>"""
_BRAND = """</style></head><body><main><header><div class="brand">
<span class="logo" aria-hidden="true"><i></i><i></i><i></i></span>LocalLLM-Bench</div>"""


def _format(value, digits=2):
    if value is None:
        return "N/A"
    if digits == 0:
        return f"{value:,.1f}".removesuffix(".0")
    return f"{value:,.{digits}f}"


def _cells(values):
    return "".join(f"<td>{_format(v, d)}</td>" for v, d in zip(values, (2, 2, 0, 2), strict=True))


def _change(a, b, t, letter="B"):
    cells = []
    for left, right, direction in zip(a, b, (-1, -1, 0, 1), strict=True):
        change = relative_change(left, right)
        if change is None:
            cells.append("<td>N/A</td>")
            continue
        score = change * direction
        color = "good" if score > 0 else "bad" if score < 0 else ""
        cells.append(f'<td class="{color}">{change:+.1%}</td>')
    title = t(f"{letter} vs A", f"{letter} 相对 A")
    return f'<tr class="delta"><th scope="row">{title}</th>' + "".join(cells) + "</tr>"


def _table(title, first, rows, kind, lang, headings=None):
    headers = headings or COLUMNS[lang]
    heads = "".join(f'<th scope="col">{label}</th>' for label in headers)
    labels = "".join(f"--col{i}:'{label}';" for i, label in enumerate(headers))
    return (
        f'<h2 id="{kind}">{title}</h2><div class="sheet" style="{labels}"><table aria-labelledby="{kind}" class="{kind}">'
        f'<thead><tr><th scope="col">{first}</th>{heads}</tr></thead>'
        f"<tbody>{''.join(rows)}</tbody></table></div>"
    )


def _difference(index, values, t):
    if None in values:
        return t("Missing server counts", "服务未提供完整计数")
    if len(values) == 1:
        return t("Median and observed range", "中位数与实测范围")
    if len(values) > 2:
        spread = _format(max(values) - min(values))
        unit = "tok/s" if index == 3 else "ms"
        return t(f"Median spread · {spread} {unit}", f"中位数极差 · {spread} {unit}")
    delta = values[1] - values[0]
    if abs(delta) < 0.005:
        return t("Same median to two decimals", "中位数保留两位小数时相同")
    amount = _format(abs(delta))
    if index == 0:
        return (
            t(f"B starts {amount} ms earlier", f"B 提前 {amount} ms 显示正文")
            if delta < 0
            else t(f"B starts {amount} ms later", f"B 晚 {amount} ms 显示正文")
        )
    if index == 1:
        return (
            t(f"B takes {amount} ms less", f"B 少用 {amount} ms")
            if delta < 0
            else t(f"B takes {amount} ms longer", f"B 多用 {amount} ms")
        )
    return (
        t(f"B gains {amount} tok/s", f"B 每秒多完成 {amount} token")
        if delta > 0
        else t(f"B loses {amount} tok/s", f"B 每秒少完成 {amount} token")
    )


def _cards(medians, samples, t):
    parts = ['<div class="cards">']
    for index, title, unit in [
        (0, t("First text", "首段正文"), "ms"),
        (1, t("Total time", "总耗时"), "ms"),
        (3, t("End-to-end", "端到端速度"), "tok/s"),
    ]:
        values = [row[index] for row in medians]
        high = max((v or 0 for v in values), default=0) or 1
        hint = t("Higher is better", "越高越好") if index == 3 else t("Lower is better", "越低越好")
        parts.append(f'<section class="card"><div class="row"><h3>{title}</h3><small>{hint}</small></div>')
        for label, value, sample in zip(LETTERS, values, samples, strict=False):
            width = (value or 0) / high * 100
            text = "N/A" if value is None else f"{_format(value)} <em>{unit}</em>"
            parts.append(
                f'<div class="scale {label.lower()}"><b>{label}</b>'
                f'<span class="track" aria-hidden="true"><i style="width:{width:.2f}%"></i></span>'
                f"<strong>{text}</strong></div>"
            )
            if value is not None:
                low, upper = min(sample[index]), max(sample[index])
                info = f"{_format(low)} – {_format(upper)}"
            else:
                info = "N/A"
            parts.append(f'<div class="range">{t("Range", "范围")} &nbsp; {info}</div>')
        parts.append(f"<p>{_difference(index, values, t)}</p></section>")
    return "".join(parts) + "</div>"


def _trend(medians, lang):
    """Zero-based median trend lines in the caller's explicit selection order."""
    t = translator(lang)
    parts = ['<div class="cards trends">']
    for i in (0, 1, 3):
        values = [row[i] for row in medians]
        parts.append(f'<section class="trend"><h3>{COLUMNS[lang][i]}</h3>')
        if None in values:
            parts.append(f"<p>{t('Incomplete series', '数据不全')} · N/A</p></section>")
            continue
        top = max(values) or 1
        points = [(12 + 256 * j / (len(values) - 1), 81 - 70 * v / top) for j, v in enumerate(values)]
        line = " ".join(f"{x:.2f},{y:.2f}" for x, y in points)
        parts.append(
            '<svg viewBox="0 0 280 108" aria-hidden="true">'
            '<path d="M12 11H268 M12 46H268 M12 81H268" stroke="#d8e2eb"/>'
            f'<polyline points="{line}" fill="none" stroke="currentColor" stroke-width="2.5"/>'
        )
        for letter, (x, y) in zip(LETTERS, points, strict=False):
            parts.append(
                f'<circle cx="{x:.2f}" cy="{y:.2f}" r="4" fill="currentColor"/>'
                f'<text x="{x:.2f}" y="101" text-anchor="middle">{letter}</text>'
            )
        delta = relative_change(values[0], values[-1])
        change = "N/A" if delta is None else f"{delta:+.1%}"
        parts.append(
            f'</svg><div class="endpoints"><span>{_format(values[0])} → {_format(values[-1])}</span>'
            f"<strong>{change}</strong></div></section>"
        )
    return "".join(parts) + "</div>"


def _detail_sections(series, lang):
    t = translator(lang)
    diagnostics, performance, stats, requests = [], [], [], []
    monitored = False
    for letter, group in zip(LETTERS, series, strict=False):
        rows = group["runs"]
        for target, pairs in (
            (diagnostics, insights.diagnostics(group, lang)),
            (performance, insights.rates(group, lang)),
        ):
            if pairs:
                details = "".join(f"<div><dt>{key}</dt><dd>{value}</dd></div>" for key, value in pairs)
                target.append(
                    f'<div class="band"><b class="{letter.lower()}">{letter}</b><dl>{details}</dl></div>'
                )
        monitored |= "samples" in group.get("aggregate", {})
        for metric, *values in insights.stability(rows, lang):
            cells = "".join(f"<td>{value}</td>" for value in values)
            stats.append(f'<tr><th scope="row">{letter} · {metric}</th>{cells}</tr>')
        for n, row in enumerate(rows, 1):
            stop, model = (
                name(row.get("finish_reason", "unknown"), lang),
                name(row.get("model_check", "unknown"), lang),
            )
            cache, fresh = (_format(number(row.get(k), True), 0) for k in CACHE_METRICS)
            requests.append(
                f'<tr><th scope="row">{letter} · {n:02d}</th><td>{stop}</td><td>{model}</td>'
                f"<td>{cache}</td><td>{fresh}</td></tr>"
            )
    parts = [f"<h2>{t('Response checks', '响应核验')}</h2>", *diagnostics]
    if performance:
        parts.extend([f"<h2>{t('Throughput and resources', '吞吐与资源')}</h2>", *performance])
        parts.append(
            t(
                "<p>Aggregate throughput uses the total wall time of measured request batches.</p>",
                "<p>总吞吐按各批正式请求的实际用时计算，不计预热和批次间隔。</p>",
            )
        )
    if monitored:
        parts.append(
            t(
                "<p>System-wide estimates include other processes. Power and efficiency require active samples.</p>",
                "<p>系统级估算包含其他进程的开销，功耗和能效需要运行中采样。</p>",
            )
        )
    parts.append(
        _table(
            t("Stability", "稳定性"),
            t("Metric", "指标"),
            stats,
            "stability",
            lang,
            ("CV (%)", t("Median 95% CI", "中位数 95% 区间"), "P5", "P95"),
        )
    )
    parts.append(
        t(
            "<p>Sample CV uses at least 2 observations. The median interval assumes independent observations (6+). P5 and P95 require 20.</p>",
            "<p>样本变异系数至少需要 2 次观测，中位数区间假设观测独立且至少 6 次，P5 和 P95 至少需要 20 次。</p>",
        )
    )
    parts.append(
        _table(
            t("Response details", "逐轮响应明细"),
            t("Run", "轮次"),
            requests,
            "checks",
            lang,
            (
                t("Finish", "结束原因"),
                t("Model ID", "模型核对"),
                t("Cached tokens", "命中 token"),
                t("Evaluated tokens", "新处理 token"),
            ),
        )
    )
    return "".join(parts)


def render(report, lang="en"):
    lang = "zh" if lang == "zh" else "en"
    t = translator(lang)
    series = report["series"]
    if not 1 <= len(series) <= len(LETTERS) or any(not 1 <= len(group["runs"]) <= 50 for group in series):
        raise ValueError("Expected 1–8 non-empty series.")
    demo = report.get("demo") is True
    trend = report.get("order") == "history" and len(series) > 1
    title = t("Performance history", "历史成绩趋势") if trend else t("Inference report", "本机推理性能报告")
    css = files("llmbench").joinpath("report.css").read_text(encoding="utf-8")
    parts = [_HEAD.format(t("en", "zh-CN"), title), css, _BRAND]
    if demo:
        parts.append(f'<b class="chip demo">{t("Synthetic demo", "模拟数据")}</b>')
    else:
        parts.append(f'<b class="chip">{t("Local run", "本机实测")}</b>')
    parts.append(f"</header><h1>{title}</h1>")
    if demo:
        parts.append(
            t(
                "<p>All values are synthetic. No hardware was measured.</p>",
                "<p>以下为模拟数据，未测试任何真实硬件或模型。</p>",
            )
        )
    if report.get("order") == "separate" or trend:
        parts.append(
            t(
                "<p>Compared from saved runs. Check that the hardware and backend settings match.</p>",
                "<p>本次对比来自已保存的结果。请确认硬件和后端配置一致。</p>",
            )
        )
    metadata = [
        (t("API", "接口"), name("demo" if demo else report.get("backend"), lang)),
        (t("Workload", "测试任务"), name(report.get("workload"), lang)),
        (t("Output limit", "输出上限"), _format(number(report.get("max_tokens"), True), 0)),
        (t("Warm-ups", "每组预热"), _format(number(report.get("warmups"), True), 0)),
        (
            t("Measured runs", "正式轮数"),
            " · ".join(f"{letter} × {len(g['runs'])}" for letter, g in zip(LETTERS, series, strict=False)),
        ),
    ]
    if len(series) > 1:
        metadata.append((t("Order", "顺序"), name(report.get("order"), lang)))
    if not demo:
        metadata.append((t("Concurrency", "并发数"), _format(number(report.get("concurrency", 1), True), 0)))
        cache = (
            t("Off requested", "请求关闭")
            if report.get("no_cache_prompt") is True
            else t("Server default", "服务默认")
        )
        metadata.append((t("Prompt cache", "提示词缓存"), cache))
        for key, label in (
            ("input_tokens", t("Target input", "目标输入")),
            ("num_ctx", t("Context", "上下文窗口")),
        ):
            if number(report.get(key), True) is not None:
                metadata.append((label, _format(report[key], 0)))
    parts.append("<dl>" + "".join(f"<div><dt>{k}</dt><dd>{v}</dd></div>" for k, v in metadata) + "</dl>")
    notes = insights.warnings(report, lang)
    if notes:
        parts.append('<ul class="notices">' + "".join(f"<li>{note}</li>" for note in notes) + "</ul>")

    summary, runs, medians, samples, tails = [], [], [], [], []
    for letter, group in zip(LETTERS, series, strict=False):
        data = group["runs"]
        cols = list(columns(data))
        samples.append(cols)
        center = centers(data)
        medians.append(center)
        label = f'<th class="{letter.lower()}" scope="row">{letter}</th>'
        summary.append(f"<tr>{label}{_cells(center)}</tr>")
        if len(data) >= 20:
            tails.append(f"<tr>{label}{_cells([p95(col) for col in cols])}</tr>")
        for index, values in enumerate(zip(*cols, strict=True), 1):
            runs.append(
                f'<tr><th scope="row" class="{letter.lower()}">{letter} · {index:02d}</th>{_cells(values)}</tr>'
            )
    if trend:
        parts.append(
            t(
                "<p>A → last follows your selected order. Each chart starts at zero.</p>",
                "<p>从 A 开始按所选顺序展示，各图纵轴从零起算。</p>",
            )
        )
        parts.append(_trend(medians, lang))
    else:
        parts.append(_cards(medians, samples, t))
    for letter, row in zip(LETTERS[1:], medians[1:], strict=False):
        summary.append(_change(medians[0], row, t, letter))
    parts.append(_table(t("Median results", "中位数对比"), t("Series", "组别"), summary, "summary", lang))
    if len(medians) >= 2:
        parts.append(
            t(
                "<p>Changes are relative to A. Check output lengths before comparing total time.</p>",
                "<p>变化百分比以 A 为基准。比较总耗时时，请同时核对输出长度。</p>",
            )
        )
    if has_server_metrics(series):
        parts.append(f"<h2>{t('Server measurements · medians', '服务端测量 · 中位数')}</h2><dl>")
        for letter, group in zip(LETTERS, series, strict=False):
            prompt, decode = centers(group["runs"], SERVER_METRICS)
            parts.append(
                f"<div><dt>{letter} · {t('Prompt tokens', '输入 token 数')}</dt><dd>{_format(prompt, 0)}</dd></div>"
            )
            parts.append(
                f"<div><dt>{letter} · {t('Decode (tok/s)', '解码 (tok/s)')}</dt><dd>{_format(decode)}</dd></div>"
            )
        parts.append(
            t(
                "</dl><p>Decode speed uses backend generation time. Prompt counts can depend on caching.</p>",
                "</dl><p>解码速度使用后端报告的生成耗时。缓存可能影响输入 token 计数。</p>",
            )
        )
    if not demo:
        parts.append(_detail_sections(series, lang))
    if tails:
        parts.append(_table(t("95th percentile", "第 95 百分位数"), t("Series", "组别"), tails, "p95", lang))
        parts.append(
            t(
                "<p>Nearest rank, shown for series with at least 20 runs.</p>",
                "<p>使用最近秩法，仅显示至少有 20 轮的组别。</p>",
            )
        )
    parts.append(_table(t("Measured runs", "逐轮结果"), t("Run", "轮次"), runs, "runs", lang))
    parts.append(
        t(
            '<div class="notes"><p>First text (TTFT) measures the delay until the first non-whitespace content. '
            "End-to-end rate divides server-reported output tokens by total time, including TTFT. Warm-ups are excluded.</p>"
            "<p>N/A marks unavailable values or an undefined comparison. Medians require a value for every run.</p></div>",
            '<div class="notes"><p>首段正文延迟（TTFT）计时至首段含非空白字符的正文。端到端速度为服务返回的输出 token 数除以总耗时，'
            "包含首段等待时间。预热轮不参与统计。</p><p>N/A 表示数据缺失或无法比较。任一轮缺少某项数值时，不计算该项中位数。</p></div>",
        )
    )
    footer = t("Offline report · Model names omitted", "离线报告 · 不含模型名")
    parts.append(
        f"<footer><strong>LocalLLM-Bench {__version__}</strong><span>{footer}</span></footer></main></body></html>"
    )
    return "".join(parts)
