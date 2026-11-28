from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.config import Settings  # noqa: E402
from app.service import RaapidService  # noqa: E402


def make_settings(tmp_path: Path, **overrides) -> Settings:
    base = dict(
        data_dir=tmp_path / "data",
        corpus_dir=ROOT / "corpus",
        llm_provider="mock",
        allow_fault_injection=True,
        redact_logs=True,
        tool_timeout_s=2.0,
    )
    base.update(overrides)
    return Settings(**base)


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return make_settings(tmp_path)


@pytest.fixture
def service(settings: Settings) -> RaapidService:
    svc = RaapidService(settings)
    svc.load_sample_corpus()
    return svc
