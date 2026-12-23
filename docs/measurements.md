# How to read the measurements

[Start here](../README.md) · [中文指南](../README.zh-CN.md)

## A repeatable comparison

1. Choose two chat models, ideally quantizations of the same model. Keep the context, GPU offload, power settings and concurrent load as similar as possible.
2. Run the same workload with the same output cap. Start with one warm-up and six measured runs. Inspect output counts and finish reasons. A model that stops sooner may finish faster because it generated less text.
3. Repeat with the order reversed. Compare medians and the range of individual observations. If both models can stay loaded, try `--order alternate`.
4. Save the settings and measurements with `--save`. Keep model identities and any hardware notes separately if you need them later. Review reports before sharing.

### Scheduling

`grouped` finishes all warm-ups and measurements for one model before moving to the next. `alternate` reverses the order within each phase, restarting at A for measured requests. With three models, one warm-up, five measured requests each and concurrency two, the order is `ABC | ABC CBA ABC`. Each measured letter represents two simultaneous requests in the first two batches and one in the last. Warm-ups are serial. Switching models can trigger eviction, reloading or contention.

The [workloads](../llmbench/workloads.py) request temperature 0. Output can still vary. Each concurrent batch submits identical prompts to one model with a bounded thread pool. Queueing, server parallelism, prefix sharing, thread startup and contention affect results. A new batch starts only after all responses in the previous one finish. This measures a burst workload. It does not simulate independent arrivals or grade answer quality.

### Input and model identity

`--workload long` generates a repeatable English passage with a short instruction. A target of 4,096 uses roughly that many common words including the instruction. Actual tokenization, chat templates and truncation vary. Check the returned counts. A missing count or a count below 90% of the target prompts a warning. A separate `--num-ctx` requests an Ollama window of 256 to 1,048,576 tokens. Ensure the model and hardware can support it.

`--prompt-file` sends the entire UTF-8 text including any trailing newline. A leading UTF-8 BOM is removed. Neither text nor a fingerprint is saved. Verify equal input before comparing separate private runs.

Each invocation reads the model list once. Positional numbers can change between invocations. `--pick` works from one snapshot. `--expect-list` compares a SHA-256 token over the backend, loopback port and ordered, filtered IDs. `--model-file` resolves exact IDs against the current list, preserving file order. Reports replace IDs with A–H. For each response, a valid model name equal to the request gives `match`, any different name gives `different`, and no valid name gives `unknown`. `--strict-model` accepts only matches, including warm-ups. A service can report an alias or change the weights behind a name.

## What the timer includes

| Metric | Definition |
| --- | --- |
| First text / `ttft_ms` | Time from request start until the first streamed content string containing a non-whitespace character. Role messages, empty deltas and separate reasoning fields are ignored. |
| Total / `elapsed_ms` | Time from the same start through the final SSE `[DONE]` or native Ollama `done: true` message. |
| Output tokens / `completion_tokens` | Positive integer reported by `usage.completion_tokens` or native `eval_count`. |
| End-to-end / `tokens_per_second` | Output tokens divided by elapsed seconds, including first-text delay. |
| Prompt tokens / `prompt_tokens` | Optional count from `usage.prompt_tokens` or `prompt_eval_count`. Caching can affect what the backend counts. |
| Decode / `decode_tokens_per_second` | Native Ollama `eval_count × 10⁹ / eval_duration` in nanoseconds, or llama.cpp `timings.predicted_n × 1000 / timings.predicted_ms` in milliseconds. Requires valid positive inputs. |
| Finish / `finish_reason` | OpenAI `finish_reason` or native Ollama `done_reason`. Normalized to `stop`, `length` or `unknown`. A `length` signal warns even if the output count is missing or below the cap. |
| Output cap / `hit_output_cap` | True when a reported count reaches or exceeds the requested cap. Missing counts give null. Hitting the cap alone cannot establish the exact stop reason. |
| Cache / `cached_tokens` | Explicit `usage.prompt_tokens_details.cached_tokens`, falling back to llama.cpp `timings.cache_n`. Zero means a reported miss. Missing counts remain unknown. |
| Evaluated / `evaluated_prompt_tokens` | New prompt work reported by llama.cpp `timings.prompt_n`. Do not infer this or a cache hit from an Ollama input count. |

Identical prompts can reuse a cached prefix, even after a warm-up. For example, 58 prompt tokens could include 57 cached tokens and just one newly evaluated token. Compare the counts, especially before interpreting first-text delay. A series can have all hits, all misses, mixed results, partial counters or unknown status. `--no-cache-prompt` sends the nonstandard `cache_prompt=false` field. A request to disable reuse cannot guarantee a cold cache or a cold model. Check the response and server configuration.

The monotonic client timer starts before local connection setup. It includes client and server overhead, queueing, prompt processing, possible model loads and buffering. Clock readings are taken as lines arrive. A chunk can contain multiple tokens. Inline reasoning inside the content string counts as visible text. Backend token counts can include reasoning tokens and vary by tokenizer.

If an OpenAI-compatible server explicitly rejects `stream_options` or `include_usage` with HTTP 400 or 422, the client retries that request once without the option. Per-request latency uses only the successful attempt. The batch clock includes the retry. Failed requests, abnormal endings, streams without a terminal marker and streams without visible text stop the batch and interrupt sibling requests. No partial benchmark is exported. A valid terminal marker with a length limit is retained and flagged.

