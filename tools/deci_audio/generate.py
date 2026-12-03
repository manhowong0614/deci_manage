"""Generate Daniel audio for the Deci source dictionary on macOS, verify OSS, then commit references.

Run with oss2, PyMySQL and lameenc installed (see requirements.txt). Uses the project's MySQL config and
the OSS section in that config. Re-running resumes records from the same voice profile.
"""

import argparse
import array
import configparser
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import dataclass, field
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import threading
import time
import unicodedata

import lameenc
import oss2
import pymysql
from pymysql.cursors import SSCursor

ROOT = Path(__file__).resolve().parents[2]
JOB = ROOT / "instance/deci-audio-job"
VOICE_PROFILE = "en-GB/daniel-150-v1"
LOCAL = threading.local()
PROCS = []
LABEL = re.compile(r"^(?:英文|英语|中文)(?:文例句|例句|释义|编辑)\d*\s*[:：]?\s*")
CJK = re.compile(r"[\u3400-\u9fff]")
# Homographs with distinct readings. For these entries preserve the supplied UK pronunciation.
HOMOGRAPHS = set(
    """abstract accent address advocate affect alternate appropriate associate attribute
august axes bass bow buffet close combine compact compound compress concert conduct conflict
console consort construct contest contract contrast converse convert convict coordinate
decrease defect delegate deliberate desert detail digest discount discontent discourse
dispute does dove duplicate elaborate entrance envelope escort estimate excuse exploit export extract
frequent graduate house impact implant import incense incline increase indent insert insult interchange
interest intimate invalid invite lead learned live lives minute moderate mouse number object
obscure offset perfect permit pervert polish present produce progress project prospect protest
read rebel recall record recount recreate recruit redirect refuse reject relay release remake research
reserve resign resume retail retard rewrite row separate sewer slough sow subject subordinate suspect
survey syndicate tear transfer transform transport transplant transplant transpose update upgrade upset use
used wind winds wound close content entrance deliberate entrance appropriate elaborate articulate
incorporate intimate separate approximate associate diffuse abuse excuse refuse misuse mouth
alternate frequent graduate aged blessed crooked naked wicked learned beloved routed does""".split()
)


def word_ipa(word, phonetic):
    if word.lower() not in HOMOGRAPHS or not phonetic:
        return ""
    # Dictionary entries may list several POS/readings; use the first specified UK reading.
    value = re.split("[;；,，/]", phonetic.strip().strip("/[]"))[0]
    value = re.sub(r"^\s*\(for [^)]*\)\s*", "", value).strip()
    value = value.replace("'", "ˈ").replace("’", "ˈ").replace(":", "ː").replace("g", "ɡ")
    if not re.fullmatch(r"[a-zɑ-ʯˈˌː.ðθæŋœ]+", value):
        return ""
    return value


def spoken_text(kind, value, gloss):
    spoken = unicodedata.normalize("NFC", value or "").strip()
    if kind == "sentence":
        spoken = LABEL.sub("", spoken)
        if not re.search("[a-zA-Z]", spoken) and gloss:
            spoken = LABEL.sub("", gloss.strip())
        if CJK.search(spoken):
            spoken = re.sub(r"\s*非正式用语\s*", " ", spoken)
            spoken = re.split(r"(?<=[.!?])\s*(?=[\u3400-\u9fff])", spoken)[0]
    return " ".join(spoken.split())


def connect(cfg):
    m = cfg["MYSQL"]
    return pymysql.connect(
        host=m["host"],
        port=m.getint("port", 3306),
        user=m["user"],
        password=m["password"],
        database=m.get("database", "deci"),
        charset="utf8mb4",
        connect_timeout=15,
        read_timeout=120,
        write_timeout=120,
    )


@dataclass
class Clip:
    key: str
    text: str
    ipa: str
    refs: list = field(default_factory=list)


