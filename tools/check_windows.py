"""Verify the ZIP contents everywhere. Exercise the private interpreter on Windows."""

import json
import os
import subprocess
import tempfile
import zipfile
from pathlib import Path, PurePosixPath

if __package__:
    from .build_windows import APPLICATION, ARCHIVE, FOLDER, REQUIRED, ROOT, STARTERS, build, launcher
else:
    from build_windows import APPLICATION, ARCHIVE, FOLDER, REQUIRED, ROOT, STARTERS, build, launcher


def inspect_bundle(archive):
    expected = {*REQUIRED, *STARTERS, APPLICATION, "Readme.txt", "LICENSE"}
    seen = set()
    for entry in archive.infolist():
        path = PurePosixPath(entry.filename)
        if (
            entry.is_dir()
            or not path.is_relative_to(FOLDER)
            or ".." in path.parts
            or "\\" in entry.filename
            or ":" in entry.filename
            or path.as_posix() != entry.filename
            or entry.filename.casefold() in seen
            or entry.external_attr >> 16 != 0o100644
            or entry.date_time != (1980, 1, 1, 0, 0, 0)
            or {"site-packages", "__pycache__", "reports", "models"} & set(path.parts)
        ):
            raise ValueError("Unexpected portable ZIP entry.")
        seen.add(entry.filename.casefold())
        expected.discard(path.relative_to(FOLDER).as_posix())
    if expected or archive.testzip() is not None:
        raise ValueError("Corrupt or incomplete Windows bundle.")
    if archive.read(FOLDER + "/" + APPLICATION) != build():
        raise ValueError("Bundled application differs from this source tree.")
    for name, mode in STARTERS.items():
        if archive.read(FOLDER + "/" + name) != launcher(mode):
            raise ValueError("Unexpected Windows launcher.")


def smoke(root):
    python = root / "python/python.exe"
    env = os.environ.copy()
    env["TCL_LIBRARY"] = str(root / "python/tcl/tcl8.6")
    env["TK_LIBRARY"] = str(root / "python/tcl/tk8.6")
    env.pop("TCLLIBPATH", None)

    def run(*cmd):
        return subprocess.run(
            [python, "-I", "-S", "-B", "-X", "utf8", *cmd],
            cwd=root,
            env=env,
            check=True,
            capture_output=True,
            timeout=60,
        ).stdout

    data = json.loads(run(APPLICATION, "demo", "--json", "--save", "--lang", "zh", "--csv"))
    folder = root / "reports/demo-001"
    if (
        data["demo"] is not True
        or json.loads((folder / "metrics.json").read_bytes()) != data
        or "模拟数据" not in (folder / "report.html").read_text(encoding="utf-8")
        or not (folder / "metrics.csv").is_file()
    ):
        raise RuntimeError("The offline demo failed.")
    run(
        "-c",
        f"""
import sys
sys.path.insert(0,{APPLICATION!r})
from llmbench import desktop,monitor
import tkinter as tk
root=tk.Tk()
app=desktop.App(root,"zh")
root.update()
assert app.data["demo"]
dialog=app._advanced()
root.update()
dialog.destroy()
app._switch()
app._navigate("memory")
root.update()
app.close()
assert monitor._cpu_ticks() is not None
""",
    )
    subprocess.run(
        ["cmd.exe", "/d", "/c", "Terminal.cmd"],
        cwd=root,
        env=env,
        check=True,
        input=b"0\r\n",
        capture_output=True,
        timeout=60,
    )


def main():
    with zipfile.ZipFile(ROOT / "dist" / ARCHIVE) as archive:
        inspect_bundle(archive)
        print("Portable ZIP integrity, license notices and source identity passed.")
        if os.name == "nt":
            with tempfile.TemporaryDirectory(prefix="Local test ") as temp:
                directory = Path(temp) / "中文 test"
                archive.extractall(directory)
                smoke(directory / FOLDER)
            print("Bundled Python, terminal launcher, Tk and exports passed.")


if __name__ == "__main__":
    main()
