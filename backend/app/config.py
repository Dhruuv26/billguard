"""Runtime settings, read from environment variables. No secrets are stored in code."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


def _int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


@dataclass
class Settings:
    max_upload_mb: int = field(default_factory=lambda: _int("MAX_UPLOAD_MB", 5))
    max_pdf_pages: int = field(default_factory=lambda: _int("MAX_PDF_PAGES", 20))
    max_ocr_pages: int = field(default_factory=lambda: _int("MAX_OCR_PAGES", 5))
    rate_limit_per_min: int = field(default_factory=lambda: _int("RATE_LIMIT_PER_MIN", 60))  # 0 disables
    trust_proxy: bool = field(default_factory=lambda: os.environ.get("TRUST_PROXY", "") == "1")
    cors_origins: list[str] = field(
        default_factory=lambda: [o.strip() for o in os.environ.get("CORS_ORIGINS", "").split(",") if o.strip()])
    static_dir: str | None = field(default_factory=lambda: os.environ.get("STATIC_DIR") or None)
    samples_dir: Path = field(default_factory=lambda: Path(__file__).resolve().parent.parent / "data" / "samples")

    # --- AI extraction (all optional; with none of these set, AI mode falls back to Rules) ---
    # Local model: set OLLAMA_URL (e.g. http://localhost:11434) to switch it on. Text never leaves the machine.
    ollama_url: str | None = field(default_factory=lambda: os.environ.get("OLLAMA_URL") or None)
    ollama_model: str = field(default_factory=lambda: os.environ.get("OLLAMA_MODEL", "qwen2.5:3b"))
    ollama_timeout: int = field(default_factory=lambda: _int("OLLAMA_TIMEOUT", 180))
    # Hosted free tiers: a key switches them on. Text is SENT to the provider.
    hosted_provider: str = field(default_factory=lambda: os.environ.get("HOSTED_PROVIDER", "auto"))  # gemini | groq | auto
    gemini_api_key: str | None = field(default_factory=lambda: os.environ.get("GEMINI_API_KEY") or None, repr=False)
    gemini_model: str = field(default_factory=lambda: os.environ.get("GEMINI_MODEL", "gemini-2.5-flash"))
    groq_api_key: str | None = field(default_factory=lambda: os.environ.get("GROQ_API_KEY") or None, repr=False)
    groq_model: str = field(default_factory=lambda: os.environ.get("GROQ_MODEL", "llama-3.3-70b-versatile"))
    hosted_timeout: int = field(default_factory=lambda: _int("HOSTED_TIMEOUT", 30))
    # hybrid (default): Rules first, the model only for what Rules could not read. llm: the model reads everything.
    ai_strategy: str = field(default_factory=lambda: os.environ.get("AI_STRATEGY", "hybrid"))
    breaker_failures: int = field(default_factory=lambda: _int("BREAKER_FAILURES", 3))
    breaker_cooldown: int = field(default_factory=lambda: _int("BREAKER_COOLDOWN_S", 60))
    llm_transport: Any = field(default=None, repr=False)  # test hook: an httpx transport

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024
