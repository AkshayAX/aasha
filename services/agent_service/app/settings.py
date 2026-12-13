from functools import lru_cache

from pydantic import field_validator

from aasha_common.config import BaseServiceSettings


class Settings(BaseServiceSettings):
    service_name: str = "agent-service"

    # ---- LLM agent (tool calling). auto = first provider with a key, else the offline rule engine.
    llm_provider: str = "auto"  # auto | gemini | openai | anthropic | none
    llm_model: str = ""          # empty = provider default
    llm_timeout_s: float = 30.0
    llm_temperature: float = 0.3
    llm_max_retries: int = 1
    llm_thinking_budget: int | None = 0  # Gemini thinking tokens: 0 = off (fastest), empty = model default
    gemini_key: str | None = None        # GEMINI_KEY
    google_api_key: str | None = None    # GOOGLE_API_KEY (alias)
    gemini_model: str = "gemini-2.5-flash"  # fast tool calling with thinking off; any Gemini model works
    openai_api_key: str | None = None
    openai_base_url: str = "https://api.openai.com/v1"  # any OpenAI-compatible API (Groq, OpenRouter, Ollama...)
    openai_model: str = "gpt-4o-mini"
    anthropic_api_key: str | None = None
    anthropic_model: str = "claude-haiku-5-5"

    # ---- Speech to text. browser = Web Speech API in the user's browser (no key needed).
    # auto = the app picks per device: the browser engine where it is dependable (Chromium), else the
    # first configured server engine in stt_server_order (Safari, iPhone/iPad, Firefox).
    stt_provider: str = "auto"  # auto | browser | gemini | sarvam | openai
    stt_server_order: str = "gemini,sarvam,openai"  # server engines to try, in order, when one fails
    stt_timeout_s: float = 20  # per provider attempt
    stt_max_seconds: float = 60  # longest accepted recording (the app stops at 60 s too)
    openai_stt_model: str = "whisper-1"
    sarvam_api_key: str | None = None
    sarvam_base_url: str = "https://api.sarvam.ai"
    sarvam_stt_model: str = "saarika:v2.5"

    # ---- Text to speech. browser = speechSynthesis in the user's browser.
    tts_provider: str = "browser"  # browser | gemini | sarvam
    gemini_tts_model: str = "gemini-2.5-flash-preview-tts"
    gemini_tts_voice: str = "Kore"
    sarvam_tts_model: str = "bulbul:v2"
    sarvam_tts_speaker: str = "anushka"

    @field_validator("llm_thinking_budget", mode="before")
    @classmethod
    def _blank_is_default(cls, v: object) -> object:
        return None if v == "" else v

    @property
    def gemini_api_key(self) -> str | None:
        return self.gemini_key or self.google_api_key


@lru_cache
def get_settings() -> Settings:
    return Settings()
