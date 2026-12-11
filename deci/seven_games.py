"""Publish seven textbook games using authored visual meanings and verified recordings."""

from collections import Counter, defaultdict
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
import re
import wave

import click
from flask.cli import with_appcontext

from ext import db
from . import store as s, textbooks
from .challenge_bank import normalize, require, words as tokens
from .challenge_mastery_content import add_forms
from .challenge_materials import option, rotate
from .challenge_release import CATALOG, install_unit, selected_level_inventory, verify
from .challenge_textbooks import make_form
from .h04_audio import HETERONYMS, TOKEN, key_for, pcm_wave, read_audio, read_json, write_json
from .image_assets import image_digest
from .training_levels import TRAINING_LEVELS

VERSION = "textbook-seven-1"
GAMES = ("H02", "H03", "S02", "S03", "S04", "R07", "W06")
ROOT = Path(__file__).parent
ASSETS = ROOT / "static/assets/seven"
PUBLIC = "/deci/static/assets/seven/"
TIER_ORDER = {tier: (i, difficulty) for i, (_, tier, difficulty) in enumerate(TRAINING_LEVELS.values())}
RELATIONS = (
    ("left", "to the left of", ["left of", "on the left of"]),
    ("right", "to the right of", ["right of", "on the right of"]),
    ("above", "above", ["north of"]),
    ("below", "below", ["south of"]),
)
STORY_HEAD = re.compile(r"[a-z]+(?:[-' ][a-z]+){0,6}\Z")


@lru_cache(maxsize=1)
def storyboards():
    rows = read_json(ROOT / "data/seven-storyboards.json")
    by_family = defaultdict(list)
    heads, scenes = set(), set()
    for row in rows:
        head, scene, frames = row["head"], row["scene"], row["frames"]
        require(STORY_HEAD.fullmatch(head) and len(head) <= 42 and head not in heads and scene not in scenes
                and scene.startswith("story-") and row["senses"] and row["kind"] and row["trait"]
                and len(frames) in (1, 2) and all(isinstance(f, str) and 2 <= len(f.split()) <= 5 for f in frames),
                f"重复或不完整的情景图审校记录 {head}")
        heads.add(head)
        scenes.add(scene)
        by_family[row["family"]].append(row)
    require(all(len(group) >= 3 and len({tuple(row["frames"]) for row in group}) == len(group)
                for group in by_family.values()), "情景图组缺少有区别的对照图")
    return rows, tuple(tuple(row["head"] for row in group) for group in by_family.values())


def visual_vocab():
    result = {}
    for line in (ROOT / "data/seven-visual-vocab.tsv").read_text(encoding="utf-8-sig").splitlines():
        if not line:
            continue
        values = line.split("\t")
        require(len(values) in (5, 6), "图义审校记录字段无效")
        head, senses, glyph, group, english = values[:5]
        kind, trait = english.split(";")
        require(head not in result and TOKEN.fullmatch(head)
                and all((senses, glyph, kind, trait)), f"{head} 的图义审校数据无效")
        result[head] = dict(head=head, senses=senses.split("|"), glyph=glyph, group=group, kind=kind, trait=trait)
        if len(values) == 6:
            scene = values[5]
            require(re.fullmatch(r"[a-z]+(?:-[a-z]+)*", scene), f"{head} 的审校示意图名称无效")
            result[head]["scene"] = scene
    rows, _ = storyboards()
    for row in rows:
        head = row["head"]
        # A reviewed context board may replace a standalone icon for the same
        # term. Its scene and frame art produce new, immutable material IDs.
        glyph = " ".join(row["frames"])
        result[head] = dict(head=head, senses=row["senses"], glyph=glyph, group=row["family"],
                            kind=row["kind"], trait=row["trait"], scene=row["scene"])
        if row.get("audio"):
            result[head]["audio"] = row["audio"]
    return result


