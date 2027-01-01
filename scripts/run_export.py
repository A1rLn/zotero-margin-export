#!/usr/bin/env python3
"""Pure-stdlib launcher for zotero-margin-export.

Resolves a Python interpreter with PyMuPDF installed in this order:
  1. $ZOTERO_EXPORT_PYTHON (if set and importable)
  2. Current Python interpreter (if `import pymupdf` succeeds)
  3. Cached skill venv (~/.cache/zotero-margin-export/venv)
  4. `uv run` with PEP 723 inline dependency
  5. Fallback auto-bootstrap into ~/.cache/zotero-margin-export/venv via pip
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import venv
from pathlib import Path

HERE = Path(__file__).resolve().parent
MAIN_SCRIPT = HERE / "export_zotero_annotations.py"
CACHE_VENV = Path.home() / ".cache" / "zotero-margin-export" / "venv"
REQ = "PyMuPDF>=1.24.0"


def _venv_python(venv_dir: Path) -> Path:
    if os.name == "nt":
        return venv_dir / "Scripts" / "python.exe"
    return venv_dir / "bin" / "python"


def _has_pymupdf(python_exe: str | Path) -> bool:
    try:
        proc = subprocess.run(
            [str(python_exe), "-c", "import pymupdf"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=10,
            check=False,
        )
        return proc.returncode == 0
    except Exception:
        return False


def _resolve_command(argv: list[str]) -> list[str]:
    env_py = os.environ.get("ZOTERO_EXPORT_PYTHON", "").strip()
    if env_py and Path(env_py).exists() and _has_pymupdf(env_py):
        return [env_py, str(MAIN_SCRIPT), *argv]

    if _has_pymupdf(sys.executable):
        return [sys.executable, str(MAIN_SCRIPT), *argv]

    # Also reuse BABELDOC_PYTHON silently if it already has PyMuPDF installed
    alt_py = os.environ.get("BABELDOC_PYTHON", "").strip()
    if alt_py and Path(alt_py).exists() and _has_pymupdf(alt_py):
        return [alt_py, str(MAIN_SCRIPT), *argv]

    cached_py = _venv_python(CACHE_VENV)
    if cached_py.exists() and _has_pymupdf(cached_py):
        return [str(cached_py), str(MAIN_SCRIPT), *argv]

    uv_exe = shutil.which("uv")
    if uv_exe:
        return [uv_exe, "run", str(MAIN_SCRIPT), *argv]

    print(
        f"[zotero-margin-export] Bootstrapping PyMuPDF into {CACHE_VENV} ...",
        file=sys.stderr,
    )
    CACHE_VENV.parent.mkdir(parents=True, exist_ok=True)
    if not cached_py.exists():
        venv.create(CACHE_VENV, with_pip=True)
    subprocess.run(
        [str(cached_py), "-m", "pip", "install", "--quiet", REQ],
        check=True,
    )
    return [str(cached_py), str(MAIN_SCRIPT), *argv]


def main() -> int:
    cmd = _resolve_command(sys.argv[1:])
    proc = subprocess.run(cmd, check=False)
    return proc.returncode


if __name__ == "__main__":
    raise SystemExit(main())
