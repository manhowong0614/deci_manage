"""Assemble real, indexed audio for Dolphin Soundwave from published textbook words."""

from array import array
from collections import defaultdict
from hashlib import sha256
import io
import json
from pathlib import Path
import re
import sys
import wave

import click
from flask.cli import with_appcontext

from ext import db
from . import store as s, textbooks
from .challenge_bank import interval_correct, normalize, require
from .challenge_release import CATALOG, install_unit, verify
from .challenge_textbooks import make_form
from .training_levels import WORD_TIERS, prepare_levels

VOICE_EDITION = "textbook-h04-1"
ASSET_DIR = Path(__file__).parent / "static/assets/h04"
RATE = 16000
TOKEN = re.compile(r"[a-z]+(?:[ '-][a-z]+){0,3}\Z")
CARRIERS = ("The words are", "and", "listen again", "one more word")
# An isolated voice clip cannot reliably choose the textbook sense of a heteronym.
HETERONYMS = frozenset(
    "addict address attribute bow close conduct content contest contract convict decrease desert does dove entrance "
    "excuse export graduate house increase insult invalid lead live lives minute object permit present produce "
    "progress project protest read rebel record refuse reject research resume row separate sewer sow subject suspect tear "
    "use wind wound".split()
)
HOMOPHONES = {
    word: group.split()[0]
    for group in (
        "allowed aloud",
        "bare bear",
        "blue blew",
        "brake break",
        "buy by bye",
        "cell sell",
        "dear deer",
        "eye i",
        "feet feat",
        "flour flower",
        "four for fore",
        "hear here",
        "hole whole",
        "hour our",
        "know no",
        "mail male",
        "meet meat",
        "night knight",
        "one won",
        "pair pear",
        "peace piece",
        "plane plain",
        "right write rite",
        "road rode",
        "sea see",
        "son sun",
        "steel steal",
        "there their they're",
        "to too two",
        "wait weight",
        "weak week",
        "wear where",
        "weather whether",
    )
    for word in group.split()
}


def key_for(spoken):
    return s.digest(spoken)[:24]


def select(unit):
    choices, used = [], set()
    candidates = [
        (w, normalize(w["headword"]))
        for w in unit["words"]
        if TOKEN.fullmatch(normalize(w["headword"]))
        and 2 <= len(normalize(w["headword"])) <= 32
        and normalize(w["headword"]) not in HETERONYMS
    ]
    # Short, pronounceable headwords keep the first audio in a unit easy to follow.
    candidates.sort(key=lambda pair: (" " in pair[1], abs(len(pair[1]) - 6), pair[1]))
    for tier in (*WORD_TIERS, "all"):
        for word, term in candidates:
            sound = HOMOPHONES.get(term, term)
            if sound in used or (tier != "all" and word["word_tier"] != tier):
                continue
            used.add(sound)
            choices.append({key: word[key] for key in ("id", "headword", "gloss_zh", "word_tier")})
            if len(choices) == 3:
                return choices
            if tier != "all":
                break
    return choices


def plan_for(editions):
    jobs = {key_for(text): text for text in CARRIERS}
    units = []
    for edition in editions:
        words = select(prepare_levels(edition))
        if not words:
            continue
        for word in words:
            jobs[key_for(word["headword"])] = word["headword"]
        units.append(dict(book_id=edition["book_id"], unit_id=edition["unit_id"], words=words))
    return dict(format=VOICE_EDITION, jobs=[dict(id=k, text=v) for k, v in sorted(jobs.items())], units=units)


