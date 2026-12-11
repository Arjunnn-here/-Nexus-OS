"""NEXUS OS configuration.

Reads optional .env files without extra dependencies. Never logs secret values.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
ROOT_DIR = BACKEND_DIR.parent
DATA_DIR = BACKEND_DIR / "data"


def _load_env_file(path: Path) -> None:
    if not path.is_file():
        return
    try:
        for raw in path.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            if key.startswith("export "):
                key = key[7:].strip()
            value = value.strip().strip('"').strip("'")
            # Existing process environment always wins.
            os.environ.setdefault(key, value)
    except OSError:
        pass


for candidate in (ROOT_DIR / ".env", BACKEND_DIR / ".env"):
    _load_env_file(candidate)


def _flag(name: str, default: bool) -> bool:
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, "").strip() or default)
    except ValueError:
        return default


def _float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, "").strip() or default)
    except ValueError:
        return default


@dataclass(frozen=True)
class Settings:
    llm_api_key: str = field(default_factory=lambda: os.environ.get("NEXUS_LLM_API_KEY", "").strip())
    llm_base_url: str = field(
        default_factory=lambda: os.environ.get("NEXUS_LLM_BASE_URL", "https://api.openai.com/v1").strip().rstrip("/")
    )
    llm_model: str = field(default_factory=lambda: os.environ.get("NEXUS_LLM_MODEL", "gpt-4o-mini").strip())
    llm_timeout: float = field(default_factory=lambda: _float("NEXUS_LLM_TIMEOUT", 45.0))

    host: str = field(default_factory=lambda: os.environ.get("NEXUS_HOST", "127.0.0.1"))
    port: int = field(default_factory=lambda: _int("NEXUS_PORT", 8000))
    cors_origins: tuple[str, ...] = field(
        default_factory=lambda: tuple(
            item.strip()
            for item in os.environ.get(
                "NEXUS_CORS_ORIGINS", "http://127.0.0.1:5173,http://localhost:5173"
            ).split(",")
            if item.strip()
        )
    )

    db_path: Path = field(
        default_factory=lambda: Path(os.environ.get("NEXUS_DB_PATH", str(DATA_DIR / "nexus.db"))).resolve()
    )
    seed_sample: bool = field(default_factory=lambda: _flag("NEXUS_SEED_SAMPLE", True))

    sandbox_mode: str = field(default_factory=lambda: os.environ.get("NEXUS_SANDBOX", "auto").strip().lower())
    exec_timeout: int = field(default_factory=lambda: _int("NEXUS_EXEC_TIMEOUT", 10))
    exec_memory_mb: int = field(default_factory=lambda: _int("NEXUS_EXEC_MEMORY_MB", 256))
    python_image: str = field(default_factory=lambda: os.environ.get("NEXUS_PY_IMAGE", "python:3.12-alpine"))
    node_image: str = field(default_factory=lambda: os.environ.get("NEXUS_NODE_IMAGE", "node:22-alpine"))

    version: str = "1.0.0"

    @property
    def llm_configured(self) -> bool:
        return bool(self.llm_api_key)

    @property
    def llm_engine(self) -> str:
        return f"llm:{self.llm_model}" if self.llm_configured else "local-heuristic"


settings = Settings()
DATA_DIR.mkdir(parents=True, exist_ok=True)
settings.db_path.parent.mkdir(parents=True, exist_ok=True)
