# Changes

## 0.3.0

### Measurements

- Keep explicit length limits even when the response ends below the configured output cap or omits token counts. Show model ID checks, cached tokens and newly evaluated prompt tokens separately.
- Select from one list, pin model numbers or use a private file of exact IDs. Optional strict verification stops on a missing or mismatched response ID.
- Benchmark up to eight models and 16 concurrent requests per measured batch. Compare single-request latency with aggregate wall-clock throughput. Stop all active reads on cancellation, including stalled Windows reads.
- Add long synthetic input, a native Ollama context setting, a llama.cpp cache-off request and private UTF-8 tasks.
- Optional CPU, GPU, VRAM and power sampling with separate CPU package and GPU energy estimates. Unsupported data stays unavailable.

### Reports and distribution

- Offline history charts for 2–8 saved series, CV, median confidence intervals and P5/P95. Compatible 0.2.0 runs can be imported with missing counters marked unknown.
- Preserve test settings when switching desktop languages. New desktop controls cover batch selection, live monitoring, offline history and diagnostic details.
- Export fixed status fields, settings and optional resource summaries. CSV includes repeated per-batch and per-series values. Reports omit model names, task text and response text.
- Add Linux, macOS and Windows CI, a portable Windows x64 ZIP with CPython and Tk, and release checks for the single-file app, source package and wheel.

## 0.2.0

### Benchmarking

- Native Ollama streaming joins the OpenAI-compatible client. Built-in tasks cover English, Chinese and Python.
- Optional AB/BA ordering, request deadlines, cancellation and offline comparison of saved measurements.
- The timer ignores whitespace-only text and separate reasoning fields. Reports distinguish end-to-end throughput from server-timed generation where available.

### Interfaces and reports

- Optional Tk desktop, Chinese and English interfaces and an additional Windows launcher.
- Responsive standalone HTML with ranges, per-run values, comparison charts and P95 for 20 or more runs.
- Optional CSV, JSON on stdout and a portable single-file build.
- KV cache estimates, manual memory budgets and a no-probe mode.

### Privacy and compatibility

- Model IDs are hidden by default. To see the names that `models` previously printed automatically, use `--show-ids` in a private terminal.
- Optional interactive local authentication for the OpenAI-compatible CLI. Keys are never accepted as command-line values.
- Stricter numeric export validation, generic argument errors, restricted report creation and rollback on write failure.
- Existing HTML and JSON files remain untouched. `compare` accepts real runs produced by this version. Differences in timing and available counters can affect comparisons with older reports.

## 0.1.0

- Initial loopback benchmark, terminal menu, Windows launcher, model weight estimates and anonymous HTML and JSON reports.
