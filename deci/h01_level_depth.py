"""Use documented sound neighbors for the two advanced H01 listening stations."""

from collections import Counter, defaultdict
from functools import lru_cache
from hashlib import file_digest
from pathlib import Path
import re
import wave

import click
from flask.cli import with_appcontext
from sqlalchemy import text

from ext import db
from . import store as s
from .american_pronunciations import documented_american
from .audio_level_depth import TIER_INFO, disable_map, merge
from .challenge_bank import normalize, require
from .challenge_extensions import word_senses, verify_support
from .challenge_materials import option, rotate
from .challenge_release import CATALOG, install_unit, selected_level_inventory
from .challenge_textbooks import make_form, source_rows
from .h01_audio import PUBLIC, recording, store_media
from .h01_spoken_forms import FINITE, documented_forms
from .h03_level_depth import CONSONANTS, VOWELS
from .h04_audio import HETERONYMS, HOMOPHONES, key_for, read_json, write_json
from .seven_games import anchor, assert_anchors, catalogue, editions_for
from .sonar_topics import TopicFoilBank, verify_topic_foils

VERSION = "textbook-h01-depth-1"
WORD = re.compile(r"[a-z]{2,20}\Z")
EXPRESSION = re.compile(r"[a-z]+(?: [a-z]+){1,3}\Z")
IPA = re.compile(rf"[{VOWELS}{CONSONANTS}]+\Z")
SEGMENT = re.compile(r"aɪ|aʊ|ɔɪ|eɪ|oʊ|əʊ|tʃ|dʒ|.")
SYMBOLS = str.maketrans({"ɡ": "g", "ɹ": "r", "ɫ": "l", "ʧ": "tʃ", "ʤ": "dʒ"})
MARKS = str.maketrans("", "", "ː.ˌˈ' /[]\u200b")
REVIEWED_NEAR_SOUNDS = {
    ("bnu-2019-hs-en-compulsory-1", "u1", "confidence"):
        (("jj-hs-en-compulsory-1", "u4"), "conference", "会议", "冀教版高中必修一 Unit 4 · 校园活动近音对比"),
}


def sounds(raw_set):
    patterns = set()
    for raw in raw_set:
        for line in re.split("[;,]", raw):
            clean = line.strip().translate(SYMBOLS).translate(MARKS)
            if not IPA.fullmatch(clean):
                return None
            patterns.add(tuple(SEGMENT.findall(clean)))
    if len(patterns) == 1:
        return next(iter(patterns))
    return None


def documented_sound(head, raw_set):
    """Only a complete, unambiguous published transcription is suitable for H01."""
    if WORD.fullmatch(head):
        return None if head in HETERONYMS else sounds(raw_set)
    if not (3 <= len(head) <= 29 and EXPRESSION.fullmatch(head)):
        return None
    tokens = head.split()
    if (any(part in HETERONYMS for part in tokens) or
            any(len(line.strip(" /[]").split()) != len(tokens)
                for raw in raw_set for line in re.split("[;,]", raw))):
        return None
    return sounds(raw_set)


def pronunciation_for(eds, cmu_dictionary=None):
    heads = {normalize(w["headword"]) for e in eds.values() for w in e["words"]}
    variants = defaultdict(set)
    for head, ipa in db.session.execute(text("SELECT headword, phonetic_us FROM deci_vocab_word "
                                            "WHERE phonetic_us IS NOT NULL")):
        n = normalize(head)
        if n in heads and isinstance(ipa, str) and ipa.strip():
            variants[n].add(ipa)
    official = {head: p for head, raw in variants.items() if (p := documented_sound(head, raw))}
    if cmu_dictionary:
        official.update(documented_american(cmu_dictionary, heads - official.keys(), HETERONYMS))
    return official


def dictionary_signature(path):
    if not path:
        return None
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


@lru_cache(maxsize=40000)
def distance(left, right):
    cells = list(range(len(right) + 1))
    for i, x in enumerate(left, 1):
        row = [i]
        for j, y in enumerate(right, 1):
            row.append(min(cells[j] + 1, row[-1] + 1, cells[j - 1] + (x != y)))
        cells = row
    return cells[-1]


