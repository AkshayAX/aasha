"""Server-side speech providers. The browser providers (Web Speech API) need no server code,
so `browser` is always offered; server providers appear only when their key is configured.
"""
import base64
import io
import logging
import wave
from abc import ABC, abstractmethod

import httpx

from aasha_common.languages import BY_CODE

from ..settings import Settings

log = logging.getLogger(__name__)


def bcp47(lang: str) -> str:
    return BY_CODE[lang].bcp47 if lang in BY_CODE else "en-IN"


def lang_name(lang: str) -> str:
    return BY_CODE[lang].name if lang in BY_CODE else "an Indian language"


class ProviderError(RuntimeError):
    pass


# One pooled client for every speech vendor (connection reuse matters: each turn is a fresh request).
_client: httpx.AsyncClient | None = None


def _http() -> httpx.AsyncClient:
    global _client
    if _client is None:
        _client = httpx.AsyncClient(limits=httpx.Limits(max_connections=50, max_keepalive_connections=20))
    return _client


async def close_speech_client() -> None:
    global _client
    if _client is not None:
        await _client.aclose()
        _client = None


async def _post(url: str, *, timeout_s: float = 45, **kwargs) -> dict:
    try:
        r = await _http().post(url, timeout=timeout_s, **kwargs)
    except httpx.HTTPError as exc:
        raise ProviderError(f"{type(exc).__name__}: {exc}") from exc
    if r.status_code >= 400:
        raise ProviderError(f"{r.status_code}: {r.text[:200]}")
    return r.json()


# ------------------------------------------------------------------ STT
class STTProvider(ABC):
    name: str

    timeout_s: float = 20

    @abstractmethod
    async def transcribe(self, audio: bytes, mime: str, language: str) -> str: ...


class GeminiSTT(STTProvider):
    name = "gemini"

    def __init__(self, api_key: str, model: str) -> None:
        self.api_key, self.model = api_key, model

    async def transcribe(self, audio: bytes, mime: str, language: str) -> str:
        data = await _post(
            f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent",
            timeout_s=self.timeout_s,
            headers={"x-goog-api-key": self.api_key},
            json={"contents": [{"role": "user", "parts": [
                {"inline_data": {"mime_type": mime, "data": base64.b64encode(audio).decode()}},
                {"text": f"Transcribe this speech verbatim. The speaker most likely uses "
                         f"{lang_name(language)} (code-mixing with English is common). "
                         "Write the language in its native script. Output only the transcript."},
            ]}], "generationConfig": {"temperature": 0}},
        )
        try:
            return data["candidates"][0]["content"]["parts"][0]["text"].strip()
        except (KeyError, IndexError) as exc:
            raise ProviderError("empty transcription") from exc


class SarvamSTT(STTProvider):
    name = "sarvam"

    def __init__(self, api_key: str, base_url: str, model: str) -> None:
        self.api_key, self.base_url, self.model = api_key, base_url.rstrip("/"), model

    async def transcribe(self, audio: bytes, mime: str, language: str) -> str:
        data = await _post(
            f"{self.base_url}/speech-to-text",
            timeout_s=self.timeout_s,
            headers={"api-subscription-key": self.api_key},
            files={"file": ("speech.wav", audio, mime)},
            data={"model": self.model, "language_code": bcp47(language)},
        )
        return (data.get("transcript") or "").strip()


class OpenAISTT(STTProvider):
    name = "openai"

    def __init__(self, api_key: str, base_url: str, model: str) -> None:
        self.api_key, self.base_url, self.model = api_key, base_url.rstrip("/"), model

    async def transcribe(self, audio: bytes, mime: str, language: str) -> str:
        data = await _post(
            f"{self.base_url}/audio/transcriptions",
            timeout_s=self.timeout_s,
            headers={"Authorization": f"Bearer {self.api_key}"},
            files={"file": ("speech.wav", audio, mime)},
            data={"model": self.model, "language": language},
        )
        return (data.get("text") or "").strip()


