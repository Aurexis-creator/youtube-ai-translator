"""Application settings.

All settings come from environment variables (or ``backend/.env``) so no
secrets are ever hardcoded. API keys live **only** on the backend; the
browser extension never sees them.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

try:
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover - dotenv is optional
    def load_dotenv(*_args, **_kwargs):  # type: ignore[misc]
        return False

ROOT_DIR = Path(__file__).resolve().parent.parent
load_dotenv(ROOT_DIR / ".env")
load_dotenv(ROOT_DIR / "backend" / ".env")

logger = logging.getLogger(__name__)


def _str(name: str, default: str) -> str:
    # An empty value in .env (e.g. "TRANSLATION_MODEL=") means "use the default".
    return (os.getenv(name) or default).strip()


def _int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)).strip())
    except ValueError:
        logger.warning("Invalid int for %s, using default %s", name, default)
        return default


def _float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)).strip())
    except ValueError:
        logger.warning("Invalid float for %s, using default %s", name, default)
        return default


def _bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _headers(name: str) -> dict[str, str]:
    """Parse 'Header: value, Header2: value2' style header config."""
    raw = _str(name, "")
    headers: dict[str, str] = {}
    for part in raw.split(","):
        if ":" in part:
            key, value = part.split(":", 1)
            if key.strip() and value.strip():
                headers[key.strip()] = value.strip()
    return headers


@dataclass
class Settings:
    # server
    host: str = "127.0.0.1"
    port: int = 8765
    log_level: str = "INFO"
    cors_origins: str = "*"

    # providers
    # 9Router (local OpenAI-compatible router, default http://localhost:20128/v1)
    airouter_base_url: str = "http://localhost:20128/v1"
    airouter_api_key: str = ""
    airouter_combo: str = ""
    airouter_transcription_model: str = ""
    airouter_translation_model: str = ""
    airouter_transcription_mode: str = "chat"
    custom_transcription_url: str = ""
    custom_translation_url: str = ""
    custom_transcription_headers: dict = field(default_factory=dict)
    custom_translation_headers: dict = field(default_factory=dict)
    provider_max_retries: int = 3

    # languages
    source_language: str = "en"
    target_language: str = "fa"

    # pipeline tuning
    max_window_seconds: float = 10.0
    min_window_seconds: float = 1.0
    silence_seconds: float = 0.7
    silence_threshold: float = 0.006
    overlap_seconds: float = 1.0
    context_window: int = 6
    transcript_batch_size: int = 12
    transcript_concurrency: int = 4

    # saved translations (one JSON file per video + language)
    cache_enabled: bool = True
    cache_dir: str = "cache"

    # translation prompt
    translation_prompt: str = ""
    glossary: str = ""

    # demo mode
    demo_default: bool = False
    demo_interval_seconds: float = 3.0

    @property
    def glossary_list(self) -> list[str]:
        return [term.strip() for term in self.glossary.split(",") if term.strip()]

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings(
        host=_str("BACKEND_HOST", "127.0.0.1"),
        port=_int("BACKEND_PORT", 8765),
        log_level=_str("LOG_LEVEL", "INFO"),
        cors_origins=_str("CORS_ORIGINS", "*"),
        airouter_base_url=_str("AIROUTER_BASE_URL", "http://localhost:20128/v1"),
        airouter_api_key=_str("AIROUTER_API_KEY", ""),
        airouter_combo=_str("AIROUTER_COMBO", ""),
        airouter_transcription_model=_str("AIROUTER_TRANSCRIPTION_MODEL", ""),
        airouter_translation_model=_str("AIROUTER_TRANSLATION_MODEL", ""),
        airouter_transcription_mode=_str("AIROUTER_TRANSCRIPTION_MODE", "chat").lower(),
        custom_transcription_url=_str("CUSTOM_TRANSCRIPTION_URL", ""),
        custom_translation_url=_str("CUSTOM_TRANSLATION_URL", ""),
        custom_transcription_headers=_headers("CUSTOM_TRANSCRIPTION_HEADERS"),
        custom_translation_headers=_headers("CUSTOM_TRANSLATION_HEADERS"),
        provider_max_retries=_int("PROVIDER_MAX_RETRIES", 3),
        source_language=_str("SOURCE_LANGUAGE", "en"),
        target_language=_str("TARGET_LANGUAGE", "fa"),
        max_window_seconds=_float("MAX_WINDOW_SECONDS", 10.0),
        min_window_seconds=_float("MIN_WINDOW_SECONDS", 1.0),
        silence_seconds=_float("SILENCE_SECONDS", 0.7),
        silence_threshold=_float("SILENCE_THRESHOLD", 0.006),
        overlap_seconds=_float("OVERLAP_SECONDS", 1.0),
        context_window=_int("CONTEXT_WINDOW", 6),
        transcript_batch_size=_int("TRANSCRIPT_BATCH_SIZE", 12),
        transcript_concurrency=_int("TRANSCRIPT_CONCURRENCY", 4),
        cache_enabled=_bool("CACHE_ENABLED", True),
        cache_dir=_str("CACHE_DIR", "cache"),
        translation_prompt=_str("TRANSLATION_PROMPT", ""),
        glossary=_str("GLOSSARY", ""),
        demo_default=_bool("DEMO_MODE", False),
        demo_interval_seconds=_float("DEMO_INTERVAL_SECONDS", 3.0),
    )
