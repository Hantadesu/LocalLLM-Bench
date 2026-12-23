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
ruff format --check .
python tools/build_zipapp.py
python -I -S -B dist/LocalLLM-Bench.pyz demo --save
```

The single-file build uses a fixed manifest and reproducible ZIP metadata. Update `PACKAGE_FILES` in [the build script](tools/build_zipapp.py) when adding modules or assets. For an optional installable wheel in a development environment with `build` and setuptools 77+ installed, run `python -m build --wheel --no-isolation`. The installed command is `llmbench`.

## Windows portable package

The portable ZIP can be built on any platform with Python 3.14+ and standard-library zstd support. The application itself still supports Python 3.10+. Build and check from the repository root.

```sh
python tools/build_windows.py --download
python tools/check_windows.py
```

For an offline build, substitute `--runtime PATH` for `--download` and supply the exact full archive named in [the builder](tools/build_windows.py). Both routes require the pinned byte length and SHA-256. Only selected installed files and upstream license notices enter the ZIP. A runtime update must check the upstream release digest, architecture, included licenses, Tk version and required DLLs together.

The verifier checks ZIP integrity and the embedded application against the source tree. On Windows it also extracts to a temporary directory, runs a Chinese demo with CSV, starts Tk, tests the terminal launcher and reads system ticks. [GitHub Actions](.github/workflows/ci.yml) runs standard-library tests across Linux, macOS and Windows, exercises Tk on Linux and Windows, and builds the Python and Windows packages.

## Publishing

1. Match the package version, changelog and release notes. Confirm the tested commit on the default branch.
2. Push a version tag such as `v0.3.0` for that commit. Only the tag job has release write access. It retrieves both build artifacts from the same run, checks their digests, then stages four files and `SHA256SUMS` in a draft. It reuses identical assets and refuses to replace conflicting files.
3. Check all jobs, verify the release target and hashes, update the draft notes in English and Chinese and publish the draft. The workflow never publishes a release on its own.

## Where changes belong

| Code | Responsibility |
| --- | --- |
| [transport](llmbench/transport.py) | Loopback restrictions, authentication, deadlines and cancellation |
| [engine](llmbench/engine.py) and [workloads](llmbench/workloads.py) | Input validation, protocol parsing, cache and response metadata |
| [runner](llmbench/runner.py) | Exact model selection, schedules, concurrent batches and cancellation |
| [metrics](llmbench/metrics.py) and [storage](llmbench/storage.py) | Numeric allowlist, statistics, exports and offline comparisons |
| [insights](llmbench/insights.py), [report](llmbench/report.py) and [styles](llmbench/report.css) | Shared diagnostics and standalone, printable HTML |
| [hardware](llmbench/hardware.py) and [monitor](llmbench/monitor.py) | Capacity estimates, optional probes, time-weighted readings and energy |
| [CLI](llmbench/cli.py) and [desktop](llmbench/desktop.py) | English and Chinese interfaces |

## Before a change is shared

- Add a small regression test. Use a random loopback port and synthetic output for protocol changes. Check failed and incomplete responses alongside successful ones.
- Preserve the opt-in save behavior. Test model IDs, malformed inputs and extra server fields against stdout, stderr, HTML, JSON and CSV. Treat local service data as untrusted.
- For UI changes, check both languages, one, two and eight series, missing counts, long tables, a narrow viewport and print. Mark simulated examples clearly.
- Run `git diff --check` and review `git diff --cached`. Check author and committer settings locally. Use a public alias and a GitHub-provided privacy email if appropriate.
- For bug reports, provide a minimal reproduction, expected behavior, observed behavior and broad software versions. Exclude real prompts, device identifiers, model files, absolute paths and credentials. See [SECURITY.md](SECURITY.md) for private reporting.
