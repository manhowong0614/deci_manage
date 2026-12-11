"""Published textbook reference pronunciations, separate from quiz media and learner state."""

from functools import lru_cache
import json
from pathlib import Path
import re

from flask import current_app, send_from_directory

from . import deci

FORMAT = "deci-textbook-pronunciation-v1"
CLIP = re.compile(r"[a-f0-9]{24}\.mp3\Z")


def directory():
    configured = current_app.config.get("DECI_TEXTBOOK_PRONUNCIATION_DIR")
    return Path(configured) if configured else Path(current_app.instance_path) / "textbook-pronunciation"


@lru_cache(maxsize=4)
def read_index(path, signature):
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("format") != FORMAT or not isinstance(data.get("entries"), dict):
        raise ValueError("Invalid textbook pronunciation index")
    return data["entries"]


def index():
    path = directory() / "index.json"
    try:
        state = path.stat()
        return read_index(path, (state.st_mtime_ns, state.st_size))
    except (OSError, ValueError):
        return {}


def public_pronunciation(entry_id, headword, gloss_zh, published):
    record = published.get(entry_id)
    if not record or (record["headword"], record["gloss_zh"]) != (headword, gloss_zh):
        return {}
    result = dict(pronunciations=record["pronunciations"])
    clip = record.get("clip")
    if clip and CLIP.fullmatch(clip):
        result.update(
            phonetic=record["audio_ipa"],
            audio_url="/deci/textbook-audio/" + clip,
            audio_locale=record["audio_locale"],
            audio_source=record["audio_source"],
            spoken_text=record.get("spoken_text", headword),
        )
    return result


@deci.get("/textbook-audio/<name>")
def textbook_audio(name):
    if not CLIP.fullmatch(name):
        return "", 404
    return send_from_directory(directory() / "audio", name, mimetype="audio/mpeg",
                               conditional=True, max_age=31536000)