def inventory(db, prefix):
    clips = {}
    targets = 0
    unresolved = []
    for kind, field_name, extra in [("word", "headword", "phonetic_uk"), ("sentence", "sentence_en", "gloss_zh")]:
        with db.cursor(SSCursor) as cursor:
            cursor.execute(
                f"SELECT {kind}_id,{field_name},{extra},audio_oss_key,audio_locale,audio_format "
                f"FROM deci_vocab_{kind} ORDER BY {kind}_id"
            )
            for idx, original, secondary, old_key, locale, fmt in cursor:
                utterance = spoken_text(kind, original, secondary)
                if not re.search("[a-zA-Z]", utterance) or CJK.search(utterance):
                    unresolved.append((kind, idx))
                    continue
                ipa = word_ipa(utterance, secondary) if kind == "word" else ""
                identity = json.dumps([utterance, ipa], ensure_ascii=False, separators=(",", ":")).encode()
                digest = hashlib.sha256(identity).hexdigest()
                key = f"{prefix}/{digest[:2]}/{digest}.mp3"
                targets += 1
                if (old_key, locale, fmt) == (key, "en-GB", "mp3"):
                    continue
                clip = clips.get(digest)
                if not clip:
                    clip = clips[digest] = Clip(key, utterance, ipa)
                # Verify source text again in the UPDATE transaction.
                clip.refs.append((kind, idx, original, secondary))
    db.commit()
    if unresolved:
        print(f"Unresolved source rows: {unresolved}", flush=True)
    return list(clips.values()), targets, unresolved


