"""Fill lexical rhythm tiers from a conservative subset of documented US phonetics."""

from collections import Counter, defaultdict
from pathlib import Path
import re
import wave

import click
from flask.cli import with_appcontext
from sqlalchemy import text

from ext import db
from . import store as s
from .audio_level_depth import ASSETS, TIER_INFO, disable_map, merge, waveform
from .challenge_bank import normalize, require
from .challenge_materials import option, rotate
from .challenge_release import CATALOG, install_unit, selected_level_inventory
from .challenge_textbooks import make_form
from .h04_audio import HETERONYMS, key_for, read_json, write_json
from .seven_games import anchor, assert_anchors, beat_options, catalogue, editions_for, stress_vocab
from .training_levels import TRAINING_LEVELS

VERSION = "textbook-h03-depth-1"
HEAD = re.compile(r"[a-z]{3,24}\Z")
VOWELS = "aeiouɑɒæəɛɜɝɚɐʌɪʊɔ"
CONSONANTS = "bcdfghjklmnpqrstvwxyzŋɡʃʒθðɹɾʔçʧʤɫ"
ALLOWED = re.compile(rf"[{VOWELS}{CONSONANTS}ː.ˌˈ]+\Z")
GROUP = re.compile(f"[{VOWELS}]+")
DIPHTHONGS = set("aɪ aʊ ɔɪ eɪ oʊ əʊ ɑɪ ɑʊ".split())
PHRASE_SOURCE = Path(__file__).parent / "data/level-phrase-rhythm.tsv"
PHRASE_ORIGIN = "教材短语完整录音及逐条音节审订"


def phrase_reviews():
    values = {}
    for line in PHRASE_SOURCE.read_text(encoding="utf-8-sig").splitlines():
        if not line or line.startswith("#"):
            continue
        book, unit, phrase, where, syllables, stress = line.split("\t")
        index, count, beat = int(where), int(syllables), int(stress)
        tokens = phrase.split()
        require((book, unit) not in values and 2 <= len(tokens) <= 6
                and all(re.fullmatch("[a-z]+", w) for w in tokens)
                and 1 <= index <= len(tokens) and 2 <= count <= 6 and 1 <= beat <= count,
                f"{book}/{unit} 短语重音审订无效")
        values[book, unit] = (phrase, dict(index=index, head=tokens[index - 1]), count, beat)
    return values


def one_pronunciation(raw):
    cleaned = raw.strip().strip("[]/").strip().replace("\u200b", "").replace("'", "ˈ")
    if not ALLOWED.fullmatch(cleaned) or cleaned.count("ˈ") != 1:
        return None
    if re.search(rf"[{CONSONANTS}][lnm]$", cleaned):
        # Some sources omit the vowel in a syllabic sonorant. Do not guess.
        return None
    chunks = cleaned.split("ˈ")
    syllables = [GROUP.findall(segment) for segment in chunks]
    if any(len(g) > 1 and g not in DIPHTHONGS for segment in syllables for g in segment):
        return None
    count = sum(map(len, syllables))
    stress = len(syllables[0]) + 1
    return (count, stress) if syllables[1] and 2 <= count <= 6 and stress <= count else None


def dictionary_pattern(values):
    patterns = set()
    if not values:
        return None
    for raw in values:
        for variant in re.split("[;,]", raw):
            p = one_pronunciation(variant)
            if not p:
                return None
            patterns.add(p)
    return next(iter(patterns)) if len(patterns) == 1 else None


def phonetics_for(heads):
    saved = defaultdict(set)
    query = text("SELECT headword, phonetic_us FROM deci_vocab_word WHERE phonetic_us IS NOT NULL")
    for head, raw in db.session.execute(query):
        normalized = normalize(head)
        if normalized in heads and isinstance(raw, str) and raw.strip():
            saved[normalized].add(raw)
    confirmed = stress_vocab()
    return {head: (confirmed[head], "教材听力已审校音节表") if head in confirmed else (p, "美式词典音标")
            for head in heads if head in confirmed or (p := dictionary_pattern(saved.get(head)))}


def pronunciation_subject(word):
    head = normalize(word["headword"])
    return bool(HEAD.fullmatch(head) and head not in HETERONYMS)


