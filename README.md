# LocalLLM-Bench

**Which local model starts answering sooner? Which finishes faster?** Measure one model or compare two under the same workload. Check first-text latency, end-to-end throughput and memory needs without sending results to a leaderboard.

[中文指南](README.zh-CN.md) · [Download ZIP](https://github.com/Hantadesu/LocalLLM-Bench/archive/refs/heads/main.zip) · [Privacy](#privacy) · [How measurements work](docs/measurements.md) · [Changes](CHANGELOG.md)

Python 3.10+ · Standard library · Windows, macOS and Linux · [MIT](LICENSE)

![Synthetic offline report. B starts 85 ms sooner and finishes 900 ms sooner at the same output length.](docs/demo-en.png)

These numbers are built-in examples. The full report includes every measured run.

## Start in a minute

Extract the ZIP, then open a terminal in the folder containing `bench.py`. Use `python3` on macOS and Linux if needed. No package installation, GPU or model is required for the demo.

```sh
python bench.py demo --save
```

Open `reports/demo-001/report.html`. The demo makes no network requests and skips hardware detection. Omit `--save` for terminal output only.

| Interface | How to start |
| --- | --- |
| Desktop | `python bench.py gui`. Requires the optional Tk module. Switch languages in the header. |
| Interactive terminal | `python bench.py`. On Windows, double-click `Start-Windows.cmd`. |
| Chinese desktop | `python bench.py gui --lang zh` or double-click `Start-Windows-ZH.cmd`. |
| Shell or scripts | `python bench.py --help` or `python -m llmbench run --help`. |

## Test a model

Use a **trusted local** inference server and a chat model already on your computer. The benchmark only connects to `127.0.0.1`. A local server can still keep logs or forward requests. Check its settings first.

In the desktop app, pick the API and port, click **List models**, choose A and optionally B, then **Run benchmark**. **Reveal IDs** shows names in that window. Starting the benchmark hides them again. **Stop** cancels the client request. Save only when ready.

### LM Studio, llama.cpp and compatible servers

Start the [LM Studio local server](https://lmstudio.ai/docs/developer/core/server) or use another server with `/v1/models` and streaming `/v1/chat/completions`. The default port is `1234`. For llama.cpp, use its configured port on both commands, for example `--port 8080`.

```sh
python bench.py models
python bench.py run --models 1 --save
python bench.py run --models 1 2 --runs 5 --warmups 1 --max-tokens 256 --save --csv
```

- **Model IDs are hidden by default.** Use `python bench.py models --show-ids` in a private terminal to map numbers to names. Keep the list stable between commands. Each run fetches the current list. Positions start at 1 and may include embedding models or unloaded models.
- For an authenticated local server, use `--ask-key` on each command. Enter its local key at the hidden terminal prompt. Never paste a key into a command, model name or issue. Keep server authentication enabled.
- The interactive terminal uses defaults. Choose `2` for an OpenAI-compatible server or `4` for Ollama. Enter `show` at the selection prompt if needed.

### Native Ollama

Use an existing [Ollama](https://docs.ollama.com/api) installation with a downloaded chat model. This mode uses `/api/tags` and streaming `/api/chat` on port `11434`. If you require local-only inference, disable Ollama cloud features in the server configuration.

```sh
python bench.py models --backend ollama
python bench.py run --backend ollama --models 1 --workload code --save
```

The client skips entries with remote metadata and common cloud tags. Check the actual server and model before testing. Model names alone cannot prove where inference runs.

## Choose a fair test

| Setting | Default | Options |
| --- | --- | --- |
| `--workload` | `paper` | English explanation, `chinese` for Chinese, or `code` for Python. All use [fixed prompts](llmbench/engine.py) and temperature 0. |
| `--runs` / `--warmups` | `3` / `1` | 1–50 measured requests and 0–5 discarded requests per model. |
| `--max-tokens` | `128` | Output cap from 1 to 65,536. Reasoning models may need more. |
| `--order` | `grouped` | Finish A before B. `alternate` uses AB, BA, AB… to distribute ordering effects. Switching models may trigger reloads. |
| `--timeout` | `120` seconds for `run` | Positive, up to 3,600 per attempt. `models` defaults to 10 seconds. |
| `--lang` | `en` | Use `zh` for Chinese menus, messages and reports. |

**First text** is the delay until streamed content contains a non-whitespace character. Separate reasoning fields are excluded. **End-to-end tok/s** divides output tokens by total request time, including the first-text delay. **Decode tok/s** appears only when the server supplies generation timing. Token counts and cache behavior vary across backends.

Look at output length, range and repeated runs together. P95 appears for groups of at least 20 measurements. Missing counts remain unavailable. A missing value in any run suppresses that metric’s median. See [measurement details and limitations](docs/measurements.md).

### Save and compare offline

Each `--save` creates a new numbered folder in `reports/` under the working directory. `report.html` works offline with no scripts. `metrics.json` contains the settings and numeric rows. Add `--csv` to `--save` for a spreadsheet-friendly table. For scripts, `--json` writes an anonymous JSON document to stdout without progress lines.

```sh
python bench.py run --models 1 --save
python bench.py run --models 2 --save
python bench.py compare run-001 run-002 --save
python bench.py demo --json
```

Use the actual folder numbers. For two-model reports, specify the series, such as `run-003:B`. Comparison reads current-version local runs with matching API, workload, output cap and warm-up count. It never contacts a server. It cannot verify hardware or model identity. Keep a private note of A and B if needed.

## Estimate memory before loading

```sh
python bench.py memory
python bench.py memory --params-b 7 --bits 4 5.5 8 16 --no-probe
python bench.py memory --params-b 7 --bits 4 8 --context 8192 --kv 32 8 128 --budget-gib 8 --reserve-gib 1
```

The last example assumes 32 layers, 8 KV heads and 128 dimensions per head. At 4 bits per weight the weights need **3.26 GiB**, a full 16-bit KV cache needs **1 GiB**, and the reserve is **1 GiB**. That leaves **2.74 GiB** of the example 8 GiB budget. At 8 bits per weight the estimate exceeds it by **0.52 GiB**. Actual overhead varies. [See the formulas](docs/measurements.md#memory).

`memory` checks total RAM, unified memory on Apple Silicon and per-device NVIDIA VRAM where a supported system tool is available. These are total capacities. `--no-probe` or an explicit `--budget-gib` skips detection.

## Privacy

- No telemetry, automatic model downloads, uploads, proxy use or redirects. The client sends the chosen model ID, fixed workload and generation settings to the selected local port. An explicitly requested local key goes only in the authorization header.
- All export formats use a [field allowlist](llmbench/metrics.py). They omit IDs, credentials, prompt and answer text, paths, hostnames, hardware identifiers and timestamps. Measurements can still reveal performance characteristics.
- Use an unsynced folder for private reports. Shell history, screen recording, backups and server-side behavior are outside the client’s control. Review files before sharing. [Privacy and security notes](SECURITY.md)

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| Server unavailable | Start the local service and verify the backend and IPv4 loopback port. |
| No visible text | Select a chat model and raise the token cap for reasoning models. |
| Missing token rate | The server must return completion counts. Some APIs omit these while streaming. |
| Authentication failed | Use the CLI with `--ask-key` on a trusted OpenAI-compatible server. |
| Desktop unavailable | Use the terminal menu or a Python build with Tcl/Tk. |
| Reports cannot be opened | Use ordinary directories under `reports/`. Symbolic links and junctions are rejected. |

[Contributing and testing](CONTRIBUTING.md) · [MIT license](LICENSE)