def stress_vocab():
    result = {}
    for line in (ROOT / "data/seven-us-stress.txt").read_text(encoding="utf-8-sig").splitlines():
        if not line or line.startswith("#"):
            continue
        syllables, main, *headwords = line.split()
        count, stressed = int(syllables), int(main)
        require(2 <= count <= 6 and 1 <= stressed <= count, "音节与重音标注无效")
        for raw in headwords:
            head = raw.lower()
            require(head not in result and re.fullmatch(r"[a-z]{2,32}", head), f"重复或不可靠的音节词 {head}")
            result[head] = (count, stressed)
    return result


def verified_concept(word, concepts):
    c = concepts.get(normalize(word["headword"]))
    if not c or c["head"] in HETERONYMS or not any(z in word["gloss_zh"] for z in c["senses"]):
        return None
    # The speaking exemplar must not contain the word that the learner is forbidden to say.
    head = tokens(c["head"])
    cue = tokens(c["kind"] + " " + c["trait"])
    if any(cue[i:i + len(head)] == head for i in range(len(cue))):
        return None
    return c


def anchor(word):
    return {k: word[k] for k in ("id", "headword", "gloss_zh", "word_tier")}


def image_data(concept, relation=None):
    content = dict(head=concept["head"], glyph=concept["glyph"], group=concept["group"])
    if "scene" in concept:
        content["scene"] = concept["scene"]
    if relation:
        content["relation"] = relation
    return dict(content, id=s.digest(content)[:24])


def relation_for(concept):
    return RELATIONS[int(s.digest(concept["head"])[:8], 16) % len(RELATIONS)]


def chosen_words(unit, concepts, phonetics):
    words_ = unit["words"]
    senses = Counter(normalize(w["headword"]) for w in words_)
    visual = [w for w in words_ if verified_concept(w, concepts) and senses[normalize(w["headword"])] == 1]
    rhythmic = [w for w in words_ if (h := normalize(w["headword"])) in phonetics and h not in HETERONYMS]
    missing = "图义素材" if not visual else "重音素材"
    require(visual and rhythmic, f"{unit['book_id']}/{unit['unit_id']} 缺少{missing}")
    # Prefer a literal, distinguishable object or place before harder abstract clues.
    weak = {"cancer", "military", "signal", "spot", "shadow", "bar", "lap"}
    visual.sort(key=lambda w: (
        normalize(w["headword"]) in weak, concepts[normalize(w["headword"])]["group"] == "action",
        TIER_ORDER[w["word_tier"]][0], len(w["headword"]), w["id"],
    ))
    rhythmic.sort(key=lambda w: (phonetics[normalize(w["headword"])][0], TIER_ORDER[w["word_tier"]][0],
                                normalize(w["headword"]), w["id"]))
    return anchor(visual[0]), anchor(rhythmic[0])


def distractors(concept, concepts):
    # These are unlabelled, original learning pictograms, not replacement target words.
    choices = [concepts[h] for h in ("compass", "butterfly", "orange", "scissors", "trophy", "umbrella")
               if concepts[h]["group"] != concept["group"] and concepts[h]["glyph"] != concept["glyph"]
               and h != concept["head"]]
    require(len(choices) >= 2, f"{concept['head']} 缺少明显不同的候选图")
    return choices[:2]


def audio_texts(visual, rhythmic, concept):
    _direction, position, _alt = relation_for(concept)
    head = visual["headword"]
    beat = rhythmic["headword"]
    if TIER_ORDER[rhythmic["word_tier"]][1] == "hard":
        beat = f"Please say {beat} again."
    return {"H02": head, "H03": beat, "S03": f"Go to the station marked {head}, {position} the green flag."}


def plan_from(official, eds):
    concepts, phonetics = visual_vocab(), stress_vocab()
    art, jobs, units = {}, {}, []
    for key in sorted(official):
        original, rhythmic = chosen_words(eds[key], concepts, phonetics)
        notion = verified_concept(original, concepts)
        route, _, _ = relation_for(notion)
        images = [image_data(c) for c in [notion, *distractors(notion, concepts)]]
        images.append(image_data(notion, route))
        for image in images:
            art[image["id"]] = image
        voice = audio_texts(original, rhythmic, notion)
        for line in voice.values():
            jobs[key_for(line)] = line
        units.append(dict(book_id=key[0], unit_id=key[1], visual=original, rhythmic=rhythmic))
    return dict(format=VERSION, units=units, art=list(art.values()),
                jobs=[dict(id=k, text=v) for k, v in sorted(jobs.items())])