def sentence(word):
    head = word["headword"]
    return f"Listen for {head} in this example." if word["word_tier"] == "stretch" else head


def candidate_rows(eds, disabled, phonetics, reviewed=None):
    rows = []
    missing = []
    reviewed = reviewed or {}
    for key, edition in sorted(eds.items()):
        coverage = selected_level_inventory(edition, disabled.get(s.digest(list(key)), ()))
        for level, (_, tier, _) in TRAINING_LEVELS.items():
            if coverage["H03"][level]:
                continue
            matches = [w for w in edition["words"] if w["word_tier"] == tier and pronunciation_subject(w)
                       and normalize(w["headword"]) in phonetics]
            matches.sort(key=lambda w: (
                phonetics[normalize(w["headword"])][1] != "教材听力已审校音节表",
                -min(3, phonetics[normalize(w["headword"])][0][0]) if level == "high" else
                phonetics[normalize(w["headword"])][0][0],
                w["headword"].lower(), w["id"],
            ))
            if not matches:
                if level == "high" and key in reviewed:
                    phrase, focus, count, beat = reviewed[key]
                    words_ = [w for w in edition["words"] if w["word_tier"] == tier and normalize(w["headword"]) == phrase]
                    require(len(words_) == 1, f"{key} 短语重音主考词须唯一且在高档")
                    independent = phonetics.get(focus["head"])
                    require(not independent or independent[0] == (count, beat), f"{focus['head']} 的重音记录不一致")
                    rows.append(dict(book=key[0], unit=key[1], word=anchor(words_[0]),
                                     syllables=count, stress=beat, origin=PHRASE_ORIGIN, focus=focus))
                    continue
                missing.append([*key, level])
                continue
            word = anchor(matches[0])
            data, origin = phonetics[normalize(word["headword"])]
            rows.append(dict(book=key[0], unit=key[1], word=word, syllables=data[0], stress=data[1], origin=origin))
    return rows, missing


@click.command("deci-h03-depth-plan")
@click.argument("output", type=click.Path(dir_okay=False, path_type=Path))
@with_appcontext
def plan_h03_depth(output):
    """Find the missing rhythm levels with a single, verifiable US stress pattern."""
    try:
        _, official = catalogue()
        eds = editions_for(official)
        reviewed = phrase_reviews()
        heads = {normalize(w["headword"]) for e in eds.values() for w in e["words"] if pronunciation_subject(w)}
        heads.update(row[1]["head"] for row in reviewed.values())
        phonetics = phonetics_for(heads)
        rows, missing = candidate_rows(eds, disable_map(), phonetics, reviewed)
        jobs = {key_for(sentence(row["word"])): sentence(row["word"]) for row in rows}
        write_json(output, dict(format=VERSION, rows=rows, missing=missing,
                                jobs=[dict(id=k, text=v) for k, v in sorted(jobs.items())]))
    except (ValueError, OSError, KeyError, TypeError) as exc:
        raise click.ClickException(str(exc)) from exc
    counts = Counter(row["word"]["word_tier"] for row in rows)
    click.echo(f"可补 H03 档位 {dict(counts)}；尚无可靠音节资料 {len(missing)} 档")


def rhythm_form(row, url):
    word = row["word"]
    count, stress = row["syllables"], row["stress"]
    require(2 <= count <= 6 and 1 <= stress <= count, "主重音必须对应录音的实际音节")
    _, difficulty = TIER_INFO[word["word_tier"]]
    prompts = {
        "easy": f"这个词有 {count} 个音节。先听录音，再选读得最重的一拍。",
        "normal": "听自然语速的单词，选择音节数和主重音。",
        "hard": "听完整句，找出夹在 Listen for 和 in this example 之间的目标词，判断它的音节和主重音。",
    }
    phrase = row.get("focus")
    if phrase:
        require(difficulty == "hard", "短语重音题须在高档")
        prompts["hard"] = (f"听完整句，在「{word['headword']}」中辨认第 {phrase['index']} 个词，"
                           "判断这个词的音节数与主重音。")
    choices = (rotate([option("hit" if beat == stress else f"other-{beat}", f"第 {beat} 个音节")
                       for beat in range(1, count + 1)], word["id"])
               if difficulty == "easy" else beat_options(count, stress, word["id"]))
    face = dict(prompt=prompts[difficulty], choices=choices, media=dict(prompt=url))
    variant = VERSION + "-" + s.digest([face, word["headword"], count, stress])[:16]
    subject = f"「{word['headword']}」中的「{phrase['head']}」" if phrase else f"「{word['headword']}」"
    return make_form(word["id"], "H03", difficulty, variant, face, dict(choices=["hit"]),
                     f"本题录音{subject}为 {count} 个音节，主重音在第 {stress} 个。依据：{row['origin']}。")


