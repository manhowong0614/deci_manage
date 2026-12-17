"""Serve the original game URLs from verified, private OSS objects."""

from functools import lru_cache
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import json
import re
import wave

from flask import abort, current_app, send_file

from . import deci
from .course_oss import oss_transport
from .read_cache import verified_media

INDEX = Path(__file__).parent / "data/oss-audio.tsv"
PREFIX = "/deci/static/"
STATIC = "deci/audio/static/v1/"
SOURCE = "deci/audio/source/v1/"
PATH = re.compile(r"assets/(?:match|retry|voice/[a-z]+|(?:h01|h04|h05|seven|depth-audio)/([0-9a-f]{24}))\.wav")


def checked_entry(name, digest, size):
    match = PATH.fullmatch(name)
    if (not match or not re.fullmatch("[0-9a-f]{64}", digest) or not 44 < size <= 8_000_000
            or (match[1] and not digest.startswith(match[1]))):
        raise ValueError("Invalid WAV index entry")
    return digest, size


@lru_cache(maxsize=2)
def _index(path, version):
    entries = {}
    for line in path.read_text(encoding="ascii").splitlines():
        name, digest, size = line.split("\t")
        if name in entries:
            raise ValueError("Duplicate WAV index entry")
        entries[name] = checked_entry(name, digest, int(size))
    return entries


def lookup(url):
    if not isinstance(url, str) or not url.startswith(PREFIX):
        return None
    stat = INDEX.stat()
    return _index(INDEX, (stat.st_mtime_ns, stat.st_size)).get(url[len(PREFIX):])


def _read(prefix, digest, size):
    if not re.fullmatch("[0-9a-f]{64}", digest) or not 44 < size <= 8_000_000:
        raise ValueError("Invalid recording reference")
    try:
        data = oss_transport().read(prefix + digest + ".wav", size)
    except Exception:
        raise ValueError("OSS recording unavailable") from None
    if len(data) != size or sha256(data).hexdigest() != digest:
        raise ValueError("OSS recording changed")
    return data


def read_audio(url):
    entry = lookup(url)
    if not entry:
        raise ValueError("Unregistered game recording")
    return _read(STATIC, *entry)


def read_clip(path):
    """External input directories may still contain original recordings."""
    manifest = path.parent / "oss-clips.json"
    if not manifest.exists():
        return path.read_bytes()
    entries = json.loads(manifest.read_text(encoding="ascii"))
    return _read(SOURCE, *entries[path.name])


def publish_audio(url, data):
    """Called by the authoring CLI. Register only after OSS readback."""
    name = url.removeprefix(PREFIX)
    digest, size = checked_entry(name, sha256(data).hexdigest(), len(data))
    if not url.startswith(PREFIX):
        raise ValueError("Invalid game audio URL")
    prior = lookup(url)
    if prior and prior != (digest, size):
        raise ValueError("Cannot replace an existing game recording")
    with wave.open(BytesIO(data), "rb") as src:
        frames = src.getnframes()
        pcm = src.readframes(frames)
        if not frames or len(pcm) != frames * src.getnchannels() * src.getsampwidth() or min(pcm) == max(pcm):
            raise ValueError("Invalid or silent game recording")
    oss_transport().put_verified(STATIC + digest + ".wav", data, "audio/wav")
    if not prior:
        with INDEX.open("a", encoding="ascii", newline="") as output:
            output.write(f"{name}\t{digest}\t{size}\n")
    return url


def audio_response(url, *, public=False):
    entry = lookup(url)
    if not entry:
        abort(404)
    try:
        data = verified_media(*entry, lambda: _read(STATIC, *entry))
    except ValueError:
        current_app.logger.warning("OSS WAV unavailable for %s", entry[0])
        abort(503)
    return send_file(BytesIO(data), mimetype="audio/wav", download_name="question.wav",
                     conditional=True, etag=entry[0], max_age=3600 if public else None)


@deci.get("/static/assets/<path:filename>.wav")
def game_audio(filename):
    return audio_response(PREFIX + "assets/" + filename + ".wav", public=True)
