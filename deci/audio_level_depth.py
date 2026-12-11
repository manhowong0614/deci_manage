"""Fill real three-level gaps in pronunciation, listening spelling, and map directions."""

from collections import Counter, defaultdict
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
import re
import wave

import click
from flask.cli import with_appcontext

from ext import db
from . import store as s
from .challenge_bank import normalize, require
from .challenge_mastery_content import add_forms
from .challenge_release import CATALOG, install_unit, selected_level_inventory, verify
from .challenge_textbooks import make_form
from .h04_audio import HETERONYMS, TOKEN, VOICE_EDITION, key_for, pcm_wave, read_audio, read_json, write_json
from .image_assets import image_digest
from .seven_games import anchor, catalogue, editions_for, relation_for
from .training_levels import TRAINING_LEVELS

VERSION = "textbook-depth-audio-1"
GAMES = ("S01", "S03", "W02")
ASSETS = Path(__file__).parent / "static/assets/depth-audio"
PUBLIC = "/deci/static/assets/depth-audio/"
TIER_INFO = {tier: (level, difficulty) for level, (_, tier, difficulty) in TRAINING_LEVELS.items()}


def disable_map():
    records = s.DeciRecord
    return dict(db.session.execute(db.select(records.digest, records.value).where(
        records.owner == CATALOG, records.kind == "game_disabled"
    )).all())


def head_safe(word):
    head = normalize(word["headword"])
    return bool(TOKEN.fullmatch(head) and head not in HETERONYMS and 2 <= len(head) <= 32)


def accepted_spelling(word, disabled):
    head = normalize(word["headword"])
    for form in word["forms"]:
        if (form["game"] == "W01" and form["difficulty"] == "hard" and form.get("available", True)
                and not form.get("mastery_only") and form["id"] not in disabled):
            values = form["answer"]["accepted"]
            if head in {normalize(value) for value in values}:
                return list(values)
    return None


def route_assets(word):
    relation, position, alternatives = relation_for({"head": normalize(word["headword"])})
    head = word["headword"]
    difficulty = TIER_INFO[word["word_tier"]][1]
    if difficulty == "easy":
        sentence = f"Go to the station marked {head}, {position} the green flag."
    elif difficulty == "normal":
        sentence = f"Your destination is the station marked {head}. It is {position} the green flag."
    else:
        sentence = f"Pass the orange marker first. Then find the station marked {head}, {position} the green flag."
    token = dict(head=normalize(head), glyph="✦", group="direction", relation=relation, layout=difficulty)
    return sentence, dict(token, id=s.digest(token)[:24]), position, alternatives


def assemble_plan(official, eds, h04, disabled):
    require(h04["format"] == VOICE_EDITION, "只使用已验证的正式教材录音计划")
    voices = {(r["book_id"], r["unit_id"]): {w["word_tier"]: w for w in r["words"]} for r in h04["units"]}
    solid = {normalize(w["headword"]) for row in h04["units"] for w in row["words"]}
    require(voices.keys() == official, "录音计划与正式教材不一致")
    jobs, art, units = {}, {}, []
    missing = []
    for key in sorted(official):
        edition = eds[key]
        by_id = {w["id"]: w for w in edition["words"]}
        excluded = set(disabled.get(s.digest(list(key)), ()))
        coverage = selected_level_inventory(edition, excluded)
        tasks = []
        for level, (_, tier, difficulty) in TRAINING_LEVELS.items():
            proposed = voices[key].get(tier)
            primary = by_id.get(proposed["id"]) if proposed else None
            require(primary and anchor(primary) == proposed and head_safe(primary), f"{key} 缺合格的正式录音词")
            for game in GAMES:
                if coverage[game][level]:
                    continue
                word = primary
                if game == "W02" and not accepted_spelling(word, excluded):
                    candidates = [w for w in edition["words"] if w["word_tier"] == tier and head_safe(w)
                                  and accepted_spelling(w, excluded)]
                    candidates.sort(key=lambda w: (normalize(w["headword"]) not in solid,
                                                   len(w["headword"]), w["headword"], w["id"]))
                    if not candidates:
                        missing.append(dict(book_id=key[0], unit_id=key[1], game=game, level=level,
                                            reason="该词汇档缺可判分的正式拼写素材"))
                        continue
                    word = candidates[0]
                if game == "S03":
                    spoken, image, _, _ = route_assets(word)
                    art[image["id"]] = image
                else:
                    spoken = word["headword"]
                jobs[key_for(spoken)] = spoken
                tasks.append(dict(game=game, word=anchor(word)))
        if tasks:
            units.append(dict(book_id=key[0], unit_id=key[1], tasks=tasks))
    return dict(format=VERSION, units=units, jobs=[dict(id=k, text=v) for k,v in sorted(jobs.items())],
                art=list(art.values()), missing=missing)


