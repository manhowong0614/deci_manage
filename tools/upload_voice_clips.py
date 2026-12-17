"""Stream SAPI source clips to private OSS. Only the input index lives on disk."""
from base64 import b64decode
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re
import sys
import wave

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from deci.audio_assets import SOURCE
from deci.course_oss import CourseOSS


def upload(store, folder, rows, count):
    index = folder / "oss-clips.json"
    entries = json.loads(index.read_bytes()) if index.exists() else {}
    seen = set()
    for row in rows:
        key, payload = row.strip().split(" ", 1)
        if not re.fullmatch("[a-f0-9]{24}", key) or key in seen:
            raise ValueError("Invalid or duplicate speech job")
        seen.add(key)
        pcm = b64decode(payload, validate=True)
        if len(pcm) % 2 or not 1024 < len(pcm) <= 22050 * 2 * 18 or not any(pcm):
            raise ValueError("Invalid SAPI audio")
        buf = BytesIO()
        with wave.open(buf, "wb") as wav:
            wav.setparams((1, 2, 22050, 0, "NONE", ""))
            wav.writeframes(pcm)
        data = buf.getvalue()
        name, digest = key + ".wav", sha256(data).hexdigest()
        if name in entries and entries[name] != [digest, len(data)]:
            raise ValueError("Voice changed. Select a new clip directory.")
        store.put_verified(SOURCE + digest + ".wav", data, "audio/wav")
        entries[name] = [digest, len(data)]
    if not seen or len(seen) != count:
        raise ValueError("Incomplete speech input")
    temp = index.with_suffix(".tmp")
    temp.write_text(json.dumps(entries, sort_keys=True, separators=(",", ":")), encoding="ascii")
    temp.replace(index)


if __name__ == "__main__":
    upload(CourseOSS(), Path(sys.argv[1]), sys.stdin, int(sys.argv[2]))
    print(f"Verified {sys.argv[2]} source clips in OSS")
