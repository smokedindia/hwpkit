#!/usr/bin/env python3
"""Headless conversion through rhwp (github.com/edwardkim/rhwp): macOS, Windows, Linux.

    engine_rhwp.py --check      exit 0 when ready, 20 when not installed
    engine_rhwp.py --install    download the pinned release, verify its SHA-256, unpack it

Handles .hwp -> .hwpx, .hwp/.hwpx -> .pdf and .hwpx -> .hwp. Stdlib only.
"""

from __future__ import annotations

import hashlib
import io
import os
import platform
import secrets
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath

VERSION = "0.9.3"
BASE_URL = f"https://github.com/edwardkim/rhwp/releases/download/v{VERSION}/"
# From the release's SHA256SUMS.txt. Update together with VERSION.
SHA256 = {
    "linux-aarch64.tar.gz": "ce88b04194046daec4ba2cea05180baddd7451c38ed8631291a34a203fc5c330",
    "linux-x86_64.tar.gz": "a926c0277572b40c977ec0721de09b45d11d2518c883bab652f7911418e41128",
    "macos-aarch64.tar.gz": "74604840d56a14f817e10f1728c8cf6f61ca4b418e07e3fedd967e9b0bfb046f",
    "macos-x86_64.tar.gz": "a6464e576b2040b8b0cc571c6b39e1fae15754c7d21125b162a5d8f53e22b675",
    "windows-aarch64.zip": "dc107c22b1e39f0bd4a00454b69ae68240c220471f23077486f830295cb87b02",
    "windows-x86_64.zip": "07054649e84507c05bd412fac9c95a45b002b36c6403e2b5efdb53df30b9ae8c",
}
HOME_DIR = Path.home() / ".local" / "share" / "hwpkit" / f"rhwp-{VERSION}"
INSTALL_HINT = f'run `"{sys.executable}" "{Path(__file__).resolve()}" --install`'


class RhwpError(Exception):
    """code is one of: "env", "encrypted", "failed"."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def binary() -> Path | None:
    """HWPKIT_RHWP if set, else the copy --install made (a copy on PATH may be another version)."""
    env = os.environ.get("HWPKIT_RHWP")
    path = Path(env) if env else HOME_DIR / ("rhwp.exe" if os.name == "nt" else "rhwp")
    return path if path.is_file() else None


def available() -> bool:
    return binary() is not None


def supports(src_suffix: str, fmt: str) -> bool:
    return (src_suffix, fmt) in {(".hwp", "hwpx"), (".hwpx", "hwp"), (".hwp", "pdf"), (".hwpx", "pdf")}


# ---------------------------------------------------------------- install

def asset(system: str | None = None, machine: str | None = None) -> str:
    system, machine = system or platform.system(), machine or platform.machine()
    os_name = {"Darwin": "macos", "Windows": "windows", "Linux": "linux"}.get(system)
    arch = {"arm64": "aarch64", "aarch64": "aarch64", "x86_64": "x86_64", "amd64": "x86_64"}.get(machine.lower())
    key = f"{os_name}-{arch}.{'zip' if os_name == 'windows' else 'tar.gz'}"
    if key not in SHA256:
        raise RhwpError("env", f"rhwp has no build for {system} {machine}")
    return key


def _download(url: str) -> bytes:
    try:
        with urllib.request.urlopen(url, timeout=60) as r:
            return r.read()
    except OSError as e:
        # Some Python installs have no CA certificates; curl uses the system's.
        curl = shutil.which("curl")
        if curl:
            r = subprocess.run([curl, "-fsSL", url], capture_output=True)
            if r.returncode == 0:
                return r.stdout
        raise RhwpError("env", f"cannot download {url}: {e}") from e


def _files(name: str, data: bytes):
    """(path below the archive's top folder, content) for each regular file."""
    if name.endswith(".zip"):
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            pairs = [(i.filename, z.read(i)) for i in z.infolist() if not i.is_dir()]
    else:
        with tarfile.open(fileobj=io.BytesIO(data)) as t:
            pairs = [(m.name, t.extractfile(m).read()) for m in t.getmembers() if m.isfile()]
    for path, content in pairs:
        parts = PurePosixPath(path.replace("\\", "/")).parts[1:]
        if not parts or ".." in parts or any(":" in p for p in parts):
            raise RhwpError("env", f"unexpected path in archive: {path}")
        yield Path(*parts), content


def install() -> Path:
    key = asset()
    name = f"rhwp-v{VERSION}-{key}"
    print(f"downloading {BASE_URL}{name}", file=sys.stderr)
    data = _download(BASE_URL + name)
    got = hashlib.sha256(data).hexdigest()
    if got != SHA256[key]:
        raise RhwpError("env", f"checksum mismatch for {name}: got {got}, want {SHA256[key]}")
    HOME_DIR.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=HOME_DIR.parent, prefix=".rhwp-") as tmp:
        new = Path(tmp) / "new"
        for path, content in _files(name, data):
            (new / path).parent.mkdir(parents=True, exist_ok=True)
            (new / path).write_bytes(content)
        exe = new / ("rhwp.exe" if os.name == "nt" else "rhwp")
        exe.chmod(0o755)
        _run([str(exe), "--version"], 60)
        if HOME_DIR.exists():
            HOME_DIR.rename(Path(tmp) / "old")
        new.rename(HOME_DIR)
    return HOME_DIR


