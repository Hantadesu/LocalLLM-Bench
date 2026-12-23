# How to read the measurements

[Start here](../README.md) · [中文指南](../README.zh-CN.md)

## A repeatable comparison

1. Choose two chat models, ideally quantizations of the same model. Keep the context, GPU offload, power settings and concurrent load as similar as possible.
2. Run the same built-in workload with the same output cap. Start with one warm-up and five measured runs. Inspect output counts. A model that stops sooner may finish faster because it generated less text.
3. Repeat with the order reversed. Compare medians and the range of individual observations. If both models can stay loaded, try `--order alternate`.
4. Save the settings and measurements with `--save`. Keep model identities and any hardware notes separately if you need them later. Review reports before sharing.

### Scheduling

`grouped` runs all warm-ups and measurements for A, then repeats the process for B. `alternate` uses AB, BA, AB… within each phase, restarting at AB for measured runs. With one warm-up and three measured rounds the order is `AB | AB BA AB`. Requests run one at a time. Switching models can cause eviction, reloading or contention. A discarded warm-up cannot guarantee that the model stays resident.

The fixed [prompts](../llmbench/engine.py) use temperature 0. Identical prompts may benefit from a prefix cache. This is a short streaming test. It does not evaluate answer quality, simulate concurrent users or guarantee deterministic output.

## What the timer includes

| Metric | Definition |
| --- | --- |
| First text / `ttft_ms` | Time from request start until the first streamed content string containing a non-whitespace character. Role messages, empty deltas and separate reasoning fields are ignored. |
| Total / `elapsed_ms` | Time from the same start through the final SSE `[DONE]` or native Ollama `done: true` message. |
| Output tokens / `completion_tokens` | Positive integer reported by `usage.completion_tokens` or native `eval_count`. |
| End-to-end / `tokens_per_second` | Output tokens divided by elapsed seconds, including first-text delay. |
| Prompt tokens / `prompt_tokens` | Optional count from `usage.prompt_tokens` or `prompt_eval_count`. Caching can affect what the backend counts. |
| Decode / `decode_tokens_per_second` | Native Ollama `eval_count × 10⁹ / eval_duration` in nanoseconds, or llama.cpp `timings.predicted_n × 1000 / timings.predicted_ms` in milliseconds. Requires valid positive inputs. |

The monotonic client timer starts before local connection setup. It includes client and server overhead, queueing, prompt processing, possible model loads and buffering. Clock readings are taken as lines arrive. A chunk can contain multiple tokens. Inline reasoning inside the content string counts as visible text. Backend token counts can include reasoning tokens and vary by tokenizer.

If an OpenAI-compatible server explicitly rejects `stream_options` or `include_usage` with HTTP 400 or 422, the client retries that request once without the option. Only the successful attempt contributes to the measured time. Failed requests, abnormal endings, truncated streams without a terminal marker and streams without visible text stop the batch. No partial benchmark is exported.

The socket has a connection timeout. After connecting, a timer interrupts stalled responses even if the server keeps sending heartbeats. The timeout applies to each attempt separately. The client also bounds model lists and individual stream lines to 1 MiB, a complete stream to 64 MiB and a split SSE JSON event to 1 MiB and 64 pieces.

## Statistics and export

A group contains only measured runs, in the order sent for that model. The HTML report displays the median for each metric, the min–max range for the charts, and individual client measurements. An even sample count uses the mean of the two middle values. The rate median is calculated across per-run rates. A/B changes use `(B / A − 1) × 100%`. A zero baseline yields `N/A`.

For at least 20 measurements, P95 uses rank `ceil(0.95 × n)` in ascending order, counting from 1. This represents a slow run for latency and a fast run for throughput. With fewer than 20 samples the nearest-rank P95 would simply be the maximum.

Missing completion counts and end-to-end rates appear as `null` in JSON. Optional server fields are omitted when absent. CSV cells are empty for unavailable values. Every row must have a valid value for a metric before its median or percentile is shown. Mixed availability can therefore show numeric rows alongside an unavailable summary.

| Output | Contents |
| --- | --- |
| `metrics.json` / `--json` | Version, demo flag, backend, named workload, order, warm-up count, output cap and A/B series with numeric rows. The length of each series is the measured run count. |
| `metrics.csv` | One row per measurement. Fixed columns for `series`, `run` and four core metrics, plus both server columns if either is available. The final columns preserve the demo flag, version and test settings. |
| `report.html` | Localized summaries, charts, comparison and run tables. Inline CSS, no JavaScript and no external assets. |

`compare` accepts numbered `run-…` folders from this version only. The client validates and rebuilds the measurement rows, computes rates again and assigns A/B in the chosen order. It refuses incompatible settings or two references to the same series. Separate results can still differ in hardware, cache state, server version, run count or execution order. These reports have no identity or authenticity guarantee.

## Memory

All sizes use GiB, where 1 GiB is 2³⁰ bytes.

```text
weights = billions_of_parameters × 10⁹ × effective_bits_per_weight / (8 × 2³⁰)
KV      = 2 × context_tokens × layers × KV_heads × head_dim × cache_bits × sequences / (8 × 2³⁰)
total   = weights + KV + reserve
room    = budget − total
```

`--kv LAYERS KV_HEADS HEAD_DIM` uses the model's key/value head count. For grouped-query attention this can be much smaller than the query head count. The factor 2 covers equal-width key and value tensors. `--context` is the maximum tokens per sequence. `--parallel` models independent cached sequences only. It does not change benchmark concurrency.

Omitting `--kv` and `--context` excludes cache memory. Full dense attention, sliding windows, hybrid architectures, shared prefixes, cache quantization, padding and allocator behavior can produce different actual memory use. Include model metadata, runtime buffers and other applications in the reserve. Positive room alone cannot guarantee a successful load. Device capacities are reported separately and never added together.
