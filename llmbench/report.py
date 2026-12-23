"""Standalone report with positional labels and numeric fields only."""

from math import isfinite
from statistics import median

# Key, label, decimal places, preferred direction (0 = context only).
_FIELDS = (
    ("ttft_ms", "First text (ms)", 2, -1),
    ("elapsed_ms", "Total (ms)", 2, -1),
    ("completion_tokens", "Output tokens", 0, 0),
    ("tokens_per_second", "End-to-end (tok/s)", 2, 1),
)

_HEAD = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>LocalLLM-Bench · Inference report</title>
<style>
*{box-sizing:border-box}
body{margin:0;background:#f2f6f7;color:#152e43;font:15px/1.5 system-ui,sans-serif}
main{width:min(960px,94%);margin:5vh auto}
header,footer,.meta{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap}
header{color:#08665f;font-weight:750;border-bottom:1px solid #c9d7dd;padding-bottom:14px}
header b{font-size:12px;padding:4px 11px;background:#d6eeea;border-radius:20px}
header b.demo{background:#ffead0;color:#7a400c}
h1{font-size:clamp(26px,4vw,36px);letter-spacing:-.04em;margin:28px 0 2px}
h2{font-size:18px;letter-spacing:-.025em;margin:24px 0 8px}
p,.meta,footer{font-size:13px;color:#465f70;margin:8px 0}
.meta{justify-content:flex-start;column-gap:22px}
section{overflow:auto;background:white;border-radius:12px;border:1px solid #d5e0e5}
table{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums;white-space:nowrap}
th,td{padding:10px 14px;text-align:right;border-top:1px solid #e5ecee}
thead th{font-weight:550;font-size:13px;background:#f9fbfc;color:#425c6c;border:0}
th:first-child{text-align:left}
tbody th{color:#07675f;font-size:14px}
.summary td{font-weight:650;font-size:17px}
.delta td,.delta th{background:#f1faf9;font-size:14px}
.good{color:#006958}.bad{color:#9e451d}
footer{padding-top:12px;border-top:1px solid #c9d7dd;margin-top:24px}
@media print{body{background:white}main{width:100%;margin:0}section{overflow:visible}
th,td{padding:6px}tr,h2{break-inside:avoid}h2{break-after:avoid}}
</style></head><body><main><header>LocalLLM-Bench"""


def _number(value, integer=False):
    """Reject bool, strings, special floats, huge values and custom formatters."""
    if type(value) is int or (not integer and type(value) is float):
        if 0 <= value <= 10**12 and isfinite(value):
            return value
    return None


def _cells(values):
    parts = []
    for value, (_, _, decimals, _) in zip(values, _FIELDS):
        if value is None:
            text = "N/A"
        elif not decimals:
            text = f"{value:,.1f}".removesuffix(".0")
        else:
            text = f"{value:,.{decimals}f}"
        parts.append(f"<td>{text}</td>")
    return "".join(parts)


def _change(a, b):
    cells = []
    for left, right, (_, _, _, direction) in zip(a, b, _FIELDS):
        if not left or right is None or not isfinite(100 * right / left):
            cells.append("<td>N/A</td>")
            continue
        change = right / left - 1
        score = change * direction
        color = "good" if score > 0 else "bad" if score < 0 else ""
        cells.append(f'<td class="{color}">{change:+.1%}</td>')
    return '<tr class="delta"><th scope="row">B vs A</th>' + "".join(cells) + "</tr>"


def _table(title, first, rows, kind):
    heads = "".join(f'<th scope="col">{label}</th>' for _, label, _, _ in _FIELDS)
    return (
        f'<h2 id="{kind}">{title}</h2><section><table aria-labelledby="{kind}" class="{kind}">'
        f'<thead><tr><th scope="col">{first}</th>{heads}</tr></thead>'
        f'<tbody>{"".join(rows)}</tbody></table></section>'
    )


def render(report: dict) -> str:
    """Render a trusted report shape without copying any free-form values to HTML."""
    series = report["series"]
    if not 1 <= len(series) <= 2 or any(not group["runs"] for group in series):
        raise ValueError("Expected one or two non-empty series.")
    demo = report.get("demo") is True
    badge = '<b class="demo">Synthetic demo</b>' if demo else "<b>Local run</b>"
    parts = [_HEAD, badge, "</header><h1>Inference report</h1>"]
    if demo:
        parts.append("<p>All values are synthetic. No hardware was measured.</p>")
    parts.append('<div class="meta">')
    for key, label in (("max_tokens", "Output limit"), ("warmups", "Warm-ups per series")):
        value = _number(report.get(key), integer=True)
        if value is not None:
            parts.append(f"<span>{label} &nbsp;<strong>{value:,}</strong></span>")
    parts.append("</div>")

    summary, runs, centers = [], [], []
    for letter, group in zip("AB", series):
        rows = []
        for index, run in enumerate(group["runs"], 1):
            values = [_number(run.get(key), decimals == 0) for key, _, decimals, _ in _FIELDS]
            rows.append(values)
            runs.append(f'<tr><th scope="row">{letter} · {index:02d}</th>{_cells(values)}</tr>')
        center = [median(col) if None not in col else None for col in zip(*rows)]
        centers.append(center)
        summary.append(f'<tr><th scope="row">{letter}</th>{_cells(center)}</tr>')
    if len(centers) == 2:
        summary.append(_change(*centers))
    parts.append(_table("Median results", "Series", summary, "summary"))
    if len(centers) == 2:
        parts.append("<p>Changes are relative to A. Lower latency and higher throughput are better.</p>")
    parts.append(_table("Measured runs", "Run", runs, "runs"))
    parts.append(
        "<p>First text (TTFT) measures the delay until the first non-empty text chunk. "
        "Throughput uses server-reported output tokens divided by total time, including TTFT. "
        "Warm-ups are excluded.</p>"
        "<p>N/A marks unavailable values or an undefined comparison. Medians require a value "
        "for every measured run.</p>"
        "<footer><strong>LocalLLM-Bench</strong><span>Offline report · Model names omitted</span>"
        "</footer></main></body></html>"
    )
    return "".join(parts)
