"""Runtime configuration. All settings come from environment variables; no secrets are hard-coded."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _env_float(name: str) -> float | None:
    raw = os.getenv(name, "").strip()
    return float(raw) if raw else None


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    # LLM provider: "mock" (deterministic, offline) or "openai_compatible" (any OpenAI-style /chat/completions endpoint)
    llm_provider: str = field(default_factory=lambda: os.getenv("LLM_PROVIDER", "mock"))
    llm_base_url: str = field(default_factory=lambda: os.getenv("LLM_BASE_URL", "https://api.openai.com/v1"))
    llm_api_key: str | None = field(default_factory=lambda: os.getenv("LLM_API_KEY") or None)
    llm_model: str = field(default_factory=lambda: os.getenv("LLM_MODEL", "gpt-4o-mini"))
    llm_timeout_s: float = field(default_factory=lambda: float(os.getenv("LLM_TIMEOUT_S", "30")))
    llm_rate_limit_retries: int = field(default_factory=lambda: int(os.getenv("LLM_RATE_LIMIT_RETRIES", "2")))
    prompt_version: str = field(default_factory=lambda: os.getenv("PROMPT_VERSION", "v2"))

    # Embeddings: "hashing" (deterministic, offline) or "sentence_transformers" (optional dependency)
    embedding_provider: str = field(default_factory=lambda: os.getenv("EMBEDDING_PROVIDER", "hashing"))
    embedding_model: str = field(default_factory=lambda: os.getenv("EMBEDDING_MODEL", "all-MiniLM-L6-v2"))

    # Chunking and retrieval
    chunk_target_chars: int = field(default_factory=lambda: int(os.getenv("CHUNK_TARGET_CHARS", "700")))
    chunk_overlap_chars: int = field(default_factory=lambda: int(os.getenv("CHUNK_OVERLAP_CHARS", "120")))
    top_k: int = field(default_factory=lambda: int(os.getenv("TOP_K", "4")))
    retrieval_threshold: float = field(default_factory=lambda: float(os.getenv("RETRIEVAL_THRESHOLD", "0.12")))
    ambiguity_margin: float = field(default_factory=lambda: float(os.getenv("AMBIGUITY_MARGIN", "0.03")))
    max_context_chars: int = field(default_factory=lambda: int(os.getenv("MAX_CONTEXT_CHARS", "6000")))

    # Guardrails and reliability
    claim_overlap_threshold: float = field(default_factory=lambda: float(os.getenv("CLAIM_OVERLAP_THRESHOLD", "0.5")))
    max_repair_attempts: int = field(default_factory=lambda: int(os.getenv("MAX_REPAIR_ATTEMPTS", "1")))
    max_tool_rounds: int = field(default_factory=lambda: int(os.getenv("MAX_TOOL_ROUNDS", "2")))
    tool_timeout_s: float = field(default_factory=lambda: float(os.getenv("TOOL_TIMEOUT_S", "2")))
    redact_logs: bool = field(default_factory=lambda: _env_bool("REDACT_LOGS", True))
    allow_fault_injection: bool = field(default_factory=lambda: _env_bool("ALLOW_FAULT_INJECTION", True))
    allow_llm_config_updates: bool = field(default_factory=lambda: _env_bool("ALLOW_LLM_CONFIG_UPDATES", True))
    # Rate limit per client IP for query and evaluation endpoints (0 disables). Per process, not distributed.
    rate_limit_per_minute: int = field(default_factory=lambda: int(os.getenv("RATE_LIMIT_PER_MINUTE", "60")))
    # Optional price table (USD per million tokens). Unset means cost is reported as unpriced, never guessed.
    price_input_per_mtok: float | None = field(default_factory=lambda: _env_float("LLM_PRICE_INPUT_PER_MTOK"))
    price_output_per_mtok: float | None = field(default_factory=lambda: _env_float("LLM_PRICE_OUTPUT_PER_MTOK"))

    # Storage
    data_dir: Path = field(default_factory=lambda: Path(os.getenv("DATA_DIR", str(ROOT / "data"))))
    corpus_dir: Path = field(default_factory=lambda: Path(os.getenv("CORPUS_DIR", str(ROOT / "corpus"))))
    max_upload_bytes: int = 10 * 1024 * 1024

    @property
    def db_path(self) -> Path:
        return self.data_dir / "raapid.db"

    @property
    def is_mock(self) -> bool:
        return self.llm_provider == "mock"


def get_settings() -> Settings:
    return Settings()
