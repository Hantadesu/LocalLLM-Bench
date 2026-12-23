"""Build the portable Windows x64 ZIP on any OS with Python 3.14+ and zstd.

Only an explicit --download uses the network. The archive is verified before
parsing. Read members in memory and never extract or run upstream build scripts.
"""

import argparse
import hashlib
import io
import sys
import tarfile
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath

if __package__:
    from .build_zipapp import ROOT, build
else:
    from build_zipapp import ROOT, build

VERSION = "3.13.18"
RELEASE = "20261215"
URL = (
    "https://github.com/astral-sh/python-build-standalone/releases/download/"
    f"{RELEASE}/cpython-{VERSION}%2B{RELEASE}-x86_64-pc-windows-msvc-pgo-full.tar.zst"
)
SHA256 = "3a46491073f9dfbd0174fc62cba52e0432e17becc531a5cb8e3502e9000540d8"
SIZE = 46240218
FOLDER = "LocalLLM-Bench"
ARCHIVE = FOLDER + "-Windows-x64.zip"
APPLICATION = FOLDER + ".pyz"
REQUIRED = {
    "python/python.exe",
    "python/python313.dll",
    "python/Lib/os.py",
    "python/Lib/encodings/__init__.py",
    "python/Lib/tkinter/__init__.py",
    "python/DLLs/_tkinter.pyd",
    "python/DLLs/tcl86t.dll",
    "python/DLLs/tk86t.dll",
    "python/tcl/tcl8.6/init.tcl",
    "python/tcl/tk8.6/tk.tcl",
    "python/LICENSE.txt",
    "python/licenses/LICENSE.tcl.txt",
    "python/tcl/tk8.6/license.terms",
    "python/licenses/LICENSE.openssl-3.txt",
    "python/licenses/LICENSE.libffi.txt",
    "python/vcruntime140.dll",
    "python/DLLs/_socket.pyd",
    "python/DLLs/_ctypes.pyd",
}
EXCLUDED = {
    "__pycache__",
    "test",
    "tests",
    "ensurepip",
    "site-packages",
    "venv",
    "idlelib",
    "turtledemo",
    "demos",
    "nmake",
    "__phello__",
}
STARTERS = {"Start-Windows-ZH.cmd": "gui --lang zh", "Start-Windows.cmd": "gui --lang en", "Terminal.cmd": ""}


def launcher(mode):
    lines = [
        "@echo off",
        "setlocal DisableDelayedExpansion",
        'cd /d "%~dp0" || exit /b 1',
        'set "NoDefaultCurrentDirectoryInExePath=1"',
        r'set "TCL_LIBRARY=%~dp0python\tcl\tcl8.6"',
        r'set "TK_LIBRARY=%~dp0python\tcl\tk8.6"',
        r'set "TCLLIBPATH="',
        rf'"python\python.exe" -I -S -B -X utf8 "{APPLICATION}" {mode}'.rstrip(),
        'set "RESULT=%ERRORLEVEL%"',
        'if not "%RESULT%"=="0" pause',
        "exit /b %RESULT%",
    ]
    return ("\r\n".join(lines) + "\r\n").encode("ascii")


def runtime_path(name):
    """Map only approved installed runtime files and upstream license notices."""
    path = PurePosixPath(name)
    if path.is_absolute() or "\\" in name or ":" in name or ".." in path.parts or path.as_posix() != name:
        raise ValueError("Invalid archive member.")
    if path.parts[:2] == ("python", "licenses") and path.suffix == ".txt":
        return name
    if path.parts[:2] != ("python", "install") or len(path.parts) < 3:
        return None
    target = PurePosixPath(*path.parts[2:])
    if set(target.parts) & EXCLUDED or target.name.startswith(("_test", "_ctypes_test")):
        return None
    if len(target.parts) == 1:
        if target.suffix not in (".dll", ".exe") and target.name != "LICENSE.txt":
            return None
    elif target.parts[0] == "Lib":
        if target.suffix != ".py":
            return None
    elif target.parts[0] == "DLLs":
        if target.suffix not in (".dll", ".pyd"):
            return None
    elif target.parts[0] == "tcl":
        if target.suffix in (".lib", ".sh", ".pdb"):
            return None
    else:
        return None
    return "python/" + target.as_posix()


