"""Path validation and shared HTTP error types.

All project files live in SQLite, and any materialisation to disk happens in a
throw-away sandbox directory. This module enforces canonical relative paths so
that traversal (`..`), absolute paths and drive letters never reach a filesystem
operation.
"""
from __future__ import annotations

import re
from pathlib import Path, PurePosixPath

MAX_FILE_BYTES = 400_000
MAX_FILES_PER_PROJECT = 400
MAX_PATH_LENGTH = 180

_LANGUAGE_BY_EXT = {
    ".py": "python",
    ".js": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".jsx": "javascript",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".html": "html",
    ".htm": "html",
    ".css": "css",
    ".scss": "css",
    ".json": "json",
    ".md": "markdown",
    ".sql": "sql",
    ".yml": "yaml",
    ".yaml": "yaml",
    ".toml": "toml",
    ".txt": "plaintext",
    ".sh": "shell",
    ".env": "dotenv",
}

_BLOCKED_EXTENSIONS = {
    ".exe", ".dll", ".so", ".dylib", ".bin", ".pyc", ".class", ".jar",
    ".zip", ".png", ".jpg", ".jpeg", ".gif", ".pdf", ".woff", ".woff2",
}

RESERVED_WINDOWS_NAMES = {
    "con", "prn", "aux", "nul",
    *(f"com{i}" for i in range(1, 10)),
    *(f"lpt{i}" for i in range(1, 10)),
}


class ValidationError(ValueError):
    """Raised for invalid user input; routers translate it into HTTP 400."""


class NotFoundError(LookupError):
    """Raised when a record does not exist; routers translate it into HTTP 404."""


class ConflictError(RuntimeError):
    """Raised when the operation conflicts with current state (HTTP 409)."""


def normalise_path(raw: str) -> str:
    if not isinstance(raw, str):
        raise ValidationError("File path must be a string.")
    path = raw.strip().replace("\\", "/")
    if not path:
        raise ValidationError("File path cannot be empty.")
    if "\x00" in path:
        raise ValidationError("File path contains an invalid character.")
    if path.startswith("/") or path.startswith("~"):
        raise ValidationError("Absolute paths are not allowed.")
    if re.match(r"^[a-zA-Z]:", path):
        raise ValidationError("Drive-qualified paths are not allowed.")
    if len(path) > MAX_PATH_LENGTH:
        raise ValidationError(f"File path exceeds {MAX_PATH_LENGTH} characters.")
    parts = [part for part in path.split("/") if part not in ("", ".")]
    if any(part == ".." for part in parts):
        raise ValidationError("Path traversal ('..') is not allowed.")
    if not parts:
        raise ValidationError("File path cannot be empty.")
    for part in parts:
        if part.strip() != part:
            raise ValidationError("File path segments cannot start or end with whitespace.")
        if part.split(".")[0].lower() in RESERVED_WINDOWS_NAMES:
            raise ValidationError(f"'{part}' is a reserved filename on this platform.")
    suffix = PurePosixPath("/".join(parts)).suffix.lower()
    if suffix in _BLOCKED_EXTENSIONS:
        raise ValidationError(f"Binary file type '{suffix}' is not supported.")
    return "/".join(parts)


def validate_content(content: str) -> str:
    if not isinstance(content, str):
        raise ValidationError("File content must be text.")
    if len(content.encode("utf-8")) > MAX_FILE_BYTES:
        raise ValidationError(f"File exceeds the {MAX_FILE_BYTES // 1000} KB limit.")
    return content


def detect_language(path: str) -> str:
    lower = path.lower()
    if lower.endswith(".d.ts"):
        return "typescript"
    if "/" not in lower and lower in {"dockerfile", "makefile"}:
        return "plaintext"
    return _LANGUAGE_BY_EXT.get(PurePosixPath(lower).suffix, "plaintext")


def validate_file_count(count: int) -> None:
    if count > MAX_FILES_PER_PROJECT:
        raise ValidationError(f"A project is limited to {MAX_FILES_PER_PROJECT} files.")


def assert_within(base: Path, candidate: Path) -> Path:
    """Defence in depth for any on-disk materialisation."""
    base_resolved = base.resolve()
    target = candidate.resolve()
    if base_resolved != target and base_resolved not in target.parents:
        raise ValidationError("Resolved path escapes the sandbox root.")
    return target


def validate_executable_path(path: str, language: str) -> str:
    normalised = normalise_path(path)
    if language == "python" and not normalised.endswith(".py"):
        raise ValidationError("Python entry point must be a .py file.")
    if language in ("javascript", "typescript"):
        if not normalised.endswith((".js", ".mjs", ".cjs")):
            raise ValidationError("JavaScript execution supports .js, .mjs and .cjs files.")
    return normalised
