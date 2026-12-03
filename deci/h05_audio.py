"""Publish listening-comprehension scenes with two explicit spatial instructions."""

from collections import defaultdict
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
import wave

import click
from flask.cli import with_appcontext

from ext import db
from . import store as s, textbooks
from .challenge_bank import normalize, require
from .challenge_mastery_content import add_forms
from .challenge_materials import option, rotate
from .challenge_release import CATALOG, install_unit, verify
from .challenge_textbooks import make_form
from .h04_audio import HETERONYMS, TOKEN, VOICE_EDITION, key_for, pcm_wave, read_audio, read_json, write_json
from .training_levels import TRAINING_LEVELS


VERSION = "textbook-h05-1"
ASSETS = Path(__file__).parent / "static/assets/h05"
PUBLIC = "/deci/static/assets/h05/"
REFERENCES = {"star": "星形", "circle": "圆形", "square": "正方形"}
RELATIONS = {"left": ("to the left of", "左边"), "right": ("to the right of", "右边"),
             "above": ("above", "上方"), "below": ("below", "下方")}
PROMPTS = {
    "easy": "仔细听一条指令，再选词卡、参照形状和位置。",
    "normal": "听完整条指令，把词卡、参照物和位置组合起来。",
    "hard": "录音里有两条指令。请按最后一条选择词卡、参照物和位置。",
}


