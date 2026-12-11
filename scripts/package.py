"""Build a clean source archive of NEXUS OS.

Usage:  backend/.venv/Scripts/python scripts/package.py [output.zip]

Excludes dependencies, virtualenvs, caches, databases, build output and secrets so the
archive is reproducible and safe to share.
"""
from __future__ import annotations

import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXCLUDED_DIRS = {
    "node_modules",
    ".venv",
    "__pycache__",
    ".pytest_cache",
    ".sandbox",
    "data",
    "dist",
    ".vite",
    ".mypy_cache",
}
EXCLUDED_FILES = {".env", ".DS_Store", "Thumbs.db"}
EXCLUDED_SUFFIXES = {
    ".pyc",
    ".pyo",
    ".log",
    ".zip",
    ".db",
    ".db-wal",
    ".db-shm",
    ".tsbuildinfo",
}


def included(path: Path) -> bool:
    if any(part in EXCLUDED_DIRS for part in path.parts):
        return False
    if path.name in EXCLUDED_FILES:
        return False
    return not (path.suffix in EXCLUDED_SUFFIXES or path.name.endswith(".db-wal"))


def main() -> int:
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "NEXUS-OS.zip"
    files = sorted(
        path
        for path in ROOT.rglob("*")
        for path in [path]
        if path.is_file() and included(path.relative_to(ROOT))
    )
    if not files:
        print("nothing to package", file=sys.stderr)
        return 1

    target.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for path in files:
            archive.write(path, Path(ROOT.name) / path.relative_to(ROOT))

    size = target.stat().st_size / 1024
    print(f"wrote {target} ({len(files)} files, {size:.0f} KiB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
