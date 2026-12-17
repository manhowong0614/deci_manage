from io import BytesIO
import wave

import pytest


@pytest.fixture
def game_audio(monkeypatch):
    """Offline playback for game scenarios. OSS integrity is tested separately."""
    from deci import audio_assets

    out = BytesIO()
    with wave.open(out, "wb") as audio:
        audio.setparams((1, 2, 16000, 0, "NONE", ""))
        audio.writeframes(bytes([0, 16, 0, 240]) * 2000)
    monkeypatch.setattr(audio_assets, "_read", lambda prefix, digest, size: out.getvalue())
