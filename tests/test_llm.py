"""FR-07: the LLM client, against a fake server at the HTTP level."""

import asyncio
import json

import httpx
import pytest

from app import config as C
from app.rag import llm
from app.rag.llm import LLMError


def ask(monkeypatch, handler) -> str:
    monkeypatch.setattr(C, "FAKE_MODELS", False)
    monkeypatch.setattr(llm, "_transport", httpx.MockTransport(handler))
    return asyncio.run(llm.chat("You are helpful.", "What is the refund policy?"))


def reply(text):
    return httpx.Response(200, json={"choices": [{"message": {"role": "assistant", "content": text}}]})


def test_sends_an_openai_style_chat_request_and_returns_the_reply(monkeypatch):
    seen = {}

    def handler(request):
        seen["url"], seen["auth"] = str(request.url), request.headers.get("authorization")
        seen["body"] = json.loads(request.content)
        return reply("  Refunds take 14 days [1].\n")

    monkeypatch.setattr(C, "LLM_BASE_URL", "http://llm.test/v1/")
    monkeypatch.setattr(C, "LLM_MODEL", "tiny-model")
    monkeypatch.setattr(C, "LLM_API_KEY", "")

    assert ask(monkeypatch, handler) == "Refunds take 14 days [1]."
    assert seen["url"] == "http://llm.test/v1/chat/completions"
    assert seen["auth"] is None  # no key set, so no header (Ollama needs none)
    assert seen["body"] == {
        "model": "tiny-model",
        "temperature": 0,
        "messages": [
            {"role": "system", "content": "You are helpful."},
            {"role": "user", "content": "What is the refund policy?"},
        ],
    }


def test_sends_the_api_key_as_a_bearer_token_when_one_is_set(monkeypatch):
    seen = {}

    def handler(request):
        seen["auth"] = request.headers.get("authorization")
        return reply("ok")

    monkeypatch.setattr(C, "LLM_API_KEY", "test-key")
    ask(monkeypatch, handler)

    assert seen["auth"] == "Bearer test-key"


def test_an_error_status_says_what_to_check_and_keeps_the_providers_text_out(monkeypatch):
    def handler(request):
        return httpx.Response(401, json={"error": {"message": "Incorrect API key provided: sk-abc"}})

    with pytest.raises(LLMError) as error:
        ask(monkeypatch, handler)

    assert str(error.value) == "The LLM answered 401: check LLM_API_KEY"


def test_an_unreachable_llm_is_reported(monkeypatch):
    def handler(request):
        raise httpx.ConnectError("connection refused")

    with pytest.raises(LLMError, match="Could not reach the LLM"):
        ask(monkeypatch, handler)


def test_a_slow_llm_is_reported_as_a_timeout(monkeypatch):
    def handler(request):
        raise httpx.ReadTimeout("too slow")

    monkeypatch.setattr(C, "LLM_TIMEOUT_SECONDS", 120.0)
    with pytest.raises(LLMError, match="did not answer within 120 seconds"):
        ask(monkeypatch, handler)


@pytest.mark.parametrize("body", [b"not json", b'{"choices": []}', b'{"choices": [{"message": {}}]}'])
def test_an_unreadable_reply_is_reported(monkeypatch, body):
    with pytest.raises(LLMError, match="format"):
        ask(monkeypatch, lambda request: httpx.Response(200, content=body))
