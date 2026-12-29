"""The only file that talks to the LLM.

It uses the OpenAI-style `/chat/completions` request, which Ollama and most hosted providers accept.
Which one is used comes down to three settings: LLM_BASE_URL, LLM_API_KEY and LLM_MODEL.
"""

import logging

import httpx

from app import config as C

log = logging.getLogger(__name__)
_transport: httpx.AsyncBaseTransport | None = None  # the tests put a fake here

_HINTS = {
    401: "check LLM_API_KEY",
    403: "check LLM_API_KEY",
    404: "check LLM_BASE_URL and LLM_MODEL (with Ollama: `ollama pull` the model first)",
    429: "the provider's rate limit was hit, try again shortly",
}


class LLMError(Exception):
    """The LLM could not be reached or sent something unusable. The message says what to check."""


async def chat(system: str, user: str) -> str:
    """Send one system message and one user message, and return the model's reply."""
    if C.FAKE_MODELS:
        return "This is a stand-in reply that cites the first excerpt [1]."
    body = {
        "model": C.LLM_MODEL,
        "temperature": 0,  # the same question should get the same answer
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
    }
    headers = {"Authorization": f"Bearer {C.LLM_API_KEY}"} if C.LLM_API_KEY else {}
    url = C.LLM_BASE_URL.rstrip("/") + "/chat/completions"
    try:
        async with httpx.AsyncClient(transport=_transport, timeout=C.LLM_TIMEOUT_SECONDS) as http:
            r = await http.post(url, json=body, headers=headers)
    except httpx.TimeoutException as e:
        raise LLMError(f"The LLM did not answer within {C.LLM_TIMEOUT_SECONDS:g} seconds") from e
    except httpx.HTTPError as e:
        raise LLMError(
            f"Could not reach the LLM ({type(e).__name__}). Check LLM_BASE_URL and that it is running."
        ) from e
    if r.status_code != 200:
        # the provider's own words go to the log only, in case they repeat part of the request
        log.warning("LLM answered %s: %s", r.status_code, r.text[:500])
        hint = _HINTS.get(r.status_code)
        raise LLMError(f"The LLM answered {r.status_code}" + (f": {hint}" if hint else ""))
    try:
        return r.json()["choices"][0]["message"]["content"].strip()
    except (ValueError, LookupError, TypeError, AttributeError) as e:
        raise LLMError("The LLM sent a reply in a format this service does not understand") from e
