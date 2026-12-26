# SPDX-License-Identifier: GPL-3.0-or-later
"""Build the executable of this system: one file, with the license texts beside it, in an archive.

    python packaging/build.py [--out dist]

Run it in a fresh environment where Turbops (not editable) and PyInstaller are installed, as the build
workflow does (.github/workflows/build.yml). Steps: PyInstaller builds ``turbops`` (``turbops.exe`` on
Windows); the executable runs ``turbops --check``; the folder gets the executable, LICENSE, the licenses of
everything inside (packaging/licenses.py), INSTALL.txt and SOURCE.txt; then a .tar.gz (Linux) or .zip
(Windows) and its SHA-256. Nothing is published here."""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).parent))
import licenses  # noqa: E402  (beside this file)

# Imported lazily, or by name, so PyInstaller's analysis may not see them: collected whole.
COLLECT = ("turbops", "turboframe", "textual", "textual_vision", "asyncssh", "avt", "keyring", "aiohttp", "argon2",
           "_argon2_cffi_bindings", "ruamel.yaml")
DATA = ("turboframe", "textual")
# importlib.metadata.version() at run time; keyring finds its backends by its entry points
METADATA = ("turbops", "turboframe", "textual", "asyncssh", "keyring")
EXCLUDE = ("tkinter", "pytest", "_pytest", "PyInstaller")
# Native parts imported only when a local console opens: pywinpty (ConPTY) on Windows, collected with its DLLs.
NATIVE = ("winpty",)
# What keyring's backends import, where installed: the Secret Service on Linux, the Credential Manager on Windows.
KEYRING_PARTS = ("secretstorage", "jeepney", "win32ctypes")


def target() -> str:
    system = {"Linux": "linux", "Windows": "windows", "Darwin": "macos"}.get(platform.system(), platform.system())
    machine = platform.machine().lower().replace("amd64", "x86_64").replace("aarch64", "arm64")
    return f"{system}-{machine}"


def version() -> str:
    from importlib.metadata import version as installed

    return installed("turbops")


def pyinstaller(work: Path) -> Path:
    args = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--onefile", "--console",
            "--name", "turbops", "--distpath", str(work / "dist"), "--workpath", str(work / "work"),
            "--specpath", str(work)]
    for name in COLLECT:
        args += ["--collect-submodules", name]
    for name in DATA:
        args += ["--collect-data", name]
    for name in METADATA:
        args += ["--copy-metadata", name]
    for name in EXCLUDE:
        args += ["--exclude-module", name]
    for name in NATIVE:
        if importlib.util.find_spec(name) is not None:  # installed only where it is needed
            args += ["--collect-all", name]
    for name in KEYRING_PARTS:
        if importlib.util.find_spec(name) is not None:
            args += ["--collect-submodules", name]
    from turboframe.web.pyinstaller import hook_path  # the hosted mode's login runs before Turbops's code

    args += ["--runtime-hook", hook_path()]
    args.append(str(ROOT / "packaging" / "entry.py"))
    subprocess.run(args, check=True)
    exe = work / "dist" / ("turbops.exe" if os.name == "nt" else "turbops")
    if not exe.is_file():
        raise SystemExit(f"build: PyInstaller made no {exe.name}")
    return exe


def check(exe: Path) -> str:
    done = subprocess.run([str(exe), "--check"], capture_output=True, text=True, timeout=120)
    if done.returncode != 0 or ": ok (" not in done.stdout:
        raise SystemExit(f"build: {exe.name} --check failed ({done.returncode}):\n{done.stdout}{done.stderr}")
    return done.stdout.strip()


def source_text(ver: str) -> str:
    commit = os.environ.get("GITHUB_SHA") or _git("rev-parse", "HEAD") or "unknown"
    return (f"Turbops {ver} is free software under the GNU GPL, version 3 or later (LICENSE).\n"
            f"Its source code, the one this executable was built from:\n"
            f"  https://github.com/divengine/turbops/tree/{commit}\n"
            f"The sources of the packages inside it are where each package says (licenses/).\n")


def _git(*args: str) -> str:
    try:
        return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return ""


def assemble(exe: Path, out: Path) -> Path:
    ver = version()
    name = f"turbops-{ver}-{target()}"
    folder = out / name
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir(parents=True)
    shutil.copy2(exe, folder / exe.name)
    shutil.copy2(ROOT / "LICENSE", folder / "LICENSE.txt")
    shutil.copy2(ROOT / "packaging" / "INSTALL.txt", folder / "INSTALL.txt")
    (folder / "SOURCE.txt").write_text(source_text(ver), encoding="utf-8")
    licenses.gather(folder / "licenses")
    if os.name == "nt":
        archive = Path(shutil.make_archive(str(out / name), "zip", out, name))
    else:
        archive = Path(shutil.make_archive(str(out / name), "gztar", out, name))
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    (out / f"{archive.name}.sha256").write_text(f"{digest}  {archive.name}\n", encoding="utf-8")
    return archive


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--out", type=Path, default=ROOT / "dist")
    args = p.parse_args()
    work = ROOT / "build" / "pyinstaller"
    exe = pyinstaller(work)
    print(check(exe))
    archive = assemble(exe, args.out.resolve())
    print(f"built {archive}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
