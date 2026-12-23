# Changes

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