# ---------------------------------------------------------------- convert

def _run(cmd: list[str], timeout: float) -> None:
    try:
        r = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, encoding="utf-8",
                           errors="replace", timeout=timeout)
    except subprocess.TimeoutExpired as e:
        raise RhwpError("failed", f"rhwp timed out after {timeout:g}s") from e
    except OSError as e:
        raise RhwpError("env", f"cannot run {cmd[0]}: {e}") from e
    if r.returncode != 0:
        lines = [ln for ln in (r.stdout + r.stderr).splitlines() if ln.strip()]
        message = lines[-1] if lines else "no output"
        if os.name == "nt" and not lines:
            message += "; if rhwp never starts, install the Microsoft Visual C++ Redistributable"
        code = "encrypted" if "비밀번호" in message or "암호" in message else "failed"
        raise RhwpError(code, f"exit {r.returncode}: {message}")


def convert(src: Path, dest: Path, timeout: float = 300) -> None:
    """Convert src to dest by suffix. dest is replaced atomically or left untouched."""
    exe = binary()
    if exe is None:
        raise RhwpError("env", f"rhwp is not installed; {INSTALL_HINT}")
    fmt = dest.suffix.lower().lstrip(".")
    if not supports(src.suffix.lower(), fmt):
        raise RhwpError("failed", f"rhwp cannot convert {src.suffix} to .{fmt}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    # rhwp overwrites its output without asking, so it only ever sees a temporary name.
    tmp = dest.with_name(f".hwpkit-{secrets.token_hex(4)}.{fmt}")
    cmd = {"hwpx": ["export-hwpx", str(src), str(tmp), "--verify"],
           "hwp": ["convert", str(src), str(tmp), "--verify"],
           "pdf": ["export-pdf", str(src), "-o", str(tmp)]}[fmt]
    try:
        _run([str(exe), *cmd], timeout)
        if not tmp.is_file() or tmp.stat().st_size == 0:
            raise RhwpError("failed", "rhwp exited 0 but wrote no output")
        os.replace(tmp, dest)
    finally:
        if tmp.exists():
            tmp.unlink()


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    if sys.argv[1:] == ["--check"]:
        if available():
            print(f"rhwp engine ready ({binary()})")
            sys.exit(0)
        print(f"rhwp engine not installed; {INSTALL_HINT}", file=sys.stderr)
        sys.exit(20)
    if sys.argv[1:] == ["--install"]:
        try:
            print(f"installed rhwp {VERSION} in {install()}")
        except RhwpError as err:
            sys.exit(f"hwpkit: {err}")
        sys.exit(0)
    print("usage: engine_rhwp.py --check | --install", file=sys.stderr)
    sys.exit(2)
