# Contributing to LocalLLM-Bench

[Privacy and vulnerability reports](SECURITY.md) · [Measurement definitions](docs/measurements.md)

## Run locally

Use Python 3.10 or later. Run commands from the repository root. The CLI, report generator and unit tests need only the standard library.

```sh
python -m unittest discover -s tests -v
python bench.py demo --json
```

Tests use synthetic data, temporary folders, loopback HTTP fixtures and mocked hardware queries. No model or GPU is required. The optional Tk suite requires an available desktop display.

```sh
python -m unittest discover -s tests -p desktop_checks.py -v
```

Optional development tools include Ruff for linting and `build` with setuptools for wheel creation. The application has no runtime package dependencies.

```sh
ruff check .
python tools/build_zipapp.py
python -I -S -B dist/LocalLLM-Bench.pyz demo --save
```

The single-file build uses a fixed manifest and reproducible ZIP metadata. Update `PACKAGE_FILES` in [the build script](tools/build_zipapp.py) when adding modules or assets. For an optional installable wheel in a development environment with `build` and setuptools 77+ installed, run `python -m build --wheel --no-isolation`. The installed command is `llmbench`.

## Where changes belong

| Code | Responsibility |
| --- | --- |
| [transport](llmbench/transport.py) | Loopback restrictions, authentication, deadlines and cancellation |
| [engine](llmbench/engine.py) | Fixed workloads, protocol parsing and timing |
| [runner](llmbench/runner.py) | Validated plans, warm-ups and order |
| [metrics](llmbench/metrics.py) and [storage](llmbench/storage.py) | Numeric allowlist, statistics, exports and offline comparisons |
| [report](llmbench/report.py) and [styles](llmbench/report.css) | Standalone, printable HTML |
| [hardware](llmbench/hardware.py) | Memory estimates and optional capacity probes |
| [CLI](llmbench/cli.py) and [desktop](llmbench/desktop.py) | English and Chinese interfaces |

## Before a change is shared

- Add a small regression test. Use a random loopback port and synthetic output for protocol changes. Check failed and incomplete responses alongside successful ones.
- Preserve the opt-in save behavior. Test model IDs, malformed inputs and extra server fields against stdout, stderr, HTML, JSON and CSV. Treat local service data as untrusted.
- For UI changes, check both languages, one and two models, missing counts, long tables, a narrow viewport and print. Mark simulated examples clearly.
- Run `git diff --check` and review `git diff --cached`. Check author and committer settings locally. Use a public alias and a GitHub-provided privacy email if appropriate.
- For bug reports, provide a minimal reproduction, expected behavior, observed behavior and broad software versions. Exclude real prompts, device identifiers, model files, absolute paths and credentials. See [SECURITY.md](SECURITY.md) for private reporting.