The socket has a connection timeout. After connecting, a timer interrupts stalled responses even if the server keeps sending heartbeats. The timeout applies to each attempt separately. The client also bounds model lists and individual stream lines to 1 MiB, a complete stream to 64 MiB and a split SSE JSON event to 1 MiB and 64 pieces.

## Throughput and resource monitoring

Each model has its own `windows` array. The timer brackets the submission and completion of each measured batch, including scheduling overhead. The model's `measured_seconds` is the sum of those windows. Warm-ups, other models, pre/post sampling and idle gaps are excluded. Requests/s divides the measured count by this time. Aggregate tok/s divides the sum of all output counts by this time. With missing counts the latter stays unavailable. Individual rates remain useful for assessing the experience of one caller.

Monitoring starts only with `--monitor` or the desktop checkbox. The default 0.5 s wait is in addition to the time needed to obtain a sample. Lower intervals add load. Use the same settings for each candidate and repeat without monitoring to estimate overhead.

| Quantity | Data source and interpretation |
| --- | --- |
| CPU utilization | System ticks from Linux `/proc/stat`, Windows `GetSystemTimes` or macOS host statistics. Linux idle includes I/O wait. |
| GPU utilization, VRAM and power | NVIDIA `nvidia-smi` in fixed system locations on Windows and Linux including WSL. Linux can fall back to AMD DRM and hwmon counters. Utilization is the mean across reporting devices in the selected source. Memory and power are summed. Incomplete device coverage invalidates that field. |
| Peak VRAM | Highest sampled sum of occupied memory in MiB during the measured requests. Brief peaks between samples can be missed. |
| CPU package power | Readable top-level Linux RAPL package counters, differenced in microjoules with a single wrap allowance. Nested zones are excluded. No privilege elevation is attempted. |

Bracketing samples allow a time-weighted average clipped to the actual batch interval. GPU readings use linear interpolation. CPU utilization uses the ratio of busy to total tick deltas summed over the clipped window. Identical adjacent CPU counters add zero ticks. Missing or invalid readings suppress the affected aggregate. Active sample counts exclude readings outside the window. Without an in-window sample, only CPU tick utilization can be reported.

Energy in joules is the sum of power in watts multiplied by measured seconds. Efficiency is total reported output tokens divided by positive joules for that source. CPU package and GPU are separate estimates. They include other activity, omit unmeasured components and do not estimate electricity at the wall.

## Statistics and export

A group contains only measured runs, in submission order for that model. Concurrent completion order can differ. The HTML report displays medians, observed ranges and individual measurements. An even sample count uses the mean of the two middle values. The rate median is calculated across per-run rates. Changes against A use `(value / A − 1) × 100%`. A zero baseline yields `N/A`.

- CV is 100 × sample standard deviation / arithmetic mean. It requires two measurements and a positive mean. A timing or rate CV of 15% triggers a reminder to repeat the run. This threshold is a heuristic.
- From six observations the median interval uses ordered samples at ranks `k` and `n+1−k` counting from 1. Choose the largest k with `2 × Pr[Binomial(n, 0.5) < k] ≤ 0.05`. Under independent, identically distributed continuous observations this gives at least 95% coverage. Shared cache, concurrent requests, repeated prompts and thermal drift can break independence. Treat the interval as descriptive under those conditions.
- From 20 observations P5 and P95 use ranks `ceil(0.05 × n)` and `ceil(0.95 × n)`. P95 shows slow latency but fast throughput. Use P5 to examine slow throughput.

Missing completion counts and end-to-end rates appear as `null` in JSON. Optional server fields are omitted when absent. CSV cells are empty for unavailable values. Every row must have a valid value for a metric before its median or percentile is shown. Mixed availability can therefore show numeric rows alongside an unavailable summary.

| Output | Contents |
| --- | --- |
| `metrics.json` / `--json` | Version, settings, derived warnings and A–H series with request rows, statistics, batch windows and aggregates when available. The length of each series is the measured request count. |
| `metrics.csv` | One row per request. Core metrics, server counters, fixed statuses and settings precede batch and series summaries. `wave_*` repeats for each request in the same wave and `series_*` for each request in a series. Deduplicate before summing. |
| `report.html` | Localized summaries, charts, comparison and run tables. Inline CSS, no JavaScript and no external assets. |

`compare` and `history` accept numbered `run-…` folders from 0.2.0 and 0.3.0. The client rebuilds measurement rows, computes rates again and assigns A–H in the chosen order. It rejects duplicate series and mismatches in API, task, output cap, warm-up count, concurrency, input target, context or requested cache policy. Private tasks from separate files require explicit confirmation. Older reports have no batch timing, cache or stop details. Separate results can still differ in hardware, cache state, server version, run count or execution order. Reports have no identity or authenticity guarantee.

Without arguments, `history` inspects up to 20 highest numbered local runs and lists valid series. This local catalogue includes report references. The exported chart uses the order supplied and omits the references. Folder numbers can be reused after deletion. Verify the chronology before plotting.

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