def render(clip):
    cached = JOB / "spool" / (clip.key.rsplit("/", 1)[1])
    if cached.exists():
        return cached
    for attempt in range(3):
        proc = getattr(LOCAL, "synth", None)
        if proc is None or proc.poll() is not None:
            proc = subprocess.Popen([str(JOB / "daniel")], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
            LOCAL.synth = proc
            PROCS.append(proc)
        try:
            proc.stdin.write(json.dumps([clip.text, clip.ipa]).encode() + b"\n")
            proc.stdin.flush()
            size = struct.unpack(">I", proc.stdout.read(4))[0]
            pcm = proc.stdout.read(size)
            if len(pcm) != size or size < 2200 or size > 22050 * 2 * 150:
                raise ValueError("Invalid PCM length")
            samples = array.array("h", pcm)
            if max(samples) < 80 and min(samples) > -80:
                raise ValueError("Silent PCM")
            encoder = lameenc.Encoder()
            encoder.set_in_sample_rate(22050)
            encoder.set_channels(1)
            encoder.set_bit_rate(48)
            encoder.set_quality(3)
            audio = bytes(encoder.encode(pcm) + encoder.flush())
            tmp = cached.with_suffix(".part")
            tmp.write_bytes(audio)
            tmp.replace(cached)
            return cached
        except (ValueError, BrokenPipeError, struct.error):
            proc.kill()
            proc.wait()
            if attempt == 2:
                raise


def upload(cfg, clip, cached):
    if not hasattr(LOCAL, "bucket"):
        conf = cfg["OSS"]
        endpoint = "https://" + conf["endpoint"].split("://")[-1].strip("/")
        LOCAL.bucket = oss2.Bucket(
            oss2.Auth(conf["access_key_id"], conf["access_key_secret"]), endpoint, conf["bucket"], connect_timeout=15
        )
    bucket = LOCAL.bucket
    audio = cached.read_bytes()
    digest = hashlib.sha256(audio).hexdigest()
    for attempt in range(6):
        try:
            try:
                bucket.put_object(
                    clip.key,
                    audio,
                    headers={
                        "Content-Type": "audio/mpeg",
                        "x-oss-forbid-overwrite": "true",
                        "x-oss-meta-sha256": digest,
                    },
                )
            except oss2.exceptions.ServerError as e:
                if (e.status, e.code) != (409, "FileAlreadyExists"):
                    raise
            obj = bucket.get_object(clip.key)
            try:
                remote_hash = hashlib.sha256(obj.read()).hexdigest()
                # A successful GET must match the locally rendered MP3 byte for byte.
                if obj.status != 200 or remote_hash != digest:
                    raise ValueError("Remote audio differs from the rendered file")
            finally:
                obj.resp.response.close()
            return
        except oss2.exceptions.OssError:
            if attempt == 5:
                raise
            time.sleep(min(2**attempt, 15))


def commit(db, batch):
    try:
        with db.cursor() as cursor:
            for kind, field_name, extra in [
                ("word", "headword", "phonetic_uk"),
                ("sentence", "sentence_en", "gloss_zh"),
            ]:
                entries = [
                    dict(id=idx, src=original, extra=secondary, k=clip.key)
                    for clip in batch
                    for source, idx, original, secondary in clip.refs
                    if source == kind
                ]
                for i in range(0, len(entries), 512):
                    part = entries[i : i + 512]
                    sql = f"""
                      UPDATE JSON_TABLE(%s, '$[*]' COLUMNS (
                        id BIGINT PATH '$.id',src TEXT PATH '$.src',extra TEXT PATH '$.extra',
                        k VARCHAR(1024) PATH '$.k')) j
                      JOIN deci_vocab_{kind} t ON t.{kind}_id=j.id
                      SET t.audio_oss_key=j.k,t.audio_locale='en-GB',t.audio_format='mp3'
                      WHERE BINARY t.{field_name} <=> BINARY j.src AND BINARY t.{extra} <=> BINARY j.extra
                    """
                    cursor.execute(sql, (json.dumps(part, ensure_ascii=False),))
                    if cursor.rowcount != len(part):
                        raise RuntimeError(f"Source changed during {kind} write")
        db.commit()
    except Exception:
        db.rollback()
        raise
    for clip in batch:
        (JOB / "spool" / clip.key.rsplit("/", 1)[1]).unlink(missing_ok=True)


def run(cfg, synth_workers, net_workers):
    started = time.monotonic()
    prefix = "resource/" + cfg["OSS"]["root_dir"].strip("/") + "/deci/audio/" + VOICE_PROFILE
    with connect(cfg) as db:
        tasks, total, unresolved = inventory(db, prefix)
        pending_rows = sum(len(t.refs) for t in tasks)
        print(f"target_rows={total} pending_rows={pending_rows} pending_clips={len(tasks)}", flush=True)
        # Put already-rendered files first when resuming after a service interruption.
        spooled = {p.name for p in (JOB / "spool").glob("*.mp3")}
        tasks.sort(key=lambda t: t.key.rsplit("/", 1)[1] not in spooled)
        iterator = iter(tasks)
        completed = written = 0
        batch = []
        last_log = last_write = time.monotonic()
        with ThreadPoolExecutor(synth_workers) as synth, ThreadPoolExecutor(net_workers) as net:
            rendering = {}
            uploading = {}
            while True:
                while len(rendering) < synth_workers * 2 and len(uploading) < net_workers * 3:
                    clip = next(iterator, None)
                    if clip is None:
                        break
                    rendering[synth.submit(render, clip)] = clip
                active = set(rendering) | set(uploading)
                if not active:
                    break
                for future in wait(active, return_when=FIRST_COMPLETED).done:
                    if future in rendering:
                        clip = rendering.pop(future)
                        uploading[net.submit(upload, cfg, clip, future.result())] = clip
                    else:
                        clip = uploading.pop(future)
                        future.result()
                        batch.append(clip)
                now = time.monotonic()
                if batch and (len(batch) >= 80 or now - last_write >= 5):
                    commit(db, batch)
                    completed += len(batch)
                    written += sum(len(clip.refs) for clip in batch)
                    batch.clear()
                    last_write = now
                if now - last_log >= 30:
                    print(
                        f"verified_clips={completed}/{len(tasks)} database_rows={written}/{pending_rows} "
                        f"elapsed_s={int(now - started)}",
                        flush=True,
                    )
                    last_log = now
            if batch:
                commit(db, batch)
        print("Finished; checking database coverage.", flush=True)
        remaining, count, unresolved = inventory(db, prefix)
        if remaining or unresolved:
            raise RuntimeError(
                f"Coverage audit: {len(remaining)} clips pending, {len(unresolved)} source rows unresolved"
            )
        print(f"VERIFIED all {count} database records", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=Path.home() / "hd_justice_manage/instance/config.ini")
    parser.add_argument("--synth-workers", type=int, default=8)
    parser.add_argument("--net-workers", type=int, default=20)
    args = parser.parse_args()
    os.umask(0o077)
    JOB.mkdir(exist_ok=True)
    (JOB / "spool").mkdir(exist_ok=True)
    cfg = configparser.ConfigParser(interpolation=None)
    with args.config.open(encoding="utf-8-sig") as stream:
        cfg.read_file(stream)
    with (JOB / "worker.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        subprocess.run(
            [
                "clang",
                "-O2",
                "-fobjc-arc",
                "-framework",
                "AVFoundation",
                "-framework",
                "Foundation",
                str(Path(__file__).with_name("daniel.m")),
                "-o",
                str(JOB / "daniel"),
            ],
            check=True,
        )
        try:
            run(cfg, args.synth_workers, args.net_workers)
        finally:
            for proc in PROCS:
                if proc.poll() is None:
                    proc.stdin.close()
                    proc.terminate()
                    proc.wait()
