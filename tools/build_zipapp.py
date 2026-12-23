"""Build the portable Python application from an explicit list of source files."""

import io
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGE_FILES = (
    "__init__.py",
    "__main__.py",
    "cli.py",
    "desktop.py",
    "engine.py",
    "hardware.py",
    "insights.py",
    "labels.py",
    "metrics.py",
    "monitor.py",
    "report.css",
    "report.py",
    "runner.py",
    "storage.py",
    "transport.py",
    "workloads.py",
)


def build(root=ROOT):
    """Use fixed metadata. Never include a directory tree, machine paths or caches."""
    content = io.BytesIO()
    entries = {"__main__.py": "llmbench/__main__.py", "LICENSE": "LICENSE"}
    entries.update({f"llmbench/{name}": f"llmbench/{name}" for name in PACKAGE_FILES})
    with zipfile.ZipFile(content, "w") as archive:
        for name, source in entries.items():
            path = root / source
            if path.resolve() != path or not path.is_file():
                raise ValueError("Expected ordinary source files.")
            info = zipfile.ZipInfo(name)
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            archive.writestr(info, path.read_bytes().replace(b"\r\n", b"\n"))
    return content.getvalue()


if __name__ == "__main__":
    output = ROOT / "dist" / "LocalLLM-Bench.pyz"
    output.parent.mkdir(exist_ok=True)
    if output.parent.resolve() != output.parent or output.is_symlink():
        raise SystemExit("Use an ordinary build folder.")
    output.write_bytes(build())
    print("Built dist/LocalLLM-Bench.pyz")
