"""HTTP clients for the LLM backends. They only send text and return text; parsing and checking live elsewhere.

All failures surface as ExtractionError with a short `kind`, so the router can fall back without ever showing
a raw exception, URL or key to the user.
"""
from __future__ import annotations

from typing import Any, Protocol

import httpx

from ..config import Settings


class ExtractionError(Exception):
    """kind: timeout | unreachable | rate_limited | auth | server_error | bad_request | model_missing | bad_output | empty | too_long"""

    def __init__(self, kind: str, message: str = ""):
        super().__init__(message or kind)
        self.kind = kind


def redact(text: str, secrets: list[str | None]) -> str:
    for s in secrets:
        if s:
            text = text.replace(s, "***")
    return text


class LlmClient(Protocol):
    name: str
    label: str
    external: bool  # True: the document text is sent to a third party

    def complete(self, system: str, user: str, *, schema: dict | None = None, json_mode: bool = True, max_tokens: int = 4096) -> str: ...


def _post(url: str, payload: dict, headers: dict | None, timeout: float, transport: Any) -> dict:
    try:
        with httpx.Client(timeout=timeout, transport=transport) as c:
            r = c.post(url, json=payload, headers=headers)
    except httpx.TimeoutException as exc:
        raise ExtractionError("timeout") from exc
    except httpx.HTTPError as exc:  # connection refused, DNS, TLS ...
        raise ExtractionError("unreachable", type(exc).__name__) from exc
    if r.status_code == 429:
        raise ExtractionError("rate_limited")
    if r.status_code in (401, 403):
        raise ExtractionError("auth")
    if r.status_code == 404:
        raise ExtractionError("model_missing", r.text[:200])
    if r.status_code == 400:
        raise ExtractionError("bad_request", r.text[:200])
    if r.status_code >= 500:
        raise ExtractionError("server_error")
    try:
        return r.json()
    except ValueError as exc:
        raise ExtractionError("bad_output", "response was not JSON") from exc


class OllamaClient:
    name, external = "ollama", False

    def __init__(self, url: str, model: str, timeout: float, transport: Any = None):
        self.url, self.model, self.timeout, self.transport = url.rstrip("/"), model, timeout, transport
        self.label = f"Ollama {model}"

    def complete(self, system: str, user: str, *, schema: dict | None = None, json_mode: bool = True, max_tokens: int = 4096) -> str:
        def call(fmt):
            payload: dict[str, Any] = {
                "model": self.model, "stream": False,
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
                "options": {"temperature": 0, "num_ctx": 8192, "num_predict": max_tokens},
            }
            if fmt is not None:
                payload["format"] = fmt
            return _post(f"{self.url}/api/chat", payload, None, self.timeout, self.transport)

        fmt = (schema or "json") if json_mode else None
        try:
            j = call(fmt)
        except ExtractionError as exc:
            if exc.kind == "model_missing":
                raise ExtractionError("model_missing", f"model '{self.model}' is not installed (ollama pull {self.model})") from exc
            if exc.kind == "bad_request" and isinstance(fmt, dict):  # older Ollama: no schema support
                j = call("json")
            else:
                raise
        try:
            return j["message"]["content"]
        except (KeyError, TypeError) as exc:
            raise ExtractionError("bad_output", "unexpected Ollama response") from exc


class GeminiClient:
    name, external = "gemini", True

    def __init__(self, key: str, model: str, timeout: float, transport: Any = None):
        self.key, self.model, self.timeout, self.transport = key, model, timeout, transport
        self.label = f"Gemini {model}"

    def complete(self, system: str, user: str, *, schema: dict | None = None, json_mode: bool = True, max_tokens: int = 4096) -> str:
        cfg: dict[str, Any] = {"temperature": 0, "maxOutputTokens": max_tokens}
        if json_mode:
            cfg["responseMimeType"] = "application/json"
        payload = {"systemInstruction": {"parts": [{"text": system}]},
                   "contents": [{"role": "user", "parts": [{"text": user}]}], "generationConfig": cfg}
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent"
        j = _post(url, payload, {"x-goog-api-key": self.key}, self.timeout, self.transport)  # key in a header, never in the URL
        try:
            return "".join(p.get("text", "") for p in j["candidates"][0]["content"]["parts"])
        except (KeyError, IndexError, TypeError) as exc:
            reason = (j.get("promptFeedback") or {}).get("blockReason") or ((j.get("candidates") or [{}])[0].get("finishReason"))
            raise ExtractionError("bad_output", f"no text returned ({reason})") from exc


class GroqClient:
    name, external = "groq", True

    def __init__(self, key: str, model: str, timeout: float, transport: Any = None):
        self.key, self.model, self.timeout, self.transport = key, model, timeout, transport
        self.label = f"Groq {model}"

    def complete(self, system: str, user: str, *, schema: dict | None = None, json_mode: bool = True, max_tokens: int = 4096) -> str:
        payload: dict[str, Any] = {"model": self.model, "temperature": 0, "max_tokens": max_tokens,
                                   "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        j = _post("https://api.groq.com/openai/v1/chat/completions", payload, {"Authorization": f"Bearer {self.key}"},
                  self.timeout, self.transport)
        try:
            return j["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise ExtractionError("bad_output", "unexpected Groq response") from exc


def make_ollama(s: Settings) -> OllamaClient | None:
    return OllamaClient(s.ollama_url, s.ollama_model, s.ollama_timeout, s.llm_transport) if s.ollama_url else None


def make_hosted(s: Settings) -> GeminiClient | GroqClient | None:
    want = s.hosted_provider.lower()
    if want in ("gemini", "auto") and s.gemini_api_key:
        return GeminiClient(s.gemini_api_key, s.gemini_model, s.hosted_timeout, s.llm_transport)
    if want in ("groq", "auto") and s.groq_api_key:
        return GroqClient(s.groq_api_key, s.groq_model, s.hosted_timeout, s.llm_transport)
    return None


def secrets_of(s: Settings) -> list[str | None]:
    return [s.gemini_api_key, s.groq_api_key]
