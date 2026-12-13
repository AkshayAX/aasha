"""Checks on uploaded speech before it is sent to a paid speech-to-text vendor."""
import io
import wave


class AudioError(ValueError):
    pass


def wav_seconds(data: bytes) -> float:
    """Duration of a PCM WAV recording; raises AudioError if it isn't one we accept."""
    try:
        with wave.open(io.BytesIO(data), "rb") as w:
            channels, width, rate, frames = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()
    except (wave.Error, EOFError) as exc:
        raise AudioError("expected a PCM WAV recording") from exc
    if channels not in (1, 2) or width != 2 or not 8000 <= rate <= 48000:
        raise AudioError("expected 16-bit PCM WAV, 8-48 kHz, mono or stereo")
    return frames / rate
