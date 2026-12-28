import httpx
import pytest
from app.ai import provider
from app.ai.intent import Message
from app.core.config import Settings


def test_throttle_diagnostics(monkeypatch, caplog):
    settings = Settings(_env_file=None, llm_interval_seconds=0, gemini_api_key="dummy-key")
    remote = provider.provider_for(settings, "gemini")
    response = httpx.Response(429, request=httpx.Request("POST", "https://example.org"),
                              json={"error": {"status": "RESOURCE_EXHAUSTED", "message": "private note"}})
    monkeypatch.setattr(httpx, "post", lambda *args, **kwargs: response)
    with pytest.raises(RuntimeError):
        remote.predict(Message(text="private note"))
    assert remote.last["status"] == 429
    assert "RESOURCE_EXHAUSTED" in caplog.text
    assert "private note" not in caplog.text and "dummy-key" not in caplog.text


def test_spacing_across_clients(monkeypatch):
    monkeypatch.setattr(provider, "_next_request", {})
    monkeypatch.setattr(provider.time, "monotonic", lambda: 100)
    waits = []
    monkeypatch.setattr(provider.time, "sleep", waits.append)
    provider.pace("gemini", "model", 3.5)
    provider.pace("gemini", "model", 3.5)
    provider.pace("groq", "other", 3.5)
    assert waits == [3.5]