def catalogue():
    books = {b["id"]: b for b in textbooks.books("senior")}
    official = {(b["id"], u["id"]) for b in books.values() for u in b["units"]}
    return books, official


def editions_for(official):
    result = {ident: e for e in s.records("game_edition", owner=CATALOG)
              if (ident := (e["book_id"], e["unit_id"])) in official}
    require(result.keys() == official, "正式教材中存在尚未发布的单元")
    return result


@click.command("deci-seven-plan")
@click.argument("output", type=click.Path(dir_okay=False, path_type=Path))
@with_appcontext
def plan_seven(output):
    """Choose verified official unit words and prepare all audio and diagram jobs."""
    try:
        _, official = catalogue()
        plan = plan_from(official, editions_for(official))
        write_json(output, plan)
    except (KeyError, TypeError, ValueError, OSError) as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(f"已规划 {len(plan['units'])} 个单元、{len(plan['jobs'])} 段录音、{len(plan['art'])} 张图片")




def neutral_choices(concept, concepts, word):
    shuffled = rotate([concept, *distractors(concept, concepts)], word["id"])
    result = [dict(id=f"card-{i}", label=f"图片 {i + 1}", image_url=PUBLIC + image_data(c)["id"] + ".png")
              for i, c in enumerate(shuffled)]
    return result, next(row["id"] for row, c in zip(result, shuffled) if c == concept)


def beat_options(count, stress, word_id):
    choices = [option("hit", f"{count} 个音节，第 {stress} 个最重")]
    other = 1 if stress != 1 else 2
    choices.extend([option("other-beat", f"{count} 个音节，第 {other} 个最重"),
                    option("other-count", f"{count + 1} 个音节，第 {stress} 个最重")])
    return rotate(choices, word_id)