def neighbors(target, candidates, phonetic, level):
    head = normalize(target["headword"])
    t = phonetic[head]
    results = []
    used = {t}
    for foil in candidates:
        label = normalize(foil["headword"])
        p = phonetic[label]
        if p == t or label == head or HOMOPHONES.get(label, label) == HOMOPHONES.get(head, head):
            continue
        if level == "medium" and p[0] != t[0]:
            continue
        if level == "high" and abs(len(t) - len(p)) > 1:
            continue
        d = distance(t, p)
        if level == "high" and (d > 2 or d == 2 and (min(len(t), len(p)) < 4 or
                                                     (p[0] != t[0] and p[-1] != t[-1]))):
            continue
        results.append((d, label, foil["id"], p, foil))
    unique = []
    for d, _, _, p, foil in sorted(results):
        if p not in used:
            used.add(p)
            unique.append((d, foil))
    return unique


def topic_option(key, tier, level, candidates, phone, local_heads, bank):
    ranked = []
    for target in candidates:
        if target["word_tier"] != tier:
            continue
        pool = bank.candidates(key, target, phone, local_heads)
        if not pool:
            continue
        options = neighbors(target, [*candidates, *(p[2] for p in pool.values())], phone, level)
        if len(options) < 2:
            continue
        selected = options[:min(3, len(options))]
        document = [bank.evidence(pool[n]) for _, foil in selected if (n := normalize(foil["headword"])) in pool]
        if document:
            ranked.append((len(document), sum(d for d, _ in selected[:2]), normalize(target["headword"]),
                           target["id"], target, selected, document))
    if ranked:
        *_, target, selected, document = min(ranked)
        return dict(book=key[0], unit=key[1], word=anchor(target),
                    foils=[anchor(foil) for _, foil in selected], topic_foils=document)
    return None


def spoken_foil(key, target, label, record):
    kind, _, meaning = record
    origin = (f"得词审校 · {target['headword']} 的同题材近音对照 · CMUdict 美式发音" if kind == "related"
              else f"本单元教材词 {target['headword']} 的{FINITE[kind]} · CMUdict 美式发音")
    display_meaning = meaning if kind == "related" else f"{meaning}（{FINITE[kind]}）"
    word = dict(id="h01-sound-" + s.digest([key, target["id"], label, kind])[:20],
                headword=label, gloss_zh=display_meaning, word_tier=target["word_tier"])
    support = dict(headword=label, gloss_zh=display_meaning, role="contrast", source=origin)
    return dict(word=word, support=support)


def form_contrast_option(key, candidates, phonetic, local_heads, documented):
    ranked = []
    for w in candidates:
        if w["word_tier"] != "stretch":
            continue
        options = {
            name: spoken_foil(key, w, name, record)
            for name, record in documented.get((key, w["id"]), {}).items() if name not in local_heads
        }
        if not options:
            continue
        reading = phonetic | {name: documented[key, w["id"]][name][1] for name in options}
        neighbors_ = neighbors(w, [*candidates, *(item["word"] for item in options.values())], reading, "high")
        # Keep the two closest usable choices, including an attested alternate form.
        chosen = neighbors_[:2]
        if len(chosen) == 2 and not any(normalize(other["headword"]) in options for _, other in chosen):
            chosen[1:] = [(d, other) for d, other in neighbors_[2:] if normalize(other["headword"]) in options][:1]
        support = [options[name] for _, option_ in chosen if (name := normalize(option_["headword"])) in options]
        if len(chosen) == 2 and support:
            ranked.append((sum(d for d, _ in chosen), -len(support), normalize(w["headword"]), w["id"], w, chosen, support))
    if ranked:
        *_, target, chosen, support = min(ranked)
        return dict(book=key[0], unit=key[1], word=anchor(target),
                    foils=[anchor(other) for _, other in chosen], spoken_foils=support)
    return None