def scene(words, tier, difficulty):
    target = next(word for word in words if word["word_tier"] == tier)
    other = [word for word in words if word["id"] != target["id"]]
    require(len(other) == 2 and len({normalize(w["headword"]) for w in words}) == 3, "听令需要三张不同词卡")
    head = normalize(target["headword"])
    require(TOKEN.fullmatch(head) and head not in HETERONYMS, f"无法可靠播读词卡：{head}")
    seed = int(s.digest([head, difficulty])[:8], 16)
    references = list(REFERENCES)
    relations = list(RELATIONS)
    ref = references[seed % len(references)]
    relation = relations[(seed // len(references)) % len(relations)]
    pos_en, pos_zh = RELATIONS[relation]
    if difficulty == "easy":
        spoken = f"Put the card marked {head} {pos_en} the {ref}."
    elif difficulty == "normal":
        spoken = f"Find the card labeled {head}. Move it {pos_en} the {ref}."
    else:
        first_ref = references[(references.index(ref) + 1) % len(references)]
        first_pos = RELATIONS[relations[(relations.index(relation) + 2) % len(relations)]][0]
        foil = normalize(other[0]["headword"])
        require(TOKEN.fullmatch(foil) and foil not in HETERONYMS, "无法可靠播读干扰词卡")
        spoken = f"Put the card marked {foil} {first_pos} the {first_ref}. Then put the card marked {head} {pos_en} the {ref}."
    return dict(
        target_id=target["id"], difficulty=difficulty, sentence=spoken,
        face=dict(prompt=PROMPTS[difficulty], context="桌上有标注英文的词卡和三种形状。听指令完成放置。",
                  fields=dict(
                      object=rotate([option("target", target["headword"])]
                                    + [option(f"card-{i}", w["headword"]) for i, w in enumerate(other)], [seed, "word"]),
                      reference=rotate([option(k, v) for k, v in REFERENCES.items()], [seed, "reference"]),
                      relation=rotate([option(k, zh) for k, (_, zh) in RELATIONS.items()], [seed, "relation"]),
                  )),
        answer=dict(combinations=[dict(object="target", reference=ref, relation=relation)]),
        feedback=f"目标是「{target['headword']}」词卡，放在{REFERENCES[ref]}的{pos_zh}。\n{spoken}",
    )


def scenes(words):
    require(len(words) == 3 and {w["word_tier"] for w in words} == {t for _, t, _ in TRAINING_LEVELS.values()},
            "三档听令题必须分别使用本单元三档的正式词汇")
    return [scene(words, tier, difficulty) for _, tier, difficulty in TRAINING_LEVELS.values()]


def make_plan(base):
    require(base["format"] == VOICE_EDITION, "需要已验证的声浪词汇计划")
    jobs = {}
    for row in base["units"]:
        for q in scenes(row["words"]):
            sentence = q["sentence"]
            jobs[key_for(sentence)] = sentence
    return dict(format=VERSION, units=base["units"],
                jobs=[dict(id=k, text=v) for k, v in sorted(jobs.items())])


@lru_cache(maxsize=900)
def voice_for(clips, sentence):
    audio = pcm_wave(read_audio(clips / (key_for(sentence) + ".wav"), max_seconds=18))
    name = sha256(audio).hexdigest()[:24] + ".wav"
    path = ASSETS / name
    if path.exists():
        require(path.read_bytes() == audio, "录音版本文件不能覆盖")
    else:
        path.write_bytes(audio)
    return PUBLIC + name


@click.command("deci-h05-plan")
@click.argument("source", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.argument("output", type=click.Path(dir_okay=False, path_type=Path))
def plan_h05(source, output):
    """Prepare real English commands from the recorded three-band vocabulary."""
    try:
        data = make_plan(read_json(source))
        write_json(output, data)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(f"规划 {len(data['units'])} 个单元、{len(data['jobs'])} 段英语指令")


@click.command("deci-h05-release")
@click.argument("plan", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.argument("clips", type=click.Path(exists=True, file_okay=False, path_type=Path))
@click.option("--publish", is_flag=True, help="验证题面后写入正式教材库。默认只准备 WAV 和预检。")
@with_appcontext
def release_h05(plan, clips, publish):
    """Preserve current editions, adding only three verified spatial listening questions."""
    try:
        data = read_json(plan)
        require(data["format"] == VERSION and data == make_plan(dict(data, format=VOICE_EDITION)), "录音文本与题面计划不一致")
        by_key = {(r["book_id"], r["unit_id"]): r["words"] for r in data["units"]}
        books = {b["id"]: b for b in textbooks.books("senior")}
        expected = {(b["id"], u["id"]) for b in books.values() for u in b["units"]}
        require(by_key.keys() == expected and len(data["units"]) == len(expected), "计划须覆盖全部正式高中教材且单元不重复")
        ASSETS.mkdir(parents=True, exist_ok=True)
        rows = {key: edition for edition in s.records("game_edition", owner=CATALOG)
                if (key := (edition["book_id"], edition["unit_id"])) in expected}
        require(rows.keys() == expected, "存在尚未发布的正式教材单元")
        pending = {}
        count = 0
        for key, source_words in by_key.items():
            edition = rows[key]
            words = {word["id"]: word for word in edition["words"]}
            require(all(p["id"] in words and all(p[field] == words[p["id"]][field] for field in ("headword", "word_tier"))
                        for p in source_words), f"{key} 的词条与当前教材不符")
            forms = []
            for q in scenes(source_words):
                face = dict(q["face"], media=dict(prompt=voice_for(clips, q["sentence"])))
                variant = VERSION + "-" + s.digest([q["sentence"], face["media"]])[:16]
                forms.append((q["target_id"], make_form(q["target_id"], "H05", q["difficulty"], variant, face,
                                                       q["answer"], q["feedback"])))
            n = sum(add_forms(words[wid], [form]) for wid, form in forms)
            if n:
                edition["version"] = VERSION + "-" + s.digest(edition["words"])[:16]
                verify(edition)
                pending[key] = (edition, forms)
                count += n
        if publish:
            # End the preflight snapshot. Do not overwrite concurrent editorial corrections.
            db.session.rollback()
            grouped = defaultdict(list)
            for (book, unit), entry in pending.items():
                grouped[book].append((unit, entry))
            committed = actual_added = 0
            for book, entries in sorted(grouped.items()):
                s.lock(CATALOG)
                for unit, (validated, forms) in entries:
                    edition = s.get("game_edition", [book, unit], owner=CATALOG)
                    by_id = {w["id"]: w for w in edition["words"]}
                    before = [(w["id"], w["headword"], w["gloss_zh"], w["word_tier"]) for w in edition["words"]]
                    require(before == [(w["id"], w["headword"], w["gloss_zh"], w["word_tier"]) for w in validated["words"]],
                            f"{book}/{unit} 的词表或档位在发布前发生变更")
                    n = sum(add_forms(by_id[wid], [form]) for wid, form in forms)
                    if n:
                        edition["version"] = VERSION + "-" + s.digest(edition["words"])[:16]
                        verify(edition)
                        install_unit(edition, books[book]["stage"], [w[:3] for w in before])
                        committed += 1
                        actual_added += n
                db.session.commit()
            count = actual_added
        else:
            committed = len(pending)
    except (KeyError, TypeError, ValueError, OSError, wave.Error) as exc:
        db.session.rollback()
        raise click.ClickException(str(exc)) from exc
    click.echo(f"{'已发布' if publish else '通过预检'} {committed} 个单元，共 {count} 道 H05 听令题")

