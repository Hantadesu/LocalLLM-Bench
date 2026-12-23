"""LocalLLM-Bench: interactive launcher and command-line interface."""

import argparse
import json
import math
import sys
from pathlib import Path
from statistics import median

from llmbench import __version__, engine, hardware, report
from llmbench.engine import BenchError

METRICS = ("ttft_ms", "elapsed_ms", "completion_tokens", "tokens_per_second")


def sample(result):
    """Keep only measurement fields. Never serialize the raw server response."""
    clean = {}
    for key in METRICS:
        value = result.get(key)
        if value is None and key in ("completion_tokens", "tokens_per_second"):
            clean[key] = None
        elif type(value) in (float, int) and 0 <= value <= 10**12 and math.isfinite(value):
            clean[key] = value if type(value) is int else round(value, 6)
        else:
            raise BenchError("Invalid measurement received.")
    return clean


def synthetic():
    """Deterministic example. Does not probe hardware or open a socket."""
    groups = []
    for label, delays, times in [
        ("A", [305, 290, 300], [4400, 4350, 4500]),
        ("B", [210, 220, 215], [3500, 3550, 3450]),
    ]:
        rows = [sample(dict(zip(METRICS, (d, t, 128, 128000 / t)))) for d, t in zip(delays, times)]
        groups.append({"label": label, "runs": rows})
    return {"version": __version__, "demo": True, "warmups": 0, "max_tokens": 128, "series": groups}


def models(port, show=False):
    ids = engine.list_models(port)
    if not ids:
        raise BenchError("No models found. Load a local chat model and check the server.")
    if show:
        print("Local model IDs (visible only in this terminal):")
        for index, name in enumerate(ids, 1):
            print(f"  {index:>2}  {ascii(name)}")
    return ids


def measure(ids, choices, port, runs, warmups, max_tokens):
    if not 1 <= len(choices) <= 2 or len(set(choices)) != len(choices):
        raise BenchError("Pick one model or two different model numbers.")
    if any(n < 1 or n > len(ids) for n in choices):
        raise BenchError("Model number out of range. Check the current model list.")
    if not 1 <= runs <= 50 or not 0 <= warmups <= 5:
        raise BenchError("Choose 1-50 measured runs and 0-5 warm-ups.")
    groups = []
    for letter, index in zip("AB", choices):
        rows = []
        for step in range(1 - warmups, runs + 1):
            phase = f"run {step}/{runs}" if step > 0 else "warm-up"
            print(f"  {letter}  {phase}", flush=True)
            result = engine.run_once(ids[index - 1], port=port, max_tokens=max_tokens)
            if step > 0:
                rows.append(sample(result))
        groups.append({"label": letter, "runs": rows})
    return {"version": __version__, "demo": False, "warmups": warmups,
            "max_tokens": max_tokens, "series": groups}


def summary(data):
    print("\n" + ("SYNTHETIC DEMO - no measurements" if data["demo"] else "LOCAL BENCHMARK"))
    print("Medians      First text (ms)    Total (ms)     Tokens    E2E tok/s")
    for group in data["series"]:
        fields = []
        for key in METRICS:
            values = [row[key] for row in group["runs"]]
            fields.append("N/A" if None in values else f"{median(values):.2f}")
        print(f"   {group['label']}    {fields[0]:>20}{fields[1]:>14}{fields[2]:>11}{fields[3]:>13}")
    print("E2E includes first-text delay. Missing token counts appear as N/A.")


def save_report(data):
    """Create a fresh numbered folder. Never overwrite an earlier run."""
    root = Path("reports")
    if root.is_symlink() or getattr(root, "is_junction", lambda: False)():
        raise BenchError("Use a regular reports directory.")
    root.mkdir(exist_ok=True, mode=0o700)
    stem = "demo" if data["demo"] else "run"
    html = report.render(data)
    raw = json.dumps(data, allow_nan=False, indent=2)
    for number in range(1, 10001):
        directory = root / f"{stem}-{number:03}"
        try:
            directory.mkdir(mode=0o700)
        except FileExistsError:
            continue
        for filename, body in (("report.html", html), ("metrics.json", raw)):
            with (directory / filename).open("x", encoding="utf-8") as file:
                file.write(body + "\n")
        return directory
    raise BenchError("Too many existing reports.")


