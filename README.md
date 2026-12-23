# LocalLLM-Bench

**Which local model starts answering sooner? Which finishes faster?** Compare up to eight local chat models. Check latency, throughput under concurrent load, prompt cache reuse and optional system readings. Plot saved results offline.

[中文指南](README.zh-CN.md) · [Releases](https://github.com/Hantadesu/LocalLLM-Bench/releases/latest) · [Source ZIP](https://github.com/Hantadesu/LocalLLM-Bench/archive/refs/heads/main.zip) · [Privacy](#privacy) · [Measurements](docs/measurements.md) · [Changes](CHANGELOG.md)

Python 3.10+ · Standard library · Windows, macOS and Linux · [MIT](LICENSE)

![Synthetic offline report. B starts 85 ms sooner and finishes 900 ms sooner at the same output length.](docs/demo-en.png)

These numbers are built-in examples. The full report includes every measured run.

## Start in a minute

**Windows x64** · [Download the portable ZIP](https://github.com/Hantadesu/LocalLLM-Bench/releases/latest/download/LocalLLM-Bench-Windows-x64.zip), extract the entire folder to a writable local directory, then open `Start-Windows.cmd` for English, `Start-Windows-ZH.cmd` for Chinese or `Terminal.cmd` for the menu. Python and Tk are included. Keep the files together. No administrator access or model is needed for the demo.

**Python 3.10+** · [Download the single-file app](https://github.com/Hantadesu/LocalLLM-Bench/releases/latest/download/LocalLLM-Bench.pyz) and run `python -I -S -B LocalLLM-Bench.pyz demo --save`. For the source ZIP, open a terminal in the folder containing `bench.py`. The examples below use the source checkout. Replace `bench.py` with `LocalLLM-Bench.pyz` for the single-file app. Use `python3` on macOS and Linux if needed.

```sh
python bench.py demo --save
```

Open `reports/demo-001/report.html`. The demo makes no network requests and skips hardware detection. Omit `--save` for terminal output only.

| Interface | How to start |
| --- | --- |
| Desktop | `python bench.py gui`. Requires the optional Tk module. Switch languages in the header. |
| Interactive terminal | `python bench.py`. The Windows **source** checkout has a terminal launcher at `Start-Windows.cmd`. |
| Chinese desktop | `python bench.py gui --lang zh` or double-click `Start-Windows-ZH.cmd`. |
| Shell or scripts | `python bench.py --help` or `python -m llmbench run --help`. |

## Test a model

Use a **trusted local** inference server and a chat model already on your computer. The benchmark only connects to `127.0.0.1`. A local server can still keep logs or forward requests. Check its settings first.

In the desktop app, pick the API and port, click **List models** and choose A and optionally B. **More models · Context · Load** adds C–H and controls concurrency, context, model checks and monitoring. Start with **Run benchmark**. **Reveal IDs** shows names in the window until you start a run or change views. **Stop** interrupts active client requests. The server may continue processing them. Save only when ready.

### LM Studio, llama.cpp and compatible servers

Start the [LM Studio local server](https://lmstudio.ai/docs/developer/core/server) or use another server with `/v1/models` and streaming `/v1/chat/completions`. The default port is `1234`. For llama.cpp, use its configured port on both commands, for example `--port 8080`.

```sh
python bench.py models
python bench.py run --pick --runs 6 --save
python bench.py run --models 1 --save
python bench.py run --models 1 2 3 --runs 20 --order alternate --max-tokens 256 --save --csv
```

- **Model IDs are hidden by default.** In a private terminal, `run --pick` displays IDs and selects from that same list. Avoid recording the terminal. Plain `--models` resolves positions against a freshly fetched list. Positions start at 1 and can change. Select chat models only.
- To pin model numbers, run `models --show-ids` privately and copy its entire `--expect-list` option after `run --models 1 2`. A changed list, backend or port stops the run before generation. The token can identify a list. Keep it private.
- For scripts, use `run --model-file models.local.txt --strict-model`. Supply 1–8 exact IDs in your preferred order, one per line. The file stays local. Strict mode requires the server to return the requested ID on each stream and rejects aliases. A matching name alone cannot identify model weights.
- For an authenticated local server, use `--ask-key` on each command. Enter its local key at the hidden terminal prompt. Never paste a key into a command, model name or issue. Keep server authentication enabled.
- The interactive terminal uses defaults. Choose `2` for an OpenAI-compatible server or `4` for Ollama. Enter `show` at the selection prompt if needed.

### Native Ollama

Use an existing [Ollama](https://docs.ollama.com/api) installation with a downloaded chat model. This mode uses `/api/tags` and streaming `/api/chat` on port `11434`. If you require local-only inference, disable Ollama cloud features in the server configuration.

```sh
python bench.py models --backend ollama
python bench.py run --backend ollama --models 1 --workload code --save
python bench.py run --backend ollama --models 1 --workload long --input-tokens 4096 --num-ctx 8192 --save
```

The client skips entries with remote metadata and common cloud tags. Check the actual server and model before testing. Model names alone cannot prove where inference runs.

## Choose a fair test

| Setting | Default | Options |
| --- | --- | --- |
| `--workload` | `paper` | English explanation, `chinese`, `code` or `long`. [Built-in tasks](llmbench/workloads.py) and private files use temperature 0. |
| `--runs` / `--warmups` | `3` / `1` | 1–50 measured requests and 0–5 discarded requests per model. |
| `--max-tokens` | `128` | Output cap from 1 to 65,536. Reasoning models may need more. |
| `--order` | `grouped` | Finish one model at a time. `alternate` reverses the order every batch, e.g. ABC, CBA, ABC. Switching can trigger reloads. |
| `--concurrency` | `1` | 1–16 concurrent requests for one model, up to `--runs`. Warm-ups remain serial. |
| `--monitor` | off | Sample CPU, available GPU load, VRAM and power. `--sample-interval` accepts 0.1–10 seconds, default 0.5. |
| `--timeout` | `120` seconds for `run` | Positive, up to 3,600 per attempt. `models` defaults to 10 seconds. |
| `--lang` | `en` | Use `zh` for Chinese menus, messages and reports. |

**First text** is the delay until streamed content contains a non-whitespace character. Separate reasoning fields are excluded. **End-to-end tok/s** divides output tokens by total request time, including the first-text delay. **Decode tok/s** appears only when the server supplies generation timing. Token counts and cache behavior vary across backends.

Check for length limits and cache differences before comparing timings. A context limit can truncate an answer below the output cap. Unknown counts stay unavailable. The report includes sample variation, a median interval from 6 observations, and P5/P95 from 20. A missing value in any run suppresses that metric’s statistics. See [measurement details and limitations](docs/measurements.md).

### Long input, private tasks and load

```sh
python bench.py run --models 1 --port 8080 --workload long --input-tokens 4096 --no-cache-prompt --save
python bench.py run --models 1 --prompt-file task.local.txt --runs 8 --concurrency 2 --save
python bench.py run --models 1 --runs 20 --concurrency 4 --monitor --sample-interval 0.5 --save --csv
```

- Long input uses a repeatable synthetic passage with an approximate target of 256–131,072 tokens, default 4,096. Check the actual count and leave room for the response. `--num-ctx` sets the native Ollama context window. For other servers configure the window in the backend. `--no-cache-prompt` requests `cache_prompt=false` on compatible endpoints such as llama.cpp. Check the reported hits. Other services may ignore or reject the option.
- A private task replaces the built-in workload. Choose a regular UTF-8 text file up to 256 KiB. Its contents go to the local server with every request. Keep input files outside shared folders and source control.
- With 20 requests and concurrency 4, each model gets five timed batches. Aggregate tok/s uses their combined wall time. Compare this with individual latency. Monitoring may change timings. Readings cover the system, including unrelated processes. Unsupported counters stay unavailable. CPU package and GPU joules and tokens per joule appear separately when readings suffice.

### Save and compare offline

Each `--save` creates a new numbered folder in `reports/` under the working directory. `report.html` works offline with no scripts. `metrics.json` contains the settings and numeric rows. Add `--csv` to `--save` for a spreadsheet-friendly table. For scripts, `--json` writes an anonymous JSON document to stdout without progress lines.

```sh
python bench.py run --models 1 --save
python bench.py run --models 2 --save
python bench.py compare run-001 run-002 --save
python bench.py history
python bench.py history run-001 run-002 run-003:B --save
python bench.py demo --json
```

Use actual folder numbers and specify A–H for multi-model reports. `history` lists recent local report numbers. Pass 2–8 references in chronological order for a trend chart. No timestamps or source references are added to the chart. The desktop **Saved runs** tab accepts the same references.

Versions 0.2.0 and 0.3.0 can be compared when the API, task, output cap, warm-up count, concurrency, context and cache request settings match. Older reports lack some counters. Verify hardware, model and server configurations separately. Comparing separate private tasks requires `--same-prompt` after you verify identical content.

## Estimate memory before loading

```sh
python bench.py memory
python bench.py memory --params-b 7 --bits 4 5.5 8 16 --no-probe
python bench.py memory --params-b 7 --bits 4 8 --context 8192 --kv 32 8 128 --budget-gib 8 --reserve-gib 1
```

The last example assumes 32 layers, 8 KV heads and 128 dimensions per head. At 4 bits per weight the weights need **3.26 GiB**, a full 16-bit KV cache needs **1 GiB**, and the reserve is **1 GiB**. That leaves **2.74 GiB** of the example 8 GiB budget. At 8 bits per weight the estimate exceeds it by **0.52 GiB**. Actual overhead varies. [See the formulas](docs/measurements.md#memory).

`memory` checks total RAM, unified memory on Apple Silicon and per-device NVIDIA VRAM where a supported system tool is available. These are total capacities. `--no-probe` or an explicit `--budget-gib` skips detection.

## Privacy

- No telemetry, automatic model downloads, uploads, proxy use or redirects. The client sends the chosen model ID, task text and generation settings to the selected local port. An explicitly requested local key goes only in the authorization header.
- All export formats use a [field allowlist](llmbench/metrics.py). They omit IDs, credentials, prompt and answer text, paths, hostnames, hardware identifiers and timestamps. Measurements can still reveal performance characteristics.
- Use an unsynced folder for private reports. Shell history, screen recording, backups and server-side behavior are outside the client’s control. Review files before sharing. [Privacy and security notes](SECURITY.md)

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| Server unavailable | Start the local service and verify the backend and IPv4 loopback port. |
| No visible text | Select a chat model and raise the token cap for reasoning models. |
| Missing token rate | The server must return completion counts. Some APIs omit these while streaming. |
| Authentication failed | Use the CLI with `--ask-key` on a trusted OpenAI-compatible server. |
| Desktop unavailable or labels missing | Use the terminal menu or a system Python build with Tcl/Tk and CJK fonts. |
| Reports cannot be opened | Use ordinary directories under `reports/`. Symbolic links and junctions are rejected. |

[Contributing and testing](CONTRIBUTING.md) · [MIT license](LICENSE)
