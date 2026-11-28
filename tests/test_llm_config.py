from __future__ import annotations

import httpx
import pytest
from fastapi.testclient import TestClient

import app.pipeline as pipeline_module
import app.service as service_module
from app.api import create_app
from app.llm import LLMResponse
from app.llm.openai_compat import OpenAICompatibleClient
from tests.conftest import make_settings

SECRET = "sk-test-SECRET-9f3a"


def test_key_is_never_returned_only_hint(service):
    service.set_llm_config("openai_compatible", base_url="https://llm.example.test/v1", model="m", api_key=SECRET)
    public = service.public_llm_config()
    assert public["api_key_set"] is True
    assert public["api_key_hint"] == "...9f3a"
    assert SECRET not in repr(public)
    assert public["source"] == "runtime"


def test_openai_provider_requires_base_url(service):
    with pytest.raises(ValueError, match="base_url"):
        service.set_llm_config("openai_compatible")
    with pytest.raises(ValueError, match="provider"):
        service.set_llm_config("unknown")


def test_blank_key_clears_and_omitted_key_is_kept(service):
    service.set_llm_config("openai_compatible", base_url="http://localhost:11434/v1", api_key=SECRET)
    service.set_llm_config("openai_compatible", base_url="http://localhost:11434/v1")  # key omitted: kept
    assert service.public_llm_config()["api_key_set"] is True
    service.set_llm_config("openai_compatible", base_url="http://localhost:11434/v1", api_key="")  # cleared
    assert service.public_llm_config()["api_key_set"] is False


def test_override_reaches_pipeline_and_clear_restores_environment(service, monkeypatch):
    seen = {}

    class Stub:
        name = "stub"
        model = "stub"

        def chat(self, messages, tools=None, json_mode=False):
            return LLMResponse(content='{"status":"insufficient_evidence","claims":[],"missing_information":["x"]}')

    def fake_build(settings, faults=None):
        seen["provider"] = settings.llm_provider
        seen["base_url"] = settings.llm_base_url
        seen["key"] = settings.llm_api_key
        return Stub()

    monkeypatch.setattr(pipeline_module, "build_llm", fake_build)
    service.set_llm_config("openai_compatible", base_url="https://llm.example.test/v1", model="m", api_key=SECRET)
    service.query("What metformin dose was continued at the diabetes follow-up?")
    assert seen == {"provider": "openai_compatible", "base_url": "https://llm.example.test/v1", "key": SECRET}

    service.clear_llm_config()
    assert service.public_llm_config()["source"] == "environment"
    assert service.public_llm_config()["is_mock"] is True


def test_connection_test_success_and_failure_without_leaking_key(service, monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == f"Bearer {SECRET}"
        return httpx.Response(200, json={"model": "m", "choices": [{"message": {"content": "OK"}}]})

    def build(settings, faults=None):
        return OpenAICompatibleClient(settings.llm_base_url, settings.llm_api_key, settings.llm_model,
                                      backoff_s=0.0, transport=httpx.MockTransport(handler))

    monkeypatch.setattr(service_module, "build_llm", build)
    service.set_llm_config("openai_compatible", base_url="https://llm.example.test/v1", model="m", api_key=SECRET)
    result = service.test_llm_connection()
    assert result["ok"] is True and SECRET not in repr(result)

    monkeypatch.setattr(service_module, "build_llm", lambda s, f=None: OpenAICompatibleClient(
        s.llm_base_url, s.llm_api_key, s.llm_model, rate_limit_retries=0, backoff_s=0.0,
        transport=httpx.MockTransport(lambda r: httpx.Response(401))))
    failed = service.test_llm_connection()
    assert failed["ok"] is False and failed["error_code"] == "llm_error"
    assert SECRET not in repr(failed)


def test_api_config_round_trip_and_disable_switch(tmp_path):
    client = TestClient(create_app(make_settings(tmp_path)))
    assert client.get("/llm/config").json()["is_mock"] is True
    put = client.put("/llm/config", json={"provider": "openai_compatible", "base_url": "http://localhost:11434/v1",
                                          "model": "llama", "api_key": SECRET})
    assert put.status_code == 200 and SECRET not in put.text
    assert client.put("/llm/config", json={"provider": "openai_compatible", "base_url": "not-a-url"}).status_code == 422
    assert client.delete("/llm/config").status_code == 200

    locked = TestClient(create_app(make_settings(tmp_path / "locked", allow_llm_config_updates=False)))
    assert locked.put("/llm/config", json={"provider": "mock"}).status_code == 403
    assert locked.delete("/llm/config").status_code == 403
    assert locked.get("/llm/config").status_code == 200
