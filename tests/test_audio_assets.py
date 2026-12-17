from base64 import b64encode
from hashlib import sha256
from io import BytesIO
import json
import wave

import pytest

from app import create_app
from deci import audio_assets as audio
from tools.upload_voice_clips import upload


class MemoryOSS:
    def __init__(self):
        self.files = {}

    def put_verified(self, key, data, mime):
        assert mime == "audio/wav"
        assert self.files.setdefault(key, data) == data

    def read(self, key, size):
        return self.files[key]


@pytest.fixture
def app(tmp_path, monkeypatch):
    app = create_app(dict(TESTING=True, SECRET_KEY="testing-" * 5, SQLALCHEMY_DATABASE_URI="sqlite:///:memory:"))
    app.extensions["course_oss"] = MemoryOSS()
    index = tmp_path / "audio.tsv"
    index.touch()
    monkeypatch.setattr(audio, "INDEX", index)
    return app


def test_existing_url_supports_ranges_and_fails_closed(app, tmp_path):
    url = audio.PREFIX + "assets/voice/book.wav"
    pcm = b"\0\x01\0\xff" * 2000
    output = BytesIO()
    with wave.open(output, "wb") as wav:
        wav.setparams((1, 2, 16000, 0, "NONE", ""))
        wav.writeframes(pcm)
    data = output.getvalue()
    with app.app_context():
        assert audio.publish_audio(url, data) == audio.publish_audio(url, data) == url
        with pytest.raises(ValueError):
            audio.publish_audio(url, data[:-2] + b"xx")
    assert len(audio.INDEX.read_text().splitlines()) == 1
    assert not list(tmp_path.rglob("*.wav"))
    client = app.test_client()
    response = client.get(url, headers={"Range": "bytes=4-15"})
    assert response.status_code == 206 and response.data == data[4:16]
    assert response.headers["Content-Range"] == f"bytes 4-15/{len(data)}"
    assert "Set-Cookie" not in response.headers
    assert client.get(url, headers={"If-None-Match": response.headers["ETag"]}).status_code == 304
    assert client.get(url.replace("book", "other")).status_code == 404
    key = audio.STATIC + sha256(data).hexdigest() + ".wav"
    objects = app.extensions["course_oss"].files
    objects[key] = data[::-1]
    assert client.get(url).status_code == 503
    objects.clear()
    assert client.get(url).headers["Cache-Control"] == "no-store"


def test_private_source_is_never_a_game_asset(app, tmp_path):
    store = app.extensions["course_oss"]
    key = "a" * 24
    line = key + " " + b64encode(b"\0\x01\0\xff" * 2000).decode()
    with pytest.raises(ValueError):
        upload(store, tmp_path, [line], 2)
    assert not (tmp_path / "oss-clips.json").exists()
    assert audio.INDEX.read_bytes() == b""
    upload(store, tmp_path, [line], 1)
    path = tmp_path / (key + ".wav")
    assert not path.exists()
    digest, size = json.loads((tmp_path / "oss-clips.json").read_bytes())[path.name]
    with app.app_context():
        assert audio.read_clip(path) == store.read(audio.SOURCE + digest + ".wav", size)
    assert app.test_client().get(audio.PREFIX + "assets/h04/" + digest[:24] + ".wav").status_code == 404
