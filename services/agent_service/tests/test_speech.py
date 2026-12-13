"""Server speech-to-text: upload checks, engine fallback and the "auto" engine choice."""
import io
import wave

import pytest
from fastapi.testclient import TestClient

from app import main
from app.providers.speech import ProviderError, STTProvider


def wav(seconds: float, rate: int = 16000, width: int = 2) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(width)
        w.setframerate(rate)
        w.writeframes(b"\x00" * width * int(seconds * rate))
    return buf.getvalue()


class FakeSTT(STTProvider):
    def __init__(self, name: str, text: str | None) -> None:
        self.name, self.text, self.calls = name, text, 0

    async def transcribe(self, audio: bytes, mime: str, language: str) -> str:
        self.calls += 1
        if self.text is None:
            raise ProviderError("503: overloaded")
        return self.text


@pytest.fixture
def engines(monkeypatch):
    def install(**named: str | None) -> dict[str, FakeSTT]:
        fakes = {n: FakeSTT(n, t) for n, t in named.items()}
        monkeypatch.setattr(main.speech, "stt", fakes)
        monkeypatch.setattr(main.settings, "stt_server_order", ",".join(named))
        monkeypatch.setattr(main.settings, "stt_provider", "auto")
        return fakes
    return install


client = TestClient(main.app)


def post(audio: bytes, provider: str | None = None, language: str = "hi"):
    data = {"language": language}
    if provider is not None:
        data["provider"] = provider
    return client.post("/api/agent/stt", files={"audio": ("speech.wav", audio, "audio/wav")}, data=data)


def test_transcribes_with_the_first_engine(engines):
    fakes = engines(gemini="सड़क पर गड्ढा है", sarvam="unused")
    r = post(wav(2))
    assert r.status_code == 200
    assert r.json() == {"text": "सड़क पर गड्ढा है", "provider": "gemini"}
    assert fakes["sarvam"].calls == 0


def test_falls_back_to_the_next_engine_when_one_fails(engines):
    fakes = engines(gemini=None, sarvam="kasa ide")
    r = post(wav(2))
    assert r.status_code == 200 and r.json()["provider"] == "sarvam"
    assert fakes["gemini"].calls == 1


def test_requested_engine_is_tried_first(engines):
    engines(gemini="from gemini", sarvam="from sarvam")
    assert post(wav(2), provider="sarvam").json()["provider"] == "sarvam"


def test_502_when_every_engine_fails(engines):
    engines(gemini=None, sarvam=None)
    assert post(wav(2)).status_code == 502


def test_rejects_unconfigured_or_browser_engine(engines):
    engines(gemini="x")
    assert post(wav(2), provider="openai").status_code == 400
    assert post(wav(2), provider="browser").status_code == 400


def test_400_when_no_server_engine_is_configured(engines):
    engines()
    assert post(wav(2)).status_code == 400


def test_rejects_audio_that_is_not_pcm_wav(engines):
    engines(gemini="x")
    assert post(b"\x1aE\xdf\xa3 webm bytes").status_code == 415
    assert post(wav(2, width=1)).status_code == 415


def test_rejects_too_short_and_too_long_recordings(engines):
    fakes = engines(gemini="x")
    assert post(wav(0.1)).status_code == 422
    assert post(wav(62)).status_code == 413
    assert fakes["gemini"].calls == 0  # nothing is sent to a paid vendor


def test_rejects_oversized_uploads(engines, monkeypatch):
    engines(gemini="x")
    monkeypatch.setattr(main, "STT_MAX_BYTES", 1024)
    assert post(wav(2)).status_code == 413


def test_auto_server_engine_follows_the_configured_order(engines, monkeypatch):
    engines(sarvam="x", gemini="y")
    assert main.speech.default("stt") == "auto"
    assert main.speech.stt_server() == "sarvam"
    monkeypatch.setattr(main.settings, "stt_provider", "gemini")
    assert main.speech.default("stt") == "gemini" and main.speech.stt_server() == "gemini"