def targets(eds, excluded, phonetic, books=None, documented=None, contrast_readings=None):
    rows = []
    bank = TopicFoilBank(eds, books, phonetic) if books else None
    for (book, unit), edition in sorted(eds.items()):
        coverage = selected_level_inventory(edition, excluded.get(s.digest([book, unit]), ()))
        candidates = [w for w in edition["words"] if normalize(w["headword"]) in phonetic]
        for level, tier in (("medium", "core"), ("high", "stretch")):
            if coverage["H01"][level]:
                continue
            ranked = []
            for target in candidates:
                if target["word_tier"] != tier:
                    continue
                options = neighbors(target, candidates, phonetic, level)
                if len(options) >= 2:
                    ranked.append((sum(d for d, _ in options[:2]), -min(len(options), 4),
                                   normalize(target["headword"]), target["id"], target, options))
            if ranked:
                _, _, _, _, target, options = min(ranked)
                rows.append(dict(book=book, unit=unit, word=anchor(target),
                                 foils=[anchor(foil) for _, foil in options[:4]]))
                continue
            reviewed = False
            if level == "high":
                for target in candidates:
                    rule = REVIEWED_NEAR_SOUNDS.get((book, unit, normalize(target["headword"])))
                    if not rule or target["word_tier"] != tier:
                        continue
                    source_key, head, gloss, source = rule
                    aux = next((w for w in eds.get(source_key, {}).get("words", ()) if
                                normalize(w["headword"]) == head and gloss in word_senses([w]).get(head, ())), None)
                    if not aux or head not in phonetic or head in word_senses(edition["words"]):
                        continue
                    options = neighbors(target, [*candidates, aux], phonetic, level)
                    foils = [anchor(foil) for _, foil in options[:4]]
                    if len(foils) >= 2 and anchor(aux) in foils:
                        rows.append(dict(book=book, unit=unit, word=anchor(target), foils=foils,
                                         support=dict(headword=head, gloss_zh=gloss, role="contrast", source=source)))
                        reviewed = True
                        break
            if not reviewed and bank:
                option_ = topic_option((book, unit), tier, level, candidates, phonetic,
                                       word_senses(edition["words"]), bank)
                if option_:
                    rows.append(option_)
                    continue
            if not reviewed and level == "high" and documented:
                if option_ := form_contrast_option((book, unit), candidates, contrast_readings or phonetic,
                                                    word_senses(edition["words"]), documented):
                    rows.append(option_)
    return rows


def jobs_for(rows):
    return [dict(id=key_for(head), text=head) for head in sorted({r["word"]["headword"] for r in rows})]


def material_sources(eds, cmu_dictionary):
    phonetic = pronunciation_for(eds, cmu_dictionary)
    if not cmu_dictionary:
        return phonetic, {}, phonetic
    _, sources = source_rows()
    documented, composed = documented_forms(eds, sources, cmu_dictionary)
    heads = {normalize(w["headword"]) for e in eds.values() for w in e["words"]}
    same_dictionary = documented_american(cmu_dictionary, heads, HETERONYMS)
    # In a documented variant comparison, compare the same US dictionary
    # across the base and its variants, not two different IPA conventions.
    return composed | phonetic, documented, phonetic | composed | same_dictionary