def read_audio(path, *, max_seconds=9):
    with wave.open(str(path), "rb") as src:
        require(src.getsampwidth() == 2 and src.getnchannels() in (1, 2), f"非 PCM16 录音：{path.name}")
        rate, channels = src.getframerate(), src.getnchannels()
        require(8000 <= rate <= 48000 and 0 < src.getnframes() <= rate * max_seconds, f"录音长度或采样率无效：{path.name}")
        data = array("h")
        data.frombytes(src.readframes(src.getnframes()))
    if sys.byteorder != "little":
        data.byteswap()
    if channels == 2:
        data = array("h", ((a + b) // 2 for a, b in zip(data[::2], data[1::2])))
    block = rate // 100
    high = max(abs(value) for value in data)
    threshold = max(70, high // 100)
    audible = [
        i
        for i in range(0, len(data), block)
        if sum(v * v for v in data[i : i + block]) >= block * threshold * threshold
    ]
    require(audible and high >= 160, f"录音为空或不可听：{path.name}")
    data = data[max(0, audible[0] - 7 * block) : min(len(data), audible[-1] + 8 * block)]
    require(len(data) >= rate // 8, f"录音正文太短：{path.name}")
    if rate != RATE:
        converted = array("h")
        for index in range(max(0, (len(data) - 1) * RATE // rate)):
            first, off = divmod(index * rate, RATE)
            converted.append((data[first] * (RATE - off) + data[first + 1] * off) // RATE)
        return converted
    return data


def pcm_wave(samples):
    data = array("h", samples)
    if sys.byteorder != "little":
        data.byteswap()
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
        wav.writeframes(data.tobytes())
    return buffer.getvalue()


def assemble(words, speech):
    labels = [w["headword"] for w in words]
    fillers = ["listen again", "one more word"]
    labels.extend(fillers[: 3 - len(labels)])
    samples = array("h")

    def pause(ms):
        samples.extend(array("h", [0]) * (ms * RATE // 1000))

    def say(label):
        start = round(len(samples) * 1000 / RATE)
        samples.extend(speech[key_for(label)])
        return [start, round(len(samples) * 1000 / RATE)]

    pause(90)
    say("The words are")
    pause(170)
    slots = []
    for i, label in enumerate(labels):
        if i == 2:
            say("and")
            pause(80)
        slots.append(say(label))
        pause(160)
    return pcm_wave(samples), slots, round(len(samples) * 1000 / RATE)


def forms_for(words, slots, duration, filename):
    forms = {}
    for position, word in enumerate(words):
        head = word["headword"]
        target = slots[position]
        neighbors = [span for i, span in enumerate(slots) if i != position]
        a, b = target
        neighbor = min(neighbors, key=lambda span: abs(span[0] - a))
        wrong_cut = [a, a + (b - a) // 2]
        wrong_join = [min(a, neighbor[0]), max(b, neighbor[1])]
        entries = [
            ("easy", f"听录音，选出「{head}」的完整声音。可先听两遍，再拖动浮标或选片段。", neighbors),
            ("normal", f"在录音中截取「{head}」的词音。不要带上相邻词。", neighbors),
            ("hard", f"截取「{head}」从起音到结束的完整片段，排除被截断或夹带邻词的区间。", [wrong_cut, wrong_join]),
        ]
        variants = []
        for difficulty, prompt, distractors in entries:
            bounds = sorted([target, *distractors])
            require(len({tuple(span) for span in bounds}) == 3, "候选音频区间重复")
            require(sum(interval_correct(span, target, neighbors) for span in bounds) == 1, "候选音频区间不唯一")
            segments = [dict(id=f"span-{i}", bounds=span) for i, span in enumerate(bounds)]
            chosen = next(item["id"] for item in segments if item["bounds"] == target)
            variants.append(
                make_form(
                    word["id"],
                    "H04",
                    difficulty,
                    f"{VOICE_EDITION}-{filename.removesuffix('.wav')}",
                    dict(
                        prompt=prompt,
                        duration_ms=duration,
                        segments=segments,
                        media=dict(prompt="/deci/static/assets/h04/" + filename),
                    ),
                    dict(target=target, neighbors=neighbors, segment=chosen),
                    f"「{head}」的完整词音位于 {a}–{b} 毫秒，不含相邻词。",
                )
            )
        forms[word["id"]] = variants
    return forms


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf8")


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


@click.command("deci-h04-plan")
@click.argument("path", type=click.Path(dir_okay=False, path_type=Path))
@with_appcontext
def plan_command(path):
    """Read the active official textbook editions and choose real target words."""
    books = [*textbooks.books("junior"), *textbooks.books("senior")]
    scoped = {(book["id"], unit["id"]) for book in books for unit in book["units"]}
    rows = s.records("game_edition", owner=CATALOG)
    editions = [e for e in rows if (e["book_id"], e["unit_id"]) in scoped]
    require({(e["book_id"], e["unit_id"]) for e in editions} == scoped, "存在尚未发布题库的正式教材单元")
    plan = plan_for(editions)
    require(len(plan["units"]) == len(scoped), "存在没有可录制词汇的单元")
    path.parent.mkdir(parents=True, exist_ok=True)
    write_json(path, plan)
    click.echo(f"{len(plan['units'])} 个单元，{len(plan['jobs'])} 个录音片段")


@click.command("deci-h04-assemble")
@click.argument("plan_file", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.argument("clips", type=click.Path(exists=True, file_okay=False, path_type=Path))
@click.argument("output", type=click.Path(dir_okay=False, path_type=Path))
@with_appcontext
def assemble_command(plan_file, clips, output):
    """Build stable WAV assets and intervals from measured PCM, without writing to MySQL."""
    plan = read_json(plan_file)
    require(plan["format"] == VOICE_EDITION, "声浪录音清单版本不符")
    speech = {}
    for job in plan["jobs"]:
        require(job["id"] == key_for(job["text"]), "录音片段编号无效")
        speech[job["id"]] = read_audio(clips / (job["id"] + ".wav"))
    assets = output.parent / "audio"
    assets.mkdir(parents=True, exist_ok=True)
    units = []
    for unit in plan["units"]:
        words = unit["words"]
        track, slots, duration = assemble(words, speech)
        checksum = sha256(track).hexdigest()
        filename = checksum[:24] + ".wav"
        (assets / filename).write_bytes(track)
        units.append(
            dict(**unit, filename=filename, sha256=checksum, forms=forms_for(words, slots, duration, filename))
        )
    write_json(output, dict(format=VOICE_EDITION, units=units))
    click.echo(f"{len(units)} 个单元的真实录音与时间轴已生成")


@click.command("deci-h04-publish")
@click.argument("manifest", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@with_appcontext
def publish_command(manifest):
    """Publish H04 as an additive revision, without replacing any existing game forms."""
    data = read_json(manifest)
    require(data["format"] == VOICE_EDITION, "声浪题包版本不符")
    by_book = defaultdict(list)
    announced = set()
    for row in data["units"]:
        pair = row["book_id"], row["unit_id"]
        require(pair not in announced, "声浪题包包含重复单元")
        announced.add(pair)
        require(
            row["filename"] == row["sha256"][:24] + ".wav" and re.fullmatch(r"[a-f0-9]{64}", row["sha256"]),
            "录音文件名无效",
        )
        audio = (manifest.parent / "audio" / row["filename"]).read_bytes()
        require(sha256(audio).hexdigest() == row["sha256"], "录音已变化")
        with wave.open(io.BytesIO(audio)) as f:
            duration = round(f.getnframes() * 1000 / f.getframerate())
        for word_id, forms in row["forms"].items():
            require(
                forms
                and all(
                    form["game"] == "H04"
                    and form["face"]["duration_ms"] == duration
                    and form["face"]["media"]["prompt"] == "/deci/static/assets/h04/" + row["filename"]
                    for form in forms
                ),
                f"题面与录音文件不符：{word_id}",
            )
        by_book[row["book_id"]].append(row)
    books = {b["id"]: b for stage in ("junior", "senior") for b in textbooks.books(stage)}
    require(
        announced == {(b["id"], u["id"]) for b in books.values() for u in b["units"]}, "声浪题包须覆盖全部正式教材单元"
    )
    ASSET_DIR.mkdir(parents=True, exist_ok=True)
    for row in data["units"]:
        dest = ASSET_DIR / row["filename"]
        if dest.exists():
            require(sha256(dest.read_bytes()).hexdigest() == row["sha256"], "公开录音文件不能覆盖")
        else:
            dest.write_bytes((manifest.parent / "audio" / row["filename"]).read_bytes())
    db.session.rollback()
    published = 0
    try:
        for book, rows in by_book.items():
            s.lock(CATALOG)
            for row in rows:
                uid = row["unit_id"]
                edition = s.get("game_edition", [book, uid], owner=CATALOG)
                require(edition, "单元题库未发布")
                available = {(word["id"], word["headword"]) for word in edition["words"]}
                require(
                    row["forms"].keys() == {w["id"] for w in row["words"]}
                    and all((w["id"], w["headword"]) in available for w in row["words"]),
                    "声浪主考词不在当前单元",
                )
                added = False
                expected = [(w["id"], w["headword"], w["gloss_zh"]) for w in edition["words"]]
                for word in edition["words"]:
                    existing = {(f["game"], f["difficulty"], f["variant_key"]) for f in word["forms"]}
                    new = [
                        f
                        for f in row["forms"].get(word["id"], [])
                        if (f["game"], f["difficulty"], f["variant_key"]) not in existing
                    ]
                    if new:
                        added = True
                        word["forms"].extend(new)
                if not added:
                    continue
                edition["version"] = VOICE_EDITION + "-" + s.digest([book, uid, edition["words"]])[:16]
                verify(edition)
                install_unit(edition, books[book]["stage"], expected)
                published += 1
            db.session.commit()
    except (KeyError, TypeError, ValueError) as exc:
        db.session.rollback()
        raise click.ClickException(str(exc)) from exc
    click.echo(f"已为 {published} 个单元补齐海豚切声浪")
