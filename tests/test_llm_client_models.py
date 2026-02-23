from __future__ import annotations

import src.doubaoplus.llm_client as llm_mod
from src.doubaoplus.llm_client import LLMRequestConfig, OpenAICompatibleClient


class _FakeResponse:
    def __init__(self, status_code: int, payload: dict | None = None, text: str = "") -> None:
        self.status_code = status_code
        self._payload = payload or {}
        self.text = text

    def json(self) -> dict:
        return self._payload

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise llm_mod.requests.HTTPError(f"HTTP {self.status_code}")


def _make_client(base_url: str = "https://example.com/v1") -> OpenAICompatibleClient:
    cfg = LLMRequestConfig(
        base_url=base_url,
        api_key="test-key",
        model="test-model",
        system_prompt="custom prompt",
        timeout_seconds=10,
    )
    return OpenAICompatibleClient(cfg)


def test_list_models_success(monkeypatch) -> None:
    def fake_get(url, headers, timeout):
        assert url == "https://example.com/v1/models"
        assert headers["Authorization"] == "Bearer test-key"
        return _FakeResponse(
            200,
            payload={"data": [{"id": "model-a"}, {"id": "model-b"}, {"id": "model-a"}]},
        )

    monkeypatch.setattr(llm_mod.requests, "get", fake_get)
    client = _make_client()
    ok, payload = client.list_models()

    assert ok is True
    assert payload == ["model-a", "model-b"]


def test_list_models_http_error(monkeypatch) -> None:
    def fake_get(url, headers, timeout):
        return _FakeResponse(401, text="unauthorized")

    monkeypatch.setattr(llm_mod.requests, "get", fake_get)
    client = _make_client()
    ok, payload = client.list_models()

    assert ok is False
    assert "HTTP 401" in str(payload)


def test_optimize_uses_configured_system_prompt(monkeypatch) -> None:
    captured_payload: dict = {}

    def fake_post(url, headers, json, timeout):
        captured_payload.update(json)
        return _FakeResponse(200, payload={"choices": [{"message": {"content": "ok"}}]})

    monkeypatch.setattr(llm_mod.requests, "post", fake_post)
    client = _make_client()
    result = client.optimize_text("hello")

    assert result == "ok"
    assert captured_payload["messages"][0]["content"] == "custom prompt"


def test_debug_send_once_success(monkeypatch) -> None:
    def fake_post(url, headers, json, timeout):
        return _FakeResponse(200, payload={"choices": [{"message": {"content": "debug-ok"}}]})

    monkeypatch.setattr(llm_mod.requests, "post", fake_post)
    client = _make_client()
    result = client.debug_send_once("hello debug")

    assert result.ok is True
    assert result.response_text == "debug-ok"
    assert "example.com" in result.request_url
    assert result.request_model == "test-model"
    assert result.error_message is None


def test_debug_send_once_http_error(monkeypatch) -> None:
    def fake_post(url, headers, json, timeout):
        return _FakeResponse(403, text="forbidden")

    monkeypatch.setattr(llm_mod.requests, "post", fake_post)
    client = _make_client()
    result = client.debug_send_once("hello debug")

    assert result.ok is False
    assert result.http_status == 403
    assert "HTTP 403" in (result.error_message or "")


def test_debug_send_once_supports_output_text(monkeypatch) -> None:
    def fake_post(url, headers, json, timeout):
        return _FakeResponse(200, payload={"output_text": "response-format-text"})

    monkeypatch.setattr(llm_mod.requests, "post", fake_post)
    client = _make_client()
    result = client.debug_send_once("hello debug")

    assert result.ok is True
    assert result.response_text == "response-format-text"