def forms_for(row, concepts, phonetics, voice):
    visual, rhythmic = row["visual"], row["rhythmic"]
    concept = verified_concept(visual, concepts)
    require(concept, "主考词与图义未核对或口语线索泄露目标词")
    head = visual["headword"]
    meaning = next(z for z in concept["senses"] if z in visual["gloss_zh"])
    route, position, alt = relation_for(concept)
    pictures, pictured = neutral_choices(concept, concepts, visual)
    cards = PUBLIC + image_data(concept)["id"] + ".png"
    map_url = PUBLIC + image_data(concept, route)["id"] + ".png"
    def sheet(game, w, face, answer, feedback):
        difficulty = TIER_ORDER[w["word_tier"]][1]
        variant = VERSION + "-" + s.digest([game, difficulty, face, answer])[:20]
        return w["id"], make_form(w["id"], game, difficulty, variant, face, answer, feedback)

    heard = sheet("H02", visual, dict(
        prompt="先听完整口令，再给包裹选择对应的图片。",
        choices=pictures, media={"prompt": voice["H02"]},
    ), {"choices": [pictured]}, f"录音说的是「{head}」。本单元对应义项：{meaning}。")

    count, stress = phonetics[normalize(rhythmic["headword"])]
    beat_prompt = ("先听完整个词，再选音节数和最重的一拍。"
                   if TIER_ORDER[rhythmic["word_tier"]][1] != "hard" else
                   "听整句，找准目标词，再判断它有几个音节、哪一拍最重。")
    rhythm = sheet("H03", rhythmic, dict(
        prompt=beat_prompt, choices=beat_options(count, stress, rhythmic["id"]),
        media={"prompt": voice["H03"]},
    ), {"choices": ["hit"]}, f"按本题美式示范，「{rhythmic['headword']}」有 {count} 个音节，主重音在第 {stress} 个。")

    speak = sheet("S02", visual, dict(
        prompt=f"看图并说出本单元的英文口令。本题取「{meaning}」这个义项。",
        image_url=cards,
    ), {"accepted": [head]}, f"可对照回听自己的录音。对应教材词是「{head}」。")

    navigate = sheet("S03", visual, dict(
        prompt="先听路线、看图，再用一句英文说清目的地、参照物和它们的位置。", image_url=map_url,
        media={"prompt": voice["S03"]},
    ), {"slots": {"destination": [head, f"{head} station", f"station marked {head}"],
                  "reference": ["green flag", "flag"], "relation": [position, *alt]}},
        f"参考路线：The station marked {head} is {position} the green flag.")

    exemplar = f"参考线索：\n类别或含义：{concept['kind']}\n可区分的特征：{concept['trait']}"
    features = {"meaning-kind", "distinguishing-detail"}
    describe = sheet("S04", visual, dict(
        prompt=f"这张图表示「{meaning}」。不用下方禁词，用英语描述类别和一条能区分它的特征。",
        image_url=cards, forbidden=[head], choices=pictures,
    ), {"forbidden_forms": [f"the {head}", f"a {head}"], "features": sorted(features),
        "distinguishing": ["distinguishing-detail"]}, exemplar)

    if concept["group"] == "action":
        clue = f"The final workshop teaches people {concept['kind']}."
        same = f"In the final workshop, people learn to {head}."
        false = f"The final workshop does not teach people to {head}."
        other = "The final workshop only introduces the instructor and closes immediately."
        first = "The guide asks visitors to do the activity on this card."
        second = "Tomorrow, we will learn to do the activity on this card."
        answer_one = f"The guide asks visitors to {head}."
        answer_two = f"Tomorrow, we will learn to {head}."
    else:
        clue = f"There is a section in the final display about {concept['kind']}. A clue to the topic: {concept['trait']}."
        same = f"The final display has a section about the {head}."
        false = f"The final display has no section about the {head}."
        other = "The final display includes only the order of the talks, with no other information."
        first = "The first section explains the pictured subject."
        second = "The guide tells visitors where to find information about the pictured subject."
        answer_one = f"The first section explains the {head}."
        answer_two = f"The guide tells visitors where to find information about the {head}."
    positions = rotate([("equivalent", same), ("negation", false), ("unrelated", other)], visual["id"])
    segments = [dict(choice_id=k, text=v) for k, v in positions]
    passphrase = sheet("R07", visual, dict(
        prompt="根据改写线索，回到原文找语义一致的片段。留意两句都出现同一个词但结论相反的情况。",
        clue=clue, segments=segments, choices=[option(k, v) for k, v in positions],
    ), {"choices": ["equivalent"]}, f"可等价改写的是这一句：{same}\n反向干扰：{false}")

    cue = f"写作线索：{concept['kind']}；{concept['trait']}。"
    edit = sheet("W06", visual, dict(
        prompt="把两处模糊指代换成准确的教材用词，保留每句的主语、时间和原意。请分别提交两个完整英文句子。",
        fields={"first": f"{first}\n{cue}", "second": f"{second}\n{cue}"},
    ), {"accepted": {"first": [answer_one], "second": [answer_two]},
        "wrong": {"first": [first], "second": [second]}},
        f"参考改稿\n① {answer_one}\n② {answer_two}")
    return [heard, rhythm, speak, navigate, describe, passphrase, edit]




def immutable_asset(name, payload):
    path = ASSETS / name
    if path.exists():
        require(path.read_bytes() == payload, f"静态素材 {name} 不能被替换")
    else:
        path.write_bytes(payload)
    return PUBLIC + name


@lru_cache(maxsize=900)
def recording(clips, sentence):
    audio = pcm_wave(read_audio(clips / (key_for(sentence) + ".wav"), max_seconds=12))
    return immutable_asset(sha256(audio).hexdigest()[:24] + ".wav", audio)


