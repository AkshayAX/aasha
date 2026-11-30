"""Chat-model factory (LangChain) + a circuit breaker around the provider.

Any provider that supports native tool calling works: Gemini, OpenAI or any OpenAI-compatible API
(Groq, OpenRouter, Together, vLLM, Ollama), and Anthropic. With no key configured the agent runs on the
offline rule engine instead (the app must start with no secrets).
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field

from langchain_core.language_models import BaseChatModel

from ..settings import Settings

log = logging.getLogger(__name__)


@dataclass
class ChatModel:
    provider: str
    model: str
    llm: BaseChatModel


def build_chat_model(s: Settings) -> ChatModel | None:
    provider = s.llm_provider.lower()
    if provider == "auto":
        provider = ("gemini" if s.gemini_api_key else "openai" if s.openai_api_key
                    else "anthropic" if s.anthropic_api_key else "none")
    common = {"temperature": s.llm_temperature, "max_retries": s.llm_max_retries}

    if provider == "gemini" and s.gemini_api_key:
        from langchain_google_genai import ChatGoogleGenerativeAI

        model = s.llm_model or s.gemini_model
        extra = {"thinking_budget": s.llm_thinking_budget} if s.llm_thinking_budget is not None else {}
        llm = ChatGoogleGenerativeAI(model=model, google_api_key=s.gemini_api_key, timeout=s.llm_timeout_s,
                                     **common, **extra)
        return ChatModel("gemini", model, llm)
    if provider == "openai" and s.openai_api_key:
        from langchain_openai import ChatOpenAI

        model = s.llm_model or s.openai_model
        llm = ChatOpenAI(model=model, api_key=s.openai_api_key, base_url=s.openai_base_url, timeout=s.llm_timeout_s,
                         **common)
        return ChatModel("openai", model, llm)
    if provider == "anthropic" and s.anthropic_api_key:
        from langchain_anthropic import ChatAnthropic

        model = s.llm_model or s.anthropic_model
        llm = ChatAnthropic(model=model, api_key=s.anthropic_api_key, timeout=s.llm_timeout_s, **common)
        return ChatModel("anthropic", model, llm)
    if provider != "none":
        log.warning("LLM provider '%s' selected but its API key is not set; using the rule engine", provider)
    return None


@dataclass
class CircuitBreaker:
    """Stop calling a provider that is failing (bad key, no credit, outage) for a cool-down period, so
    every turn doesn't pay a failed round-trip before falling back to the rule engine."""

    threshold: int = 2          # consecutive failures before opening
    cooldown_s: float = 120.0   # how long to stay open
    # Auth / billing errors won't fix themselves in seconds: open immediately and for longer.
    hard_cooldown_s: float = 600.0
    _failures: int = 0
    _open_until: float = 0.0
    last_error: str | None = field(default=None)

    @property
    def is_open(self) -> bool:
        return time.monotonic() < self._open_until

    def success(self) -> None:
        self._failures, self._open_until, self.last_error = 0, 0.0, None

    def failure(self, exc: BaseException) -> None:
        self.last_error = f"{type(exc).__name__}: {str(exc)[:300]}"
        status = _status_of(exc)
        self._failures += 1
        if status in {401, 402, 403} or any(m in str(exc) for m in _HARD_MARKERS):
            self._open_until = time.monotonic() + self.hard_cooldown_s
        elif self._failures >= self.threshold or status == 429:
            self._open_until = time.monotonic() + self.cooldown_s
        log.warning("LLM failure %d (status=%s, breaker %s): %s", self._failures, status,
                    "open" if self.is_open else "closed", self.last_error)


# Provider errors that mean "fix the key / billing", whatever HTTP status the SDK reports.
_HARD_MARKERS = ("API_KEY_INVALID", "PERMISSION_DENIED", "invalid_api_key", "authentication_error",
                 "insufficient_quota", "credit", "billing")


def _status_of(exc: BaseException) -> int | None:
    """Best-effort HTTP status from the various SDK exception types."""
    for attr in ("status_code", "code", "status"):
        value = getattr(exc, attr, None)
        if isinstance(value, int):
            return value
    response = getattr(exc, "response", None)
    value = getattr(response, "status_code", None)
    if isinstance(value, int):
        return value
    text = str(exc)
    for code in (401, 402, 403, 429):
        if str(code) in text[:40]:
            return code
    return None