@click.command("deci-audio-depth-plan")
@click.argument("source", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.argument("output", type=click.Path(dir_okay=False, path_type=Path))
@with_appcontext
def plan_audio_depth(source, output):
    """Plan actual missing levels for three compatible game families, without writing to MySQL."""
    try:
        _, official = catalogue()
        plan = assemble_plan(official, editions_for(official), read_json(source), disable_map())
        write_json(output, plan)
    except (TypeError, KeyError, ValueError, OSError) as exc:
        raise click.ClickException(str(exc)) from exc
    counts = Counter(t["game"] for row in plan["units"] for t in row["tasks"])
    click.echo(f"已规划补题 {dict(counts)}；{len(plan['missing'])} 档没有合格拼写素材")


def prepare_asset(name, payload):
    target = ASSETS / name
    if target.exists():
        require(target.read_bytes() == payload, f"静态素材 {name} 不能覆盖")
    else:
        target.write_bytes(payload)
    return PUBLIC + name


@lru_cache(maxsize=2000)
def waveform(clips, spoken):
    audio = pcm_wave(read_audio(clips / (key_for(spoken) + ".wav"), max_seconds=14))
    return prepare_asset(sha256(audio).hexdigest()[:24] + ".wav", audio)


def form_for(game, word, voice, disabled=()):
    head, meaning = word["headword"], word["gloss_zh"]
    _, difficulty = TIER_INFO[word["word_tier"]]
    answer = {}
    if game == "S03":
        spoken, image, position, alternatives = route_assets(word)
        face = dict(prompt="听路线后用英语说明目的地、参照物和位置。",
                    image_url=PUBLIC + image["id"] + ".png",
                    media=dict(prompt=voice(spoken)))
        answer = dict(slots=dict(destination=[head, f"{head} station", f"station marked {head}"],
                                 reference=["green flag", "flag"], relation=[position, *alternatives]))
        feedback = f"The station marked {head} is {position} the green flag."
    elif game == "S01":
        prompt = {
            "easy": f"先看词形「{head}」，听示范后录两遍，再对照声音保留一遍。",
            "normal": f"听完示范，再看词形「{head}」录两遍，比较发音。",
            "hard": "先不看词形，只听示范。再复述并录两遍，对照后自检。",
        }[difficulty]
        face = dict(prompt=prompt, media=dict(sample=voice(head)))
        feedback = f"参考发音词形「{head}」。听听自己的音节、重音与示范有什么不同。"
    elif game == "W02":
        accepted = accepted_spelling(word, disabled)
        require(accepted, f"{head} 没有符合教材的正式拼写答案")
        letters = len(re.findall(r"[a-z]", normalize(head)))
        prompt = {
            "easy": f"参考教材义项「{meaning}」，听完录音后写出完整词形。",
            "normal": f"听音写完整词形，教材主词形共 {letters} 个字母。",
            "hard": "只听录音，直接拼出完整词形。",
        }[difficulty]
        face = dict(prompt=prompt, media=dict(prompt=voice(head)))
        answer = dict(accepted=accepted)
        feedback = f"录音说的是「{head}」。教材义项：{meaning}。"
    else:
        raise ValueError("不支持的补题玩法")
    variant = VERSION + "-" + s.digest([game, difficulty, face, answer])[:16]
    return make_form(word["id"], game, difficulty, variant, face, answer, feedback)


def apply_forms(edition, tasks, disabled, speech):
    by_id = {w["id"]: w for w in edition["words"]}
    built = []
    for task in tasks:
        game, specified = task["game"], task["word"]
        word = by_id.get(specified["id"])
        require(game in GAMES and word and anchor(word) == specified and head_safe(word),
                "题面主考词、词汇档或义项与当前正式教材不符")
        built.append((word["id"], form_for(game, word, speech, disabled)))
    return built


def merge(edition, forms, disabled, version=VERSION):
    by_id = {w["id"]: w for w in edition["words"]}
    count = sum(add_forms(by_id[wid], [form]) for wid, form in forms)
    if count:
        edition["version"] = version + "-" + s.digest(edition["words"])[:16]
        verify(edition)
        coverage = selected_level_inventory(edition, disabled)
        require(all(coverage[f["game"]][TIER_INFO[by_id[wid]["word_tier"]][0]] for wid, f in forms),
                "新题与实际选课档位不一致")
    return count


@click.command("deci-audio-depth-release")
@click.argument("plan", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.argument("art", type=click.Path(exists=True, file_okay=False, path_type=Path))
@click.argument("clips", type=click.Path(exists=True, file_okay=False, path_type=Path))
@click.option("--publish", is_flag=True, help="将通过预检的题面追加到 MySQL。")
@with_appcontext
def release_audio_depth(plan, art, clips, publish):
    """Validate real media and launchable levels before appending an immutable textbook release."""
    try:
        data = read_json(plan)
        require(data["format"] == VERSION, "听说三档计划版本不符")
        books, official = catalogue()
        editions = editions_for(official)
        disabled = disable_map()
        ASSETS.mkdir(parents=True, exist_ok=True)
        jobs, art_jobs, planned = {}, {}, {}
        for row in data["units"]:
            key = row["book_id"], row["unit_id"]
            require(key not in planned and key in official, "录音计划存在重复或非正式单元")
            planned[key] = row["tasks"]
            for task in row["tasks"]:
                word = task["word"]
                if task["game"] == "S03":
                    spoken, image, _, _ = route_assets(word)
                    art_jobs[image["id"]] = image
                else:
                    spoken = word["headword"]
                jobs[key_for(spoken)] = spoken
        require(data["jobs"] == [dict(id=k, text=v) for k,v in sorted(jobs.items())] and
                data["art"] == list(art_jobs.values()), "录音文本和路线图必须匹配题面")
        for item in data["art"]:
            name = item["id"] + ".png"
            payload = (art / name).read_bytes()
            require(payload.startswith(b"\x89PNG\r\n\x1a\n") and payload[12:16] == b"IHDR"
                    and int.from_bytes(payload[16:20], "big") == 600
                    and int.from_bytes(payload[20:24], "big") == 440, f"路线图文件无效 {name}")
            require(image_digest(PUBLIC + name) == sha256(payload).hexdigest(), f"图片未在 OSS 校验登记：{name}")

        def speech(line):
            return waveform(clips, line)

        pending = defaultdict(list)
        counts = Counter()
        ready = {g: Counter() for g in GAMES}
        for key, edition in editions.items():
            suppressed = set(disabled.get(s.digest(list(key)), ()))
            tasks = planned.get(key, ())
            forms = apply_forms(edition, tasks, suppressed, speech)
            if merge(edition, forms, suppressed):
                pending[key[0]].append((key[1], tasks))
                counts.update(f["game"] for _, f in forms)
            levels = selected_level_inventory(edition, suppressed)
            for game in GAMES:
                for level in TRAINING_LEVELS:
                    ready[game][level] += bool(levels[game][level])
        if publish:
            db.session.rollback()
            for book, rows in sorted(pending.items()):
                s.lock(CATALOG)
                for uid, tasks in rows:
                    key = [book, uid]
                    edition = s.get("game_edition", key, owner=CATALOG)
                    suppressed = set(s.get("game_disabled", key, [], owner=CATALOG))
                    forms = apply_forms(edition, tasks, suppressed, speech)
                    if merge(edition, forms, suppressed):
                        expected = [(w["id"], w["headword"], w["gloss_zh"]) for w in edition["words"]]
                        install_unit(edition, books[book]["stage"], expected)
                db.session.commit()
    except (TypeError, KeyError, ValueError, OSError, wave.Error) as exc:
        db.session.rollback()
        raise click.ClickException(str(exc)) from exc
    click.echo(f"{'已发布' if publish else '通过预检'} {dict(counts)}；覆盖 { {g:dict(c) for g,c in ready.items()} }")

