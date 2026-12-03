"""Release two real recordings for a textbook word, one introductory H01 form per unit."""

from collections import defaultdict
from hashlib import sha256
from pathlib import Path
import re
import wave
from functools import lru_cache

import click
from flask.cli import with_appcontext

from ext import db
from . import store as s, textbooks
from .challenge_bank import normalize, require
from .challenge_mastery_content import add_forms
from .challenge_materials import option, rotate
from .challenge_release import CATALOG, install_unit, verify
from .challenge_textbooks import make_form
from .h04_audio import HOMOPHONES, HETERONYMS, TOKEN, VOICE_EDITION, key_for, pcm_wave, read_audio, read_json


ASSETS = Path(__file__).parent / "static/assets/h01"
PUBLIC = "/deci/static/assets/h01/"
VERSION = "textbook-h01-basic-1"


def phonetic_key(word):
    head = normalize(word["headword"])
    return HOMOPHONES.get(head, head)


def choose_options(word, candidates, stage):
    head = normalize(word["headword"])
    available = {phonetic_key(word)}
    options = [option("target", word["headword"])]
    for other in candidates:
        foil = normalize(other["headword"])
        if not TOKEN.fullmatch(foil) or foil in HETERONYMS or foil[0] == head[0]:
            continue
        sound = phonetic_key(other)
        if sound in available:
            continue
        available.add(sound)
        options.append(option(f"foil-{len(options)}", other["headword"]))
        if len(options) == 3:
            break
    require(len(options) == 3, f"{head} 缺少明确的远音干扰词")
    return rotate(options, [word["id"], stage])


def station_form(word, candidates, tracks):
    first, second = tracks
    require(first != second, "两站必须使用独立渲染的真实录音")
    stations = [choose_options(word, candidates, 0), choose_options(word, list(reversed(candidates)), 1)]
    return make_form(
        word["id"], "H01", "easy", VERSION + "-" + s.digest([first, second, stations])[:16],
        dict(prompt="两站各听一次录音，再选出听到的教材词。", stations=stations,
             media=dict(first=PUBLIC + first, second=PUBLIC + second)),
        dict(stations=["target", "target"]),
        f"两站听到的都是「{word['headword']}」。教材义项：{word['gloss_zh']}。",
    )


@lru_cache(maxsize=600)
def recording(directory, head):
    wave = pcm_wave(read_audio(directory / (key_for(head) + ".wav")))
    digest = sha256(wave).hexdigest()
    return digest[:24] + ".wav", wave


def store_media(tracks):
    ASSETS.mkdir(parents=True, exist_ok=True)
    for name, data in tracks:
        destination = ASSETS / name
        if destination.exists():
            require(destination.read_bytes() == data, f"不能覆盖既有录音 {name}")
        else:
            destination.write_bytes(data)


@click.command("deci-h01-release")
@click.argument("plan", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.argument("first_clips", type=click.Path(exists=True, file_okay=False, path_type=Path))
@click.argument("second_clips", type=click.Path(exists=True, file_okay=False, path_type=Path))
@click.option("--publish", is_flag=True, help="将已验证的题面追加到数据库。不指定时只生成和检查本地 WAV。")
@with_appcontext
def release_h01(plan, first_clips, second_clips, publish):
    """Only publish low-level listening for the official target linked to the H04 recording plan."""
    try:
        source = read_json(plan)
        require(source["format"] == VOICE_EDITION and first_clips.resolve() != second_clips.resolve(),
                "需要两套独立录制的声浪词汇源")
        meta = {b["id"]: b for b in textbooks.books("senior")}
        announced = {}
        for row in source["units"]:
            key = row["book_id"], row["unit_id"]
            require(key not in announced, "词汇录音清单包含重复单元")
            announced[key] = row
        require(set(announced) == {(key, u["id"]) for key, b in meta.items() for u in b["units"]},
                "词汇录音清单必须覆盖全部高中正式教材")
        if publish:
            db.session.rollback()
            s.lock(CATALOG)
        # Read each edition once. The publication verifies every candidate before committing.
        editions = {key: e for e in s.records("game_edition", owner=CATALOG)
                   if (key := (e["book_id"], e["unit_id"])) in announced}
        require(editions.keys() == announced.keys(), "存在尚未发布的高中教材单元")
        retired = set()
        for row in s.records("game_disabled", owner=CATALOG):
            # Actual disable entries are keyed by (book, unit) and stored as ID lists.
            require(isinstance(row, list), "停用记录格式无效")
            retired.update(row)
        packages = defaultdict(list)
        changed = 0
        for key, source_row in announced.items():
            edition = editions[key]
            planned = next((w for w in source_row["words"] if w["word_tier"] == "basic"), None)
            require(planned, "录音计划缺少基础词")
            word = next((w for w in edition["words"] if w["id"] == planned["id"]), None)
            require(word and word["headword"] == planned["headword"] and word["word_tier"] == "basic"
                    and any(f["game"] == "H04" and f.get("available", True) and f["id"] not in retired
                            for f in word["forms"]), f"{key} 缺少对应的已发布基础词录音")
            head = word["headword"]
            require(re.fullmatch(TOKEN, normalize(head)) and normalize(head) not in HETERONYMS, "录音词形不适用")
            tracks = recording(first_clips, head), recording(second_clips, head)
            form = station_form(word, edition["words"], tuple(name for name, _ in tracks))
            store_media(tracks)
            if add_forms(word, [form]):
                edition["version"] = VERSION + "-" + s.digest(edition["words"])[:16]
                verify(edition)
                packages[key[0]].append(edition)
                changed += 1
        if publish:
            for book, packs in packages.items():
                for edition in packs:
                    expected = [(w["id"], w["headword"], w["gloss_zh"]) for w in edition["words"]]
                    install_unit(edition, meta[book]["stage"], expected)
            db.session.commit()
    except (KeyError, TypeError, ValueError, OSError, wave.Error) as exc:
        db.session.rollback()
        raise click.ClickException(str(exc)) from exc
    click.echo(f"{'已发布' if publish else '预检通过'} {changed} 个单元的 H01 低档，已有 {len(announced) - changed} 个单元")