# ------------------------------------------------------------------ TTS
class TTSProvider(ABC):
    name: str

    @abstractmethod
    async def synthesize(self, text: str, language: str) -> tuple[bytes, str]: ...


def pcm_to_wav(pcm: bytes, rate: int = 24000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)
    return buf.getvalue()


class GeminiTTS(TTSProvider):
    name = "gemini"

    def __init__(self, api_key: str, model: str, voice: str) -> None:
        self.api_key, self.model, self.voice = api_key, model, voice

    async def synthesize(self, text: str, language: str) -> tuple[bytes, str]:
        data = await _post(
            f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent",
            headers={"x-goog-api-key": self.api_key},
            json={"contents": [{"parts": [{"text": text}]}],
                  "generationConfig": {"responseModalities": ["AUDIO"], "speechConfig": {
                      "voiceConfig": {"prebuiltVoiceConfig": {"voiceName": self.voice}}}}},
        )
        try:
            b64 = data["candidates"][0]["content"]["parts"][0]["inlineData"]["data"]
        except (KeyError, IndexError) as exc:
            raise ProviderError("no audio returned") from exc
        return pcm_to_wav(base64.b64decode(b64)), "audio/wav"


class SarvamTTS(TTSProvider):
    name = "sarvam"

    def __init__(self, api_key: str, base_url: str, model: str, speaker: str) -> None:
        self.api_key, self.base_url, self.model, self.speaker = api_key, base_url.rstrip("/"), model, speaker

    async def synthesize(self, text: str, language: str) -> tuple[bytes, str]:
        data = await _post(
            f"{self.base_url}/text-to-speech",
            headers={"api-subscription-key": self.api_key},
            json={"inputs": [text[:1500]], "target_language_code": bcp47(language),
                  "model": self.model, "speaker": self.speaker},
        )
        audios = data.get("audios") or []
        if not audios:
            raise ProviderError("no audio returned")
        return base64.b64decode(audios[0]), "audio/wav"


# ------------------------------------------------------------------ registry
class SpeechRegistry:
    """Knows which providers are usable right now (keys present) and builds them on demand."""

    def __init__(self, s: Settings) -> None:
        self.s = s
        self.stt: dict[str, STTProvider] = {}
        self.tts: dict[str, TTSProvider] = {}
        if s.gemini_api_key:
            self.stt["gemini"] = GeminiSTT(s.gemini_api_key, s.gemini_model)
            self.tts["gemini"] = GeminiTTS(s.gemini_api_key, s.gemini_tts_model, s.gemini_tts_voice)
        if s.sarvam_api_key:
            self.stt["sarvam"] = SarvamSTT(s.sarvam_api_key, s.sarvam_base_url, s.sarvam_stt_model)
            self.tts["sarvam"] = SarvamTTS(s.sarvam_api_key, s.sarvam_base_url, s.sarvam_tts_model,
                                           s.sarvam_tts_speaker)
        if s.openai_api_key:
            self.stt["openai"] = OpenAISTT(s.openai_api_key, s.openai_base_url, s.openai_stt_model)

        for engine in self.stt.values():
            engine.timeout_s = s.stt_timeout_s

    def options(self, kind: str) -> list[str]:
        return ["browser", *(self.stt if kind == "stt" else self.tts).keys()]

    def default(self, kind: str) -> str:
        wanted = (self.s.stt_provider if kind == "stt" else self.s.tts_provider).lower()
        if kind == "stt" and wanted == "auto":
            return "auto"
        return wanted if wanted in self.options(kind) else "browser"

    def stt_chain(self, first: str | None = None) -> list[str]:
        """Server STT engines to try in order: the requested one, then the rest of the configured order."""
        order = [n.strip() for n in self.s.stt_server_order.split(",") if n.strip() in self.stt]
        order += [n for n in self.stt if n not in order]
        return [first, *[n for n in order if n != first]] if first in self.stt else order

    def stt_server(self) -> str | None:
        """The server engine "auto" uses when the browser engine isn't dependable."""
        wanted = self.s.stt_provider.lower()
        chain = self.stt_chain(wanted if wanted in self.stt else None)
        return chain[0] if chain else None
