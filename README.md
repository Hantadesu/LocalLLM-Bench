# LocalLLM-Bench

**How long until the first word? How fast does the answer finish?** Compare one or two local chat models with the same prompt and inspect both numbers side by side.

[中文说明](README.zh-CN.md) · [Download ZIP](https://github.com/Hantadesu/LocalLLM-Bench/archive/refs/heads/main.zip) · [Measurement notes](#measurement-notes) · [Privacy](#privacy)

Python 3.10+ · Standard library only · Windows, macOS and Linux · MIT

### Example report

**Synthetic demo** · Three runs per series. These numbers illustrate the report format and say nothing about any particular model or GPU.

| Median | First text ↓ | Total time ↓ | Output tokens | End-to-end ↑ |
| :-- | --: | --: | --: | --: |
| A | 300 ms | 4.40 s | 128 | 29.09 tok/s |
| B | 215 ms | 3.50 s | 128 | 36.57 tok/s |

Here B starts answering 85 ms sooner. The HTML report also shows all six runs, so you can check how much they varied.

## Quick start

Download the ZIP and extract it, or clone this repository. Open a terminal in the folder containing `bench.py`. Use `python3` on macOS or Linux if needed.

**Windows:** double-click `Start-Windows.cmd` with Python 3.10+ installed. Choose **1** for an offline demo, **2** to test a local server, or **3** to check memory. Enter **y** at the save prompt to write reports.

```sh
python bench.py demo --save
```

Open `reports/demo-001/report.html` in a browser. The demo uses built-in numbers and never contacts a server. Every save creates a new numbered folder containing a standalone HTML report and a JSON file. Omit `--save` to print results only.

### Benchmark a local model

1. Load a **chat** model in [LM Studio](https://lmstudio.ai/docs/developer/core/server). Start its local server on the Developer tab. Use a trusted local backend bound to loopback. This version has no API key support.
2. Run `python bench.py models` to see the current list. It may include unloaded models and embeddings. Pick chat models only.
3. Choose one number or two numbers in A/B order. Keep the model list stable between listing and testing.

```sh
python bench.py run --models 1 --save
python bench.py run --models 1 2 --runs 5 --warmups 1 --max-tokens 256 --save
```

Use `--port 8080` on both `models` and `run` for a different local port. The client always connects to `127.0.0.1` (default port 1234). Backends need an [OpenAI-compatible](https://lmstudio.ai/docs/developer/openai-compat) model list and streaming chat completions with a final `[DONE]` event.

### Estimate memory without loading a model

```sh
python bench.py memory
python bench.py memory --params-b 7 --bits 4 5.5 8 16
```

The estimate is **billions of parameters × 10⁹ × effective bits per weight ÷ 8 ÷ 2³⁰** GiB. A 7B model at 4 bits has about 3.26 GiB of weight payload. Budget extra for quantization metadata, KV cache, runtime buffers and the OS. An estimate below total memory does not guarantee a fit.

Capacity checks are best effort. The tool shows physical RAM, shared memory on Apple Silicon, and individual NVIDIA GPU totals where a system copy of `nvidia-smi` is available. These are total capacities, not free memory. GPU capacities are never added together.

## Measurement notes

- The [engine](llmbench/engine.py) sends a fixed English paper-airplane prompt at temperature 0. Defaults are one discarded warm-up, three measured requests and a 128-token output cap per request. A finishes before B starts.
- **First text (TTFT)** runs from sending the request to receiving the first non-empty streamed content chunk. Separate reasoning-only chunks do not count as visible output. The client measures arrival time, so buffering can increase this figure.
- **Total time** ends when the stream signals `[DONE]`. **End-to-end tok/s** divides server-reported completion tokens by total seconds, including first-text latency. This differs from a decoder-only rate. Tokenizers and reasoning-token accounting vary by model.
- Missing token counts appear as `N/A` in HTML or `null` in JSON. A median needs a valid value for every measured run. If a server explicitly rejects the streaming usage option, the client retries once without it.
- Compare the same model at different quantizations with consistent context, offload and power settings. Note changes in output lengths. Repeat in reverse order to check for thermal or cache effects. This is a short streaming test, not a quality score.

### Troubleshooting

| Symptom | Check |
| --- | --- |
| Cannot reach server | Verify the server is running on the selected IPv4 loopback port. |
| No visible text | Choose a chat model or raise `--max-tokens` for a reasoning model. |
| No throughput | The backend needs to return `usage.completion_tokens` while streaming. |
| Authentication required | This version cannot use authenticated endpoints. Keep any existing security controls in place. |
| VRAM unavailable | Check that a supported NVIDIA tool is installed. Memory estimates still work. |

## Privacy

The benchmark has no analytics, update checks, uploads or model downloads. It ignores proxy settings and does not follow redirects. Model IDs appear locally when listing or selecting models and go to the selected local server with the synthetic prompt. The server may keep logs or forward requests according to its own configuration.

Saved files contain A/B labels, version, demo status, test settings and numbers. They omit model identifiers, prompts, responses, hardware details, paths, timestamps and host names. Reports use inline CSS and no external assets or scripts. Keep the working directory outside synced storage if the reports must stay on one computer. Report files are ignored by Git.

## Development

```sh
python -m unittest discover -s tests -v
```

Tests use synthetic data, loopback HTTP fixtures and mocked platform probes. No model or GPU is required. Hardware and backend compatibility vary. Please keep identifiers, logs, screenshots with local paths, private prompts and model files out of public issues.

[MIT license](LICENSE)