def verify(raw):
    if len(raw) != SIZE or hashlib.sha256(raw).hexdigest() != SHA256:
        raise ValueError("Unexpected runtime size or SHA-256. No files were unpacked.")


def _members(raw):
    verify(raw)
    seen = set()
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r|zst") as tar:
        for member in tar:
            if member.isdir():
                continue
            path = runtime_path(member.name)
            if path is None:
                continue
            if not member.isfile() or path.casefold() in seen:
                raise ValueError("Unexpected type or duplicate runtime entry.")
            seen.add(path.casefold())
            with tar.extractfile(member) as f:
                yield path, f.read()
    if any(key.casefold() not in seen for key in REQUIRED):
        raise ValueError("Runtime is incomplete.")


def _portable_files():
    yield APPLICATION, build()
    for name in (
        "LICENSE",
        "README.md",
        "README.zh-CN.md",
        "CHANGELOG.md",
        "SECURITY.md",
        "docs/measurements.md",
    ):
        yield name, (ROOT / name).read_bytes().replace(b"\r\n", b"\n")
    for name in ("docs/demo-en.png", "docs/demo-zh.png"):
        yield name, (ROOT / name).read_bytes()
    for name, mode in STARTERS.items():
        yield name, launcher(mode)
    yield (
        "Readme.txt",
        (
            "LocalLLM-Bench  |  Windows x64\n\n"
            "请将整个压缩包解压至可写的本地目录，双击 Start-Windows-ZH.cmd 打开中文版。\n"
            "无需安装 Python。测试前请自行启动可信的本机模型服务。离线演示不需要服务。\n"
            "仅在主动保存后，报告才会写入同目录下的 reports 文件夹。\n\n"
            "Extract the entire ZIP into a writable local folder. Double-click Start-Windows.cmd for English,\n"
            "Start-Windows-ZH.cmd for Chinese or Terminal.cmd for the terminal menu.\n"
            "Python is bundled. No model or inference service is included. The demo works fully offline.\n"
            "Start a trusted loopback service for measurements. Saved reports are under reports.\n\n"
            "Command line example\n"
            r"python\python.exe -I -S -B -X utf8 LocalLLM-Bench.pyz demo --save --lang zh" + "\n\n"
            f"CPython {VERSION} from Astral python-build-standalone {RELEASE}\n{URL}\nSHA-256 {SHA256}\n"
            "The runtime includes selected installed files only. See LICENSE, python/LICENSE.txt,\n"
            "python/licenses and python/tcl/tk8.6/license.terms for license notices.\n"
        )
        .replace("\n", "\r\n")
        .encode("utf-8-sig"),
    )


def build_windows(raw):
    target = io.BytesIO()
    with zipfile.ZipFile(target, "w") as archive:
        for source in (_members(raw), _portable_files()):
            for path, content in source:
                info = zipfile.ZipInfo(FOLDER + "/" + path)
                info.create_system = 3
                info.external_attr = 0o100644 << 16
                archive.writestr(info, content, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
    return target.getvalue()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--runtime", type=Path, help="local copy of the exact full Windows runtime archive")
    source.add_argument(
        "--download", action="store_true", help="fetch the pinned CPython release from GitHub"
    )
    args = parser.parse_args()
    if sys.version_info < (3, 14):
        parser.error("Use Python 3.14+ with zstd to build the Windows distribution.")
    if args.download:
        with urllib.request.urlopen(URL, timeout=120) as stream:
            raw = stream.read(SIZE + 1)
    else:
        with args.runtime.open("rb") as stream:
            raw = stream.read(SIZE + 1)
    payload = build_windows(raw)
    output = ROOT / "dist" / ARCHIVE
    output.parent.mkdir(exist_ok=True)
    if output.parent.resolve() != output.parent or output.is_symlink():
        raise SystemExit("Use an ordinary build folder.")
    output.write_bytes(payload)
    print(f"Built dist/{ARCHIVE} ({len(payload):,} bytes)")


if __name__ == "__main__":
    main()