def show_memory(params_b=None, bits=None):
    if params_b is not None:
        for width in bits or [4, 8, 16]:
            try:
                size = hardware.weights_gib(params_b, width)
            except ValueError:
                raise BenchError("Use positive finite parameters and bit widths.") from None
            print(f"{params_b:g}B at {width:g} bits/weight: {size:.2f} GiB")
        print("Weights only. Allow extra space for metadata, KV cache and runtime buffers.")
    elif bits:
        raise BenchError("Supply --params-b when comparing bit widths.")
    info = hardware.detect()
    amount = info["ram_gib"]
    kind = "Unified memory" if info["unified"] else "Physical RAM"
    print(f"{kind}: {amount:.2f} GiB" if amount else f"{kind}: unknown")
    if info["unified"]:
        return
    if not info["vram_gib"]:
        print("NVIDIA VRAM: unavailable")
    for index, capacity in enumerate(info["vram_gib"], 1):
        print(f"GPU {index} total VRAM: {capacity:.2f} GiB")


def interactive():
    print(f"LocalLLM-Bench {__version__}  |  No telemetry")
    print("  1  Try a synthetic A/B report (offline)")
    print("  2  Benchmark local chat models (shows model IDs in this window)")
    print("  3  Check total memory and estimate weight size")
    print("  0  Exit")
    mode = input("Choose [1]: ").strip() or "1"
    if mode == "0":
        return None
    if mode == "1":
        return synthetic()
    if mode == "2":
        port = int(input("Local server port [1234]: ").strip() or "1234")
        ids = models(port, show=True)
        numbers = input("One or two chat model numbers, e.g. 1 or 1 2: ").split()
        return measure(ids, [int(n) for n in numbers], port, 3, 1, 128)
    if mode == "3":
        value = input("Billions of parameters (Enter for hardware only): ").strip()
        show_memory(float(value) if value else None)
        return None
    raise BenchError("Choose 0, 1, 2 or 3.")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="action")
    demo = commands.add_parser("demo", help="show a synthetic two-series report")
    listing = commands.add_parser("models", help="show local model IDs in the terminal")
    memory = commands.add_parser("memory", help="show capacities and optional weight estimates")
    memory.add_argument("--params-b", type=float, help="billions of parameters")
    memory.add_argument("--bits", type=float, nargs="+", help="effective bits per weight")
    run = commands.add_parser("run", help="test one or two local models")
    for cmd in (listing, run):
        cmd.add_argument("--port", type=int, default=1234, help="127.0.0.1 port (default 1234)")
    for cmd in (demo, run):
        cmd.add_argument("--save", action="store_true", help="save local HTML and JSON")
    run.add_argument("--models", type=int, nargs="+", required=True, metavar="N",
                     help="one or two positions from the current model list, starting at 1")
    run.add_argument("--runs", type=int, default=3)
    run.add_argument("--warmups", type=int, default=1)
    run.add_argument("--max-tokens", type=int, default=128)
    args = parser.parse_args(argv)
    try:
        if args.action == "models":
            models(args.port, show=True)
            return 0
        if args.action == "memory":
            show_memory(args.params_b, args.bits)
            return 0
        if args.action == "run":
            data = measure(models(args.port), args.models, args.port, args.runs,
                           args.warmups, args.max_tokens)
        elif args.action == "demo":
            data = synthetic()
        else:
            data = interactive()
        if data:
            summary(data)
            save = args.save if args.action else input("Save local HTML and JSON? [y/N]: ").lower() == "y"
            if save:
                dest = save_report(data)
                print(f"Saved {dest}/report.html and {dest}/metrics.json")
        return 0
    except BenchError as error:
        print(f"Error: {error}", file=sys.stderr)
    except (ValueError, OverflowError):
        print("Invalid numeric input or measurement.", file=sys.stderr)
    except OSError:
        print("Cannot write the report or access a local resource.", file=sys.stderr)
    except (EOFError, KeyboardInterrupt):
        print("\nStopped.", file=sys.stderr)
        return 130
    return 1


if __name__ == "__main__":
    sys.exit(main())
