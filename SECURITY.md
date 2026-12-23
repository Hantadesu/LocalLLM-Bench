# Privacy and security

LocalLLM-Bench is a client for trusted software running on the same computer. It does not start a web server, download models, send telemetry, check for updates, install packages or upload results.

## What leaves the process

| Operation | Destination and data |
| --- | --- |
| Demo, saved comparison, report rendering | No network calls. Saved comparisons read local `reports/run-…/metrics.json` files. |
| Model listing | A GET request to `127.0.0.1` on the selected port. Names are held in memory and hidden by default. |
| Benchmark | The selected model ID, fixed built-in prompt and generation options go to that same loopback server. |
| `--ask-key` | Only for a trusted local OpenAI-compatible service. A hidden terminal prompt supplies the Bearer header for listing and generation. No command-line key value or environment variable is accepted. |
| Memory check | Best-effort system capacity queries on this machine. Only the explicit hardware check runs them. `--no-probe` and `--budget-gib` skip detection. |

The [transport](llmbench/transport.py) uses a fixed numerical address, fixed routes and no automatic redirect handling or environment proxy. It uses plain HTTP on loopback. Another program can occupy a port, and a local inference backend can log data, use tools or forward requests to a remote service. Verify the service first. Use a dedicated local credential if needed. Avoid cloud credentials. For Ollama, check its [local-only configuration](https://docs.ollama.com/faq#how-do-i-disable-ollama-cloud-features).

The app does not import prompt files, read chat history or store model replies. The service and runtime still handle request and response data in memory. Python cannot guarantee immediate erasure of memory, including credentials.

## Reports and local traces

- Saving is explicit. The [export allowlist](llmbench/metrics.py) rebuilds rows using fixed labels, constrained settings and numbers. It excludes model IDs, raw responses, prompt text, keys, system details, hostnames, file paths and timestamps.
- Reports are ordinary unencrypted files. On POSIX, new report directories request mode `0700` and files `0600`. On Windows, protect the parent folder with appropriate account permissions. Existing folder permissions are unchanged.
- Choose a trusted, private working directory outside cloud sync. Filesystem metadata, browser history, backups, terminal recordings, shell history and server logs are separate from the report. Performance, output counts and settings can themselves be identifying. Treat untrusted reports like any other downloaded HTML.
- `--show-ids` intentionally prints identifiers to standard output. Do not pipe this into a log or use it while sharing your screen. The desktop reveal option also exposes names until hidden. The client does not store a mapping of A/B labels.
- `.gitignore` is a convenience. It cannot protect files already tracked, forced additions, arbitrary renamed exports or separately uploaded archives. Check staged changes and your Git author name and privacy email before publishing.

## Reporting problems

Avoid public issues for sensitive security details. If the repository's **Security** tab offers **Report a vulnerability**, use that private channel. Otherwise, request a private reporting channel without posting details. Use synthetic model names and data. Never include a real key, private conversation, full model path, raw logs, machine identifiers or an unredacted screenshot. If a credential was exposed, revoke or rotate it at its issuer.

[中文隐私说明](README.zh-CN.md#隐私边界)
