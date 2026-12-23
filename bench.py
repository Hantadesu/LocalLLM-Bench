"""Run LocalLLM-Bench directly from an extracted source folder."""

from llmbench import engine, hardware
from llmbench.cli import main, show_memory, summary
from llmbench.metrics import METRICS, sample
from llmbench.runner import synthetic
from llmbench.storage import save_report
from llmbench.transport import BenchError

# Keep the original convenience imports available for existing scripts.
__all__ = [
    "METRICS",
    "BenchError",
    "engine",
    "hardware",
    "main",
    "sample",
    "save_report",
    "show_memory",
    "summary",
    "synthetic",
]

if __name__ == "__main__":
    raise SystemExit(main())