@click.command("deci-h03-depth-release")
@click.argument("plan", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.argument("clips", type=click.Path(exists=True, file_okay=False, path_type=Path))
@click.option("--publish", is_flag=True, help="预检通过后向现有正式题库追加。")
@with_appcontext
def release_h03_depth(plan, clips, publish):
    try:
        data = read_json(plan)
        books, official = catalogue()
        eds = editions_for(official)
        heads = {normalize(row["word"]["headword"]) for row in data["rows"]}
        heads.update(row["focus"]["head"] for row in data["rows"] if "focus" in row)
        phonetics = phonetics_for(heads)
        reviewed = phrase_reviews()
        jobs = {key_for(sentence(row["word"])): sentence(row["word"]) for row in data["rows"]}
        require(data["format"] == VERSION and data["jobs"] == [dict(id=k, text=v) for k,v in sorted(jobs.items())],
                "H03 计划与真实录音文本不符")
        ASSETS.mkdir(parents=True, exist_ok=True)
        excluded = disable_map()
        db.session.remove()
        by_unit, pending, seen = defaultdict(list), defaultdict(list), set()
        for row in data["rows"]:
            word = row["word"]
            key = row["book"], row["unit"]
            require(key in official and (key, word["word_tier"]) not in seen, "H03 档位重复或不在教材范围")
            seen.add((key, word["word_tier"]))
            assert_anchors(eds[key], [word])
            if focus := row.get("focus"):
                evidence = (normalize(word["headword"]), focus, row["syllables"], row["stress"])
                independent = phonetics.get(focus["head"])
                require(word["word_tier"] == "stretch" and reviewed.get(key) == evidence
                        and row["origin"] == PHRASE_ORIGIN and (not independent or independent[0] == evidence[2:]),
                        "教材短语或焦点词的音节标注不一致")
            else:
                require(phonetics.get(normalize(word["headword"])) == ((row["syllables"], row["stress"]), row["origin"]),
                        "音节标注不一致")
            spoken = sentence(word)
            by_unit[key].append((row, rhythm_form(row, waveform(clips, spoken))))
        for (book, unit), bundle in by_unit.items():
            edition = eds[book, unit]
            forms = [(row["word"]["id"], f) for row, f in bundle]
            if merge(edition, forms, excluded.get(s.digest([book, unit]), ()), VERSION):
                pending[book].append((unit, bundle))
        if publish:
            db.session.rollback()
            for book, entries in sorted(pending.items()):
                s.lock(CATALOG)
                for unit, bundle in entries:
                    key = [book, unit]
                    edition = s.get("game_edition", key, owner=CATALOG)
                    assert_anchors(edition, [row["word"] for row, _ in bundle])
                    forms = [(row["word"]["id"], f) for row, f in bundle]
                    if merge(edition, forms, s.get("game_disabled", key, [], owner=CATALOG), VERSION):
                        expected = [(w["id"], w["headword"], w["gloss_zh"]) for w in edition["words"]]
                        install_unit(edition, books[book]["stage"], expected)
                db.session.commit()
    except (ValueError, OSError, KeyError, TypeError, wave.Error) as exc:
        db.session.rollback()
        raise click.ClickException(str(exc)) from exc
    new = sum(len(bundle) for entries in pending.values() for _, bundle in entries)
    click.echo(f"{'已发布' if publish else '通过预检'} {new} 道 H03 听辨题；尚缺 {len(data['missing'])} 档")

