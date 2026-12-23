# Privacy and security

LocalLLM-Bench is a client for trusted software running on the same computer. It does not start a web server, download models, send telemetry, check for updates, install packages or upload results.

## What leaves the process

| Operation | Destination and data |
| --- | --- |
| Demo, history, saved comparison, report rendering | No network calls. The catalogue and comparisons read local `reports/run-…/metrics.json` files. |
| Model listing | A GET request to `127.0.0.1` on the selected port. Names are held in memory and hidden by default. |
| Benchmark | The selected model ID, built-in or explicitly selected private task text and generation options go to the loopback server on every request, including warm-ups and retries. |
| `--ask-key` | Only for a trusted local OpenAI-compatible service. A hidden terminal prompt supplies the Bearer header for listing and generation. No command-line key value or environment variable is accepted. |
| Memory check | Best-effort system capacity queries on this machine. Only the explicit hardware check runs them. `--no-probe` and `--budget-gib` skip detection. |
| Monitoring | Optional system-wide utilization, VRAM and power readings during measured batches. Uses local OS counters, fixed system paths and available NVIDIA tools. No model ID, key or prompt is passed to hardware tools. |
| Build tooling | `tools/build_windows.py --download` fetches one pinned runtime from GitHub and checks its SHA-256 before parsing. The released client never runs the downloader. |

The [transport](llmbench/transport.py) uses a fixed numerical address, fixed routes and no automatic redirect handling or environment proxy. It uses plain HTTP on loopback. Another program can occupy a port, and a local inference backend can log data, use tools or forward requests to a remote service. Verify the service first. Use a dedicated local credential if needed. Avoid cloud credentials. For Ollama, check its [local-only configuration](https://docs.ollama.com/faq#how-do-i-disable-ollama-cloud-features).

Only explicitly selected model and prompt files are opened. Use trusted local UTF-8 text files, at most 256 KiB. Links and non-regular input files are rejected. The client treats contents as data. It does not import chat history, execute text from files or store model replies. Keep input files, including file names, away from public folders and source control. The local service can store the complete prompt. Python cannot guarantee immediate erasure of process memory, including credentials.

## Reports and local traces

- Saving is explicit. The [export allowlist](llmbench/metrics.py) rebuilds rows using fixed labels, constrained settings and numbers. It excludes model IDs, raw responses, prompt text, keys, device identifiers, hostnames, file paths and timestamps. When enabled, numeric monitoring summaries can reveal other activity on the machine.
- Reports are ordinary unencrypted files. On POSIX, new report directories request mode `0700` and files `0600`. On Windows, protect the parent folder with appropriate account permissions. Existing folder permissions are unchanged.
- Choose a trusted, private working directory outside cloud sync. Filesystem metadata, browser history, backups, terminal recordings, shell history and server logs are separate from the report. Performance, output counts and settings can themselves be identifying. Treat untrusted reports like any other downloaded HTML.
- `--show-ids` and `--pick` intentionally display identifiers. Avoid logs and screen sharing. The desktop reveal option also exposes names until hidden. A list token can be matched against a known or guessed list. Keep the token and shell history private. Neither IDs, a prompt hash nor the list token appear in reports. Store your A–H mapping separately if needed.
- The standalone `history` catalogue displays local report numbers. Exports of a selected comparison or trend omit the original references and use fresh series labels. Output counts and cache behavior can still distinguish workloads.
- Verify release files against `SHA256SUMS` from the official release. Extract the complete Windows ZIP into a trusted local folder. Avoid mixing a portable runtime with existing files or executing launchers from an untrusted share.
- `.gitignore` is a convenience. It cannot protect files already tracked, forced additions, arbitrary renamed exports or separately uploaded archives. Check staged changes and your Git author name and privacy email before publishing.

## Reporting problems

Avoid public issues for sensitive security details. If the repository's **Security** tab offers **Report a vulnerability**, use that private channel. Otherwise, request a private reporting channel without posting details. Use synthetic model names and data. Never include a real key, private conversation, full model path, raw logs, machine identifiers or an unredacted screenshot. If a credential was exposed, revoke or rotate it at its issuer.

[中文隐私说明](README.zh-CN.md#隐私边界)