def ready_art(path, rows):
    for art in rows:
        name = art["id"] + ".png"
        payload = (path / name).read_bytes()
        require(payload[:8] == b"\x89PNG\r\n\x1a\n" and payload[12:16] == b"IHDR"
                and 200 <= int.from_bytes(payload[16:20], "big") <= 950
                and 160 <= int.from_bytes(payload[20:24], "big") <= 850,
                f"图像尺寸或 PNG 文件头错误：{name}")
        require(image_digest(PUBLIC + name) == sha256(payload).hexdigest(), f"图片未在 OSS 校验登记：{name}")


def assert_anchors(edition, anchors):
    words_ = {word["id"]: word for word in edition["words"]}
    require(all(p["id"] in words_ and anchor(words_[p["id"]]) == p for p in anchors),
            "发布前主考词、教材释义或分档已变更")
    return words_


def merge_forms(edition, anchors, proposed, disabled):
    words_ = assert_anchors(edition, anchors)
    count = sum(add_forms(words_[wid], [f]) for wid, f in proposed)
    public_counts = selected_level_inventory(edition, disabled)
    require(all(any(public_counts[game].values()) for game in GAMES),
            f"{edition['book_id']}/{edition['unit_id']} 发布后仍有未开放玩法")
    if count:
        edition["version"] = VERSION + "-" + s.digest(edition["words"])[:16]
        verify(edition)
    return count


@click.command("deci-seven-release")
@click.argument("plan", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.argument("art", type=click.Path(exists=True, file_okay=False, path_type=Path))
@click.argument("clips", type=click.Path(exists=True, file_okay=False, path_type=Path))
@click.option("--publish", is_flag=True, help="追加到正式题库。默认仅安装本地静态素材并预检。")
@with_appcontext
def release_seven(plan, art, clips, publish):
    """Make every one of the seven games playable in every official senior unit."""
    planned_units = 0
    prepared_forms = 0
    try:
        data = read_json(plan)
        books, official = catalogue()
        eds = editions_for(official)
        require(data == plan_from(official, eds), "录音和图片计划必须匹配当前正式词表和题面规则")
        concepts, phonetics = visual_vocab(), stress_vocab()
        ASSETS.mkdir(parents=True, exist_ok=True)
        ready_art(art, data["art"])
        pending = defaultdict(list)
        for row in data["units"]:
            key = row["book_id"], row["unit_id"]
            anchors = row["visual"], row["rhythmic"]
            line = audio_texts(*anchors, verified_concept(anchors[0], concepts))
            voices = {game: recording(clips, text) for game, text in line.items()}
            forms = forms_for(row, concepts, phonetics, voices)
            disabled = s.get("game_disabled", list(key), [], owner=CATALOG)
            n = merge_forms(eds[key], anchors, forms, disabled)
            if n:
                pending[key[0]].append((key[1], anchors, forms))
                planned_units += 1
                prepared_forms += n
        if publish:
            db.session.rollback()
            planned_units = prepared_forms = 0
            for book, entries in sorted(pending.items()):
                s.lock(CATALOG)
                for uid, anchors, forms in entries:
                    key = [book, uid]
                    edition = s.get("game_edition", key, owner=CATALOG)
                    require(edition, "单元未发布")
                    expected = [(w["id"], w["headword"], w["gloss_zh"]) for w in edition["words"]]
                    disabled = s.get("game_disabled", key, [], owner=CATALOG)
                    count = merge_forms(edition, anchors, forms, disabled)
                    if count:
                        install_unit(edition, books[book]["stage"], expected)
                        prepared_forms += count
                        planned_units += 1
                db.session.commit()
    except (KeyError, TypeError, ValueError, OSError, wave.Error) as exc:
        db.session.rollback()
        raise click.ClickException(str(exc)) from exc
    click.echo(f"{'已发布' if publish else '预检通过'} {planned_units} 个单元，共新增 {prepared_forms} 题；"
               f"七款玩法可开范围 {len(official)}/{len(official)} 个单元")