@click.command("deci-h01-depth-plan")
@click.argument("output", type=click.Path(dir_okay=False, path_type=Path))
@click.option("--cmu-dictionary", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@with_appcontext
def plan_h01_depth(output, cmu_dictionary):
    books, official = catalogue()
    eds = editions_for(official)
    disabled = disable_map()
    phones, documented, contrast_readings = material_sources(eds, cmu_dictionary)
    db.session.remove()
    rows = targets(eds, disabled, phones, books, documented, contrast_readings)
    plan = dict(format=VERSION, rows=rows, jobs=jobs_for(rows))
    if cmu_dictionary:
        plan["cmu_dictionary_sha256"] = dictionary_signature(cmu_dictionary)
    write_json(output, plan)
    click.echo(f"经音标核对的 H01 档位（辅助词注明教材来源）：{dict(Counter(row['word']['word_tier'] for row in rows))}")


def form_for(row, tracks):
    word, (first, second) = row["word"], tracks
    require(first != second, "两站需要两次独立录制的声音")
    _, difficulty = TIER_INFO[word["word_tier"]]
    sets = row["foils"][:2], row["foils"][-2:]
    stations = [rotate([option("target", word["headword"]),
                        *[option(f"foil-{i}", f["headword"]) for i, f in enumerate(foils)]],
                       [word["id"], stage]) for stage, foils in enumerate(sets)]
    prompt = ("两站分别听音，特别分辨相同首音之后的读音。" if difficulty == "normal"
              else "两站的录音各不相同。辨清辅音与元音，从近音教材词中选出听到的词。")
    topic = row.get("topic_foils", [])
    support = [row["support"]] if row.get("support") else [origin["support"] for origin in topic]
    if alternate := row.get("spoken_foils"):
        support = [origin["support"] for origin in alternate]
        prompt = "两站分别听录音。注意词尾和相近读音，选出实际听到的教材词。"
    material = [tracks, stations]
    if row.get("support"):
        material.append(row["support"])
    elif topic or alternate:
        material.append(support)
    form = make_form(word["id"], "H01", difficulty, VERSION + "-" + s.digest(material)[:16],
                     dict(prompt=prompt, stations=stations, media=dict(first=PUBLIC + first, second=PUBLIC + second)),
                     dict(stations=["target", "target"]),
                     f"两站的词都是「{word['headword']}」。教材义项：{word['gloss_zh']}。")
    if support:
        form["support_words"] = support
    return form


def check_foils(eds, key, row, books=None, documented=None):
    local = [row["word"], *row["foils"]]
    if support := row.get("support"):
        rule = REVIEWED_NEAR_SOUNDS.get((*key, normalize(row["word"]["headword"])))
        require(rule and row["word"]["word_tier"] == "stretch", "扩展近音词不在审校名单")
        source_key, head, gloss, source = rule
        require(support == dict(headword=head, gloss_zh=gloss, role="contrast", source=source),
                "扩展近音词缺少可定位的教材来源")
        external = [other for other in row["foils"] if normalize(other["headword"]) == head]
        require(len(external) == 1 and gloss in word_senses(external).get(head, ())
                and head not in word_senses(eds[key]["words"]), "扩展近音词与本单元或已核对义项冲突")
        assert_anchors(eds[source_key], external)
        local = [w for w in local if w != external[0]]
    if extra := row.get("topic_foils"):
        require(books and not row.get("support"), "近音辅助词必须采用一致的审校来源")
        external = verify_topic_foils(extra, key, row["word"], eds[key], books, eds)
        require(all(w in row["foils"] for w in external), "主题辅助词必须出现在近音选择中")
        local = [w for w in local if w not in external]
    if alternates := row.get("spoken_foils"):
        target = row["word"]
        require(documented and target["word_tier"] == "stretch" and not row.get("support")
                and not row.get("topic_foils") and 1 <= len(alternates) <= 2, "词形对比题必须有独立的发音出处")
        expected = documented.get((key, target["id"]), {})
        labels = [entry["word"]["headword"] for entry in alternates]
        heads = word_senses(eds[key]["words"])
        require(len(set(labels)) == len(labels) and all(label in expected and label not in heads for label in labels),
                "相近词形不属于经过核验的教材词变化，或与本单元词条重复")
        require(alternates == [spoken_foil(key, target, label, expected[label]) for label in labels]
                and all(entry["word"] in row["foils"] for entry in alternates),
                "词形对比的释义、发音出处或选项已变化")
        local = [w for w in local if w["headword"] not in labels]
    assert_anchors(eds[key], local)


@click.command("deci-h01-depth-release")
@click.argument("plan", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.argument("first", type=click.Path(exists=True, file_okay=False, path_type=Path))
@click.argument("second", type=click.Path(exists=True, file_okay=False, path_type=Path))
@click.option("--cmu-dictionary", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option("--report", type=click.Path(dir_okay=False, path_type=Path))
@click.option("--publish", is_flag=True)
@with_appcontext
def release_h01_depth(plan, first, second, cmu_dictionary, report, publish):
    try:
        data = read_json(plan)
        rows = data["rows"]
        require(data["format"] == VERSION and data["jobs"] == jobs_for(rows) and first.resolve() != second.resolve(),
                "录音与当前补题计划不一致")
        require(data.get("cmu_dictionary_sha256") == dictionary_signature(cmu_dictionary),
                "预检使用的发音词典版本已变化，请重新生成计划")
        books, official = catalogue()
        eds = editions_for(official)
        disabled = disable_map()
        phonetic, documented, contrast_readings = material_sources(eds, cmu_dictionary)
        db.session.remove()
        by_unit, pending = defaultdict(list), defaultdict(list)
        seen = set()
        for row in rows:
            key, word = (row["book"], row["unit"]), row["word"]
            level, _ = TIER_INFO[word["word_tier"]]
            require((key, level) not in seen and level in ("medium", "high"), "存在重复或不支持的档位")
            seen.add((key, level))
            check_foils(eds, key, row, books, documented)
            local_phones = (contrast_readings if row.get("spoken_foils") else phonetic) | {entry["word"]["headword"]:
                                      documented[key, word["id"]][entry["word"]["headword"]][1]
                                      for entry in row.get("spoken_foils", ())}
            valid = [anchor(f) for _, f in neighbors(word, row["foils"], local_phones, level)]
            require(row["foils"] == valid and 2 <= len(valid) <= 4, "干扰项与题面档位的音标约束不符")
            tracks = recording(first, word["headword"]), recording(second, word["headword"])
            f = form_for(row, tuple(url for url, _ in tracks))
            verify_support(f, normalize(word["headword"]), word_senses(eds[key]["words"]))
            store_media(tracks)
            by_unit[key].append((row, f))
        for (book, unit), bundle in by_unit.items():
            forms = [(row["word"]["id"], f) for row, f in bundle]
            if merge(eds[book, unit], forms, disabled.get(s.digest([book, unit]), ()), VERSION):
                pending[book].append((unit, bundle))
        if report:
            write_json(report, dict(format=VERSION, units=[
                dict(book_id=book, unit_id=unit, rows=[
                    dict(game="H01", level=TIER_INFO[row["word"]["word_tier"]][0], word=row["word"], form=f)
                    for row, f in bundle])
                for book, packages in sorted(pending.items()) for unit, bundle in packages]))
        if publish:
            db.session.rollback()
            for book, entries in sorted(pending.items()):
                s.lock(CATALOG)
                for unit, bundle in entries:
                    key = [book, unit]
                    edition = s.get("game_edition", key, owner=CATALOG)
                    for row, _ in bundle:
                        snapshot = {tuple(key): edition}
                        if row.get("support"):
                            source_key, *_ = REVIEWED_NEAR_SOUNDS[(*key, normalize(row["word"]["headword"]))]
                            snapshot[source_key] = s.get("game_edition", list(source_key), owner=CATALOG)
                        for foil in row.get("topic_foils", ()):
                            source_key = foil["book"], foil["unit"]
                            snapshot[source_key] = s.get("game_edition", list(source_key), owner=CATALOG)
                        check_foils(snapshot, tuple(key), row, books, documented)
                    forms = [(row["word"]["id"], f) for row, f in bundle]
                    if merge(edition, forms, s.get("game_disabled", key, [], owner=CATALOG), VERSION):
                        expected = [(w["id"], w["headword"], w["gloss_zh"]) for w in edition["words"]]
                        install_unit(edition, books[book]["stage"], expected)
                db.session.commit()
    except (ValueError, KeyError, OSError, TypeError, wave.Error) as exc:
        db.session.rollback()
        raise click.ClickException(str(exc)) from exc
    click.echo(f"{'已发布' if publish else '通过预检'} {sum(len(b) for e in pending.values() for _, b in e)} 个 H01 档位")
