"""Build and publish checked, source-backed textbook challenge editions in bulk."""

from collections import Counter, defaultdict
import json
from pathlib import Path
import re

import click
from flask.cli import with_appcontext
from sqlalchemy import bindparam, inspect, text

from ext import db
from . import store as s, textbooks
from .challenge_extensions import authored_extensions, word_senses
from .challenge_materials import collocations, derivations, sense_detection, text_record, writing
from .challenge_bank import DIFFICULTIES, GAMES, independent_form, normalize, require
from .challenge_release import CATALOG, install_unit, require_coverage, verify
from .training_levels import LEVEL_RULE, WORD_TIERS, word_levels

GENERATOR = "textbook-source-4"
VOICE = Path(__file__).parent / "static/assets/voice"
GLOSS_SEPARATOR = re.compile(r"[；;，,、\n]+")
CJK = re.compile(r"[\u3400-\u9fff]")
WORD_FORM = re.compile(r"[a-z]+(?:[ '-][a-z]+)*\Z")
ENGLISH = re.compile(r"[A-Za-z]+(?:['’\x2d][A-Za-z]+)*")
REVIEWED_STATES = {"glossary_only", "card_review"}


def decode(raw, default):
    return json.loads(raw) if isinstance(raw, str) else default if raw is None else raw


def gloss_parts(raw):
    if not isinstance(raw, str):
        return []
    result = []
    for part in GLOSS_SEPARATOR.split(raw):
        clean = normalize(
            re.sub(r"^\s*(?:adj|adv|prep|pron|interj|n|v|vt|vi)\.\s*", "", part, flags=re.I), chinese=True
        )
        if CJK.search(clean) and 1 <= len(clean) <= 80 and "\ufffd" not in clean and clean not in result:
            result.append(clean)
    return result


def matching_glosses(row, reference):
    parts = gloss_parts(row["gloss_zh"])
    if row["record_status"] in REVIEWED_STATES:
        return parts
    return [part for part in parts if part in reference]


def make_form(word_id, game, difficulty, variant, face, answer, feedback):
    return dict(
        id=f"{game.lower()}-{s.digest([word_id, game, difficulty, variant])[:24]}",
        game=game,
        difficulty=difficulty,
        variant_key=variant,
        face=face,
        answer=answer,
        feedback=feedback,
    )


def mask_for(word, difficulty):
    positions = [i for i, ch in enumerate(word) if ch.isalpha()]
    if len(positions) < 2:
        return None
    keep = {positions[0]} if difficulty == "normal" else set(positions[::2])
    if difficulty == "easy" and len(positions) == 2:
        keep = {positions[-1]}
    return "".join(ch if i in keep or not ch.isalpha() else "_" for i, ch in enumerate(word))


def fits(text, mask):
    return len(text) == len(mask) and all(a.isalpha() if b == "_" else a == b for a, b in zip(text, mask))


def spelling_forms(row, glosses):
    if not glosses or not row["allow_spelling"]:
        return []
    head = normalize(row["headword"])
    accepted = decode(row["accepted_spellings"], [])
    if not isinstance(accepted, list):
        return []
    variants = sorted({normalize(a) for a in accepted if isinstance(a, str) and WORD_FORM.fullmatch(normalize(a))})
    if head not in variants or sum(ch.isalpha() for ch in head) < 2:
        return []
    prompt = "根据词义填写教材词形：" + "；".join(glosses)
    if row.get("pos"):
        prompt += f"（{row['pos']}）"
    feedback = f"{row['headword']} 的词义是「{'；'.join(glosses)}」。"
    forms = []
    for difficulty in ("easy", "normal", "hard"):
        mask = None if difficulty == "hard" else mask_for(head, difficulty)
        face = dict(prompt=prompt)
        if mask is not None:
            face["mask"] = mask
        answers = variants if mask is None else [a for a in variants if fits(a, mask)]
        identity = mask if mask is not None else "unassisted"
        forms.append(make_form(row["entry_id"], "W01", difficulty, identity, face, dict(accepted=answers), feedback))
    return forms


def context_span(sentence, head):
    # Match a complete word or phrase, never a substring of another word.
    matches = list(re.finditer(r"(?<![\w'’-])" + re.escape(head) + r"(?![\w'’-])", sentence, re.I))
    if len(matches) != 1:
        return None
    m = matches[0]
    left, right = list(ENGLISH.finditer(sentence[: m.start()])), list(ENGLISH.finditer(sentence[m.end() :]))
    if len(right) >= 2:
        return m.start(), m.end(), m.end() + right[1].end(), True
    if len(left) >= 2:
        return left[-2].start(), m.start(), m.end(), False
    return None


def context_form(row, sentence, translation):
    """Restore two original chunks of an attested bilingual example."""
    if not isinstance(sentence, str) or not isinstance(translation, str):
        return None
    sentence = " ".join(sentence.strip().split())
    translation = " ".join(translation.strip().split())
    if not 12 <= len(sentence) <= 170 or not 4 <= len(translation) <= 180 or not CJK.search(translation):
        return None
    if re.search(r"[<>\[\]{}\ufffd]", sentence + translation):
        return None
    if re.search(r"^(?:英文|英语|中文)(?:例句|释义|编辑)", translation):
        return None
    if not 5 <= len(ENGLISH.findall(sentence)) <= 22:
        return None
    span = context_span(sentence, normalize(row["headword"]))
    if not span:
        return None
    start, split, end, target_first = span
    first, second = sentence[start:split].strip(), sentence[split:end].strip()
    context = second if target_first else first
    selected = list(ENGLISH.finditer(context))
    if len(selected) < 2:
        return None
    # The foil omits one word of the original adjoining chunk.
    foil = context[: selected[-1].start()].strip()
    if not foil or len({normalize(first), normalize(second), normalize(foil)}) != 3:
        return None
    ids = [dict(id="first", label=first), dict(id="second", label=second), dict(id="foil", label=foil)]
    rotate = int(s.digest(sentence)[0], 16) % 3
    ids = ids[rotate:] + ids[:rotate]
    clue = f"{sentence[:start]} [1] [2] {sentence[end:]}".strip()
    scene = dict(prompt=f"参考译文：{translation}\n{clue}", slots=["1", "2"], choices=ids)
    return make_form(
        row["entry_id"],
        "W04",
        "normal",
        s.digest(normalize(sentence))[:20],
        dict(prompt="按原词典或教材例句的结构补全英文。", scenes=[scene]),
        dict(scenes=[[{"1": "first", "2": "second"}]]),
        f"原句：{sentence}\n参考译文：{translation}",
    )


def related_sentence(translation, glosses):
    if not isinstance(translation, str):
        return False
    canonical = normalize(translation, chinese=True)
    return any(len(CJK.findall(gloss)) >= 2 and gloss in canonical for gloss in glosses)


def easier_context(row, form, sentence):
    scene = form["face"]["scenes"][0]
    by_id = {c["id"]: c for c in scene["choices"]}
    target = "first" if context_span(" ".join(sentence.split()), normalize(row["headword"]))[-1] else "second"
    context = "second" if target == "first" else "first"
    fixed_slot = "[1]" if target == "first" else "[2]"
    # Replace the placeholder in the English text, never matching any bracket in the translation.
    translation, prompt = scene["prompt"].split("\n", 1)
    prompt = translation + "\n" + prompt.replace(fixed_slot, by_id[target]["label"], 1)
    easy = dict(
        prompt=prompt,
        slots=["1" if context == "first" else "2"],
        choices=[c for c in scene["choices"] if c["id"] != target],
    )
    return make_form(
        row["entry_id"],
        "W04",
        "easy",
        form["variant_key"],
        dict(prompt="固定词块已填好，请补全相邻词块。", scenes=[easy]),
        dict(scenes=[[{easy["slots"][0]: context}]]),
        form["feedback"],
    )


def listening_forms(row, glosses, spelling):
    """Only use bundled recordings whose names exactly match the reviewed headword."""
    head = normalize(row["headword"])
    if not re.fullmatch(r"[a-z]+", head) or not (VOICE / (head + ".wav")).is_file():
        return []
    media = "/deci/static/assets/voice/" + head + ".wav"
    forms = []
    for difficulty, prompt in (
        ("easy", f"先看词形 {row['headword']}，听范音后跟读，再对比两段音频。"),
        ("normal", f"听范音并跟读，对照读音与词形 {row['headword']} 自检。"),
        ("hard", "不看词形。听范音后复述，再比较重音和末尾发音。"),
    ):
        forms.append(
            make_form(
                row["entry_id"],
                "S01",
                difficulty,
                "bundled-word-voice",
                dict(prompt=prompt, media=dict(sample=media)),
                {},
                "比较你的录音与范音。",
            )
        )
    accepted = next((f["answer"]["accepted"] for f in spelling if f["difficulty"] == "hard"), None)
    if accepted:
        prompts = (
            ("easy", "先看中文义项「" + "、".join(glosses) + f"」，听后写出 {len(head)} 个字母。"),
            ("normal", f"听读音，写出完整单词。教材词形有 {len(head)} 个字母。"),
            ("hard", "听读音，写出完整单词。"),
        )
        for difficulty, prompt in prompts:
            forms.append(
                make_form(
                    row["entry_id"],
                    "W02",
                    difficulty,
                    "bundled-word-voice",
                    dict(prompt=prompt, media=dict(prompt=media)),
                    dict(accepted=accepted),
                    f"录音词形是 {row['headword']}。",
                )
            )
    return forms


def make_word(row, references, source_examples, head_count, material=None, unit_heads=None):
    card = decode(row["card"], {})
    head = normalize(row["headword"])
    candidates = references.get(head, {})
    reference = set().union(*candidates.values()) if candidates else set()
    matched = matching_glosses(row, reference)
    forms = []
    if matched:
        cards = [dict(id="en", label=row["headword"]), dict(id="zh", label=matched[0])]
        for level in ("normal", "easy", "hard"):
            forms.append(
                make_form(
                    row["entry_id"],
                    "R01",
                    level,
                    "gloss-card",
                    dict(prompt="将英文与对应的教材词义配对。", cards=cards),
                    dict(pair=["en", "zh"]),
                    f"{row['headword']} 对应「{matched[0]}」。",
                )
            )
        if head_count == 1:
            forms.append(
                make_form(
                    row["entry_id"],
                    "R02",
                    "normal",
                    "meaning-recall",
                    dict(prompt=f"写出「{row['headword']}」的一个教材义项。"),
                    dict(accepted=matched + ["；".join(matched)] if len(matched) > 1 else matched),
                    "可接受的教材义项：" + "；".join(matched),
                )
            )
            sizes = " 或 ".join(map(str, sorted({len(x) for x in matched})))
            forms.append(
                make_form(
                    row["entry_id"],
                    "R02",
                    "easy",
                    "meaning-recall",
                    dict(prompt=f"写出「{row['headword']}」的一个教材义项。可参考常用释义的长度（{sizes} 个字符）。"),
                    forms[-1]["answer"],
                    forms[-1]["feedback"],
                )
            )
        spelling = spelling_forms(row, matched)
        forms.extend(spelling)
        forms.extend(listening_forms(row, matched, spelling))
        audited = {}
        editorial = card.get("examples", []) if isinstance(card, dict) else []
        examples = [
            (e.get("en"), e.get("zh")) for e in editorial if isinstance(e, dict) and e.get("origin") == "deyan_original"
        ]
        examples.extend(
            (en, zh)
            for slug in candidates
            if set(matched) & candidates[slug]
            for en, zh in source_examples.get(slug, ())
            if related_sentence(zh, matched)
        )
        contextual_spans = {}
        for en, zh in examples:
            form = context_form(row, en, zh)
            if form and form["variant_key"] not in audited:
                audited[form["variant_key"]] = form
                contextual_spans[form["variant_key"]] = en
                if len(audited) == 2:
                    break
        for ident, context in audited.items():
            forms.extend((context, easier_context(row, context, contextual_spans[ident])))
        if len(audited) == 2:
            a, b = audited.values()
            forms.append(
                make_form(
                    row["entry_id"],
                    "W04",
                    "hard",
                    "two-" + s.digest(list(audited))[:20],
                    dict(prompt="在两个不同语境里分别还原词块。", scenes=a["face"]["scenes"] + b["face"]["scenes"]),
                    dict(scenes=a["answer"]["scenes"] + b["answer"]["scenes"]),
                    a["feedback"] + "\n" + b["feedback"],
                )
            )
        if head_count == 1 and len(matched) == 1 and contextual_spans:
            ident, en = next(iter(contextual_spans.items()))
            # Keep the same audited meaning set rather than guessing a new sense from the example.
            forms.append(
                make_form(
                    row["entry_id"],
                    "R02",
                    "hard",
                    "context-" + ident,
                    dict(prompt=f"阅读例句，再写出「{row['headword']}」对应的教材义项。\n{en}"),
                    dict(accepted=matched),
                    "可接受的教材义项：" + "；".join(matched),
                )
            )
        verified_examples = []
        for en, zh in examples:
            pair = text_record(en, zh, 5, 22)
            if pair and context_span(pair[0], head) and related_sentence(pair[1], matched):
                if pair not in verified_examples:
                    verified_examples.append(pair)
                if len(verified_examples) == 3:
                    break
        extra = material or {}
        compatible = [slug for slug, senses in candidates.items() if set(matched) & senses]
        phrases = [pair for slug in compatible for pair in extra.get("phrases", {}).get(slug, [])]
        relatives = [record for slug in compatible for record in extra.get("cognates", {}).get(slug, [])]
        forms.extend(collocations(row, matched, phrases, make_form))
        forms.extend(writing(row, verified_examples, make_form))
        forms.extend(sense_detection(row, matched, verified_examples, make_form))
        forms.extend(derivations(row, matched, relatives, make_form))
        forms.extend(authored_extensions(row, matched, unit_heads or {}, make_form))
    return dict(id=row["entry_id"], headword=row["headword"], gloss_zh=row["gloss_zh"], forms=forms)


def source_rows():
    books = {b["id"]: b for stage in ("junior", "senior") for b in textbooks.books(stage)}
    if db.engine.dialect.name == "mysql":
        units = defaultdict(list)
        with textbooks.practice_database() as conn:
            for book in books:
                seen = set()
                for row in textbooks.course_words(conn, book, include_phrases=True):
                    if row["id"] in seen:
                        continue
                    seen.add(row["id"])
                    head = row["line"]
                    units[book, row["unit_id"]].append(dict(
                        entry_id=row["id"], book_id=book, unit_id=row["unit_id"],
                        headword=head, gloss_zh=row["clue"], pos=row["part"],
                        allow_spelling=bool(ENGLISH.fullmatch(head)), accepted_spellings=[],
                        card={}, record_status="glossary_only"))
        official = {(book, u["id"]) for book, meta in books.items() for u in meta["units"]}
        require(official == units.keys() and bool(official), "PDF 教材源为空或存在不完整目录")
        return books, dict(units)
    query = text("""
        SELECT e.entry_id,e.book_id,e.unit_id,e.headword,e.gloss_zh,e.pos,
               e.allow_spelling,e.accepted_spellings,e.card,e.record_status
        FROM deyan_vocab_entry e
        LEFT JOIN deyan_vocab_lesson l ON l.book_id=e.book_id AND l.unit_id=e.unit_id AND l.lesson_id=e.lesson_id
        WHERE e.is_active=1
        ORDER BY e.book_id,e.unit_id,l.lesson_no,e.lesson_id,e.lesson_entry_no,e.entry_no,e.entry_id
    """)
    units = defaultdict(list)
    for record in db.session.execute(query).mappings():
        if record["book_id"] in books:
            units[record["book_id"], record["unit_id"]].append(record)
    official = {(book, unit["id"]) for book, meta in books.items() for unit in meta["units"]}
    require(official <= units.keys() and bool(official), "教材源为空或存在不完整目录")
    return books, {k: v for k, v in units.items() if k in official}


def supplemental(units):
    wanted = {normalize(r["headword"]) for rows in units.values() for r in rows}
    references = defaultdict(lambda: defaultdict(set))
    schema = inspect(db.session.connection())
    if not all(schema.has_table(table) for table in ('deci_vocab_word', 'deci_vocab_translation', 'deci_vocab_sentence')):
        return references, defaultdict(list)
    for head, slug, gloss in db.session.execute(
        text("""
        SELECT w.headword,w.word_slug,t.gloss_zh FROM deci_vocab_word w
        JOIN deci_vocab_translation t ON t.word_slug=w.word_slug
        ORDER BY w.word_id,t.translation_id
    """)
    ):
        norm = normalize(head)
        if norm in wanted:
            references[norm][slug].update(gloss_parts(gloss))

    # Read examples only for reference senses confirmed against the textbook gloss.
    slugs = set()
    for entries in units.values():
        for row in entries:
            refs = references.get(normalize(row["headword"]), {})
            parts = set(gloss_parts(row["gloss_zh"]))
            slugs.update(slug for slug, glosses in refs.items() if parts & glosses)
    examples = defaultdict(list)
    keys = sorted(slugs)
    query = text("""
        SELECT word_slug,sentence_en,gloss_zh FROM deci_vocab_sentence
        WHERE word_slug IN :keys ORDER BY sentence_id
    """).bindparams(bindparam("keys", expanding=True))
    for offset in range(0, len(keys), 500):
        for slug, en, zh in db.session.execute(query, {"keys": keys[offset : offset + 500]}):
            examples[slug].append((en, zh))
    return references, examples


def extended_material(references, units):
    slugs = set()
    for rows in units.values():
        for row in rows:
            glosses = set(gloss_parts(row["gloss_zh"]))
            slugs.update(
                slug for slug, senses in references.get(normalize(row["headword"]), {}).items() if glosses & senses
            )
    keys = sorted(slugs)
    schema = inspect(db.engine)
    result = {}
    for name, table, fields, identifier in (
        ("phrases", "deci_vocab_phrase", "phrase_en,gloss_zh", "phrase_id"),
        ("cognates", "deci_vocab_cognate", "cognate_en,gloss_zh,part_of_speech", "cognate_id"),
    ):
        if not schema.has_table(table):
            continue
        by_slug = defaultdict(list)
        query = text(
            f"SELECT word_slug,{fields} FROM {table} WHERE word_slug IN :keys ORDER BY {identifier}"
        ).bindparams(bindparam("keys", expanding=True))
        for offset in range(0, len(keys), 500):
            for slug, *record in db.session.execute(query, {"keys": keys[offset : offset + 500]}):
                by_slug[slug].append(tuple(record))
        result[name] = by_slug
    return result


def compose(book, unit, rows, references, examples, repeats=None, authored=None, material=None):
    counts = Counter(normalize(r["headword"]) for r in rows)
    unit_heads = word_senses(rows)
    words = [make_word(r, references, examples, counts[normalize(r["headword"])], material, unit_heads) for r in rows]
    by_id = {w["id"]: w for w in words}
    for patch in authored or []:
        word = by_id[patch["id"]]
        if "word_tier" in patch:
            word["word_tier"] = patch["word_tier"]
        identities = {(f["game"], f["difficulty"], f["variant_key"]) for f in patch.get("forms", [])}
        word["forms"] = [f for f in word["forms"] if (f["game"], f["difficulty"], f["variant_key"]) not in identities]
        word["forms"].extend(patch.get("forms", []))
    tiers = word_levels(words, repeats=repeats)
    for word in words:
        word["word_tier"] = tiers[word["id"]]
    return dict(
        book_id=book,
        unit_id=unit,
        reviewed=True,
        level_rule=LEVEL_RULE,
        words=words,
        version=GENERATOR + "-" + s.digest(words)[:16],
    )


def coverage(pack, stage):
    game_count = Counter(f["game"] for w in pack["words"] for f in w["forms"])
    required = set("MFU" if stage == "senior" else "MF")
    mastered_available = 0
    for word in pack["words"]:
        variants = defaultdict(set)
        for form in word["forms"]:
            if independent_form(form):
                variants[GAMES[form["game"]].ability].add((form["game"], form["variant_key"]))
        mastered_available += all(len(variants[ability]) >= 2 for ability in required)
    total = len(pack["words"])
    game_tiers = {game: {tier: dict.fromkeys(DIFFICULTIES, 0) for tier in WORD_TIERS} for game in GAMES}
    for word in pack["words"]:
        for game, difficulty in {
            (f["game"], f["difficulty"])
            for f in word["forms"]
            if f.get("available", True) and not f.get("mastery_only")
        }:
            game_tiers[game][word["word_tier"]][difficulty] += 1
    return dict(
        total=total,
        forms=dict(game_count),
        available_mastery=mastered_available,
        reaches_threshold=total > 0 and 5 * mastered_available >= 4 * total,
        vocabulary=dict(Counter(w["word_tier"] for w in pack["words"])),
        coverage=game_tiers,
    )


def dump(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def merge_expansion(previous, candidate):
    """Add missing variants without overriding already reviewed forms or vocabulary assignments."""
    current = {word["id"]: word for word in previous["words"]}
    require(current.keys() == {word["id"] for word in candidate["words"]}, "扩充版本的教材词表已变更")
    newer = {k: v for k, v in candidate.items() if k != "words"}
    if "specialty_targets" in previous:
        newer["specialty_targets"] = previous["specialty_targets"]
    words = []
    for word in candidate["words"]:
        old = current[word["id"]]
        identity = lambda f: (f["game"], f["difficulty"], f["variant_key"])
        established = {identity(f) for f in old["forms"]}
        word = dict(word, word_tier=old.get("word_tier", word["word_tier"]))
        word["forms"] = old["forms"] + [f for f in word["forms"] if identity(f) not in established]
        words.append(word)
    if words == previous["words"] and newer.get("level_rule") == previous.get("level_rule"):
        return previous
    newer["words"] = words
    newer["version"] = GENERATOR + "-" + s.digest([words, newer.get("specialty_targets")])[:16]
    verify(newer)
    return newer


def editorial_patches(directory, units):
    result = {}
    if directory:
        for path in sorted(directory.glob("*.json")):
            row = json.loads(path.read_text(encoding="utf-8-sig"))
            key = row["book_id"], row["unit_id"]
            require(
                key in units and key not in result and row.get("reviewed") is True, f"审校题包范围无效：{path.name}"
            )
            known = {entry["entry_id"] for entry in units[key]}
            ids = [w["id"] for w in row["words"]]
            require(set(ids) <= known and len(set(ids)) == len(ids), f"审校题包词条无效：{path.name}")
            result[key] = row["words"]
    return result


@click.command("deci-build-textbook-challenges")
@click.argument("output", type=click.Path(file_okay=False, path_type=Path))
@click.option(
    "--authored", type=click.Path(exists=True, file_okay=False, path_type=Path), help="可选的逐单元审校题包补充目录"
)
@with_appcontext
def build(output, authored):
    """Build a reviewable batch without writing to MySQL."""
    books, units = source_rows()
    references, examples = supplemental(units)
    material = extended_material(references, units)
    try:
        patches = editorial_patches(authored, units)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise click.ClickException(str(exc)) from exc
    repeats = Counter(head for rows in units.values() for head in {normalize(row["headword"]) for row in rows})
    output.mkdir(parents=True, exist_ok=True)
    require(not (output / "inventory.json").exists(), "预览目录已包含题包，请指定新目录")
    inventory = []
    for (book, unit), rows in units.items():
        pack = compose(book, unit, rows, references, examples, repeats, patches.get((book, unit)), material)
        stats = coverage(pack, books[book]["stage"])
        filename = None
        if stats["forms"]:
            verify(pack)
            filename = s.digest([book, unit])[:20] + ".json"
            dump(output / filename, pack)
        inventory.append(dict(book_id=book, unit_id=unit, file=filename, digest=s.digest(pack), **stats))
    dump(output / "inventory.json", dict(generator=GENERATOR, units=inventory))
    click.echo(
        f"盘点 {len(books)} 册 {len(inventory)} 个单元，生成 {sum(bool(i['file']) for i in inventory)} 个有效题包。"
    )


@click.command("deci-publish-textbook-challenges")
@click.argument("directory", type=click.Path(exists=True, file_okay=False, path_type=Path))
@click.option("--upgrade-generated", is_flag=True, help="向历史自动版补充缺少的题面，保留原题和手工发布版本。")
@click.option("--require-playable", is_flag=True, help="要求每个单元的 24 款玩法均至少有一个可玩的档位。")
@click.option("--require-full", is_flag=True, help="发布前校验每个单元的 24 款玩法均有与词汇档匹配的低、中、高题。")
@with_appcontext
def release(directory, upgrade_generated, require_playable, require_full):
    """Publish the checked batch into missing units without overwriting existing releases."""
    try:
        inventory = json.loads((directory / "inventory.json").read_text(encoding="utf-8"))
        require(inventory["generator"] == GENERATOR, "题包生成版本不匹配")
        books, units = source_rows()
        expected_keys = set(units)
        prepared = {}
        for row in inventory["units"]:
            key = (row["book_id"], row["unit_id"])
            require(key in expected_keys and key not in prepared, "单元清单与源教材不符")
            if not row["file"]:
                prepared[key] = None
                continue
            filename = s.digest(list(key))[:20] + ".json"
            require(filename == row["file"], "题包文件名不匹配")
            pack = json.loads((directory / filename).read_text(encoding="utf-8"))
            require(s.digest(pack) == row["digest"] and (pack["book_id"], pack["unit_id"]) == key, "题包校验失败")
            verify(pack)
            require(
                [(w["id"], w["headword"], w["gloss_zh"]) for w in pack["words"]]
                == [(w["entry_id"], w["headword"], w["gloss_zh"]) for w in units[key]],
                "源教材词表已改动",
            )
            prepared[key] = pack
        require(set(prepared) == expected_keys, "单元清单不完整")
        strict = require_full or require_playable
        published, upgraded, skipped, missing = 0, 0, 0, 0
        # End the read snapshot so publication sees any new editions under the catalog lock.
        db.session.rollback()
        for book, meta in books.items():
            s.lock(CATALOG)
            for unit in meta["units"]:
                key = book, unit["id"]
                previous = s.get("game_edition", list(key), owner=CATALOG)
                replace = (
                    previous
                    and upgrade_generated
                    and prepared[key]
                    and previous["version"].startswith(
                        ("textbook-source-1-", "textbook-source-2-", "textbook-source-3-")
                    )
                )
                upgraded_pack = merge_expansion(previous, prepared[key]) if replace else prepared[key]
                replace = bool(replace and upgraded_pack != previous)
                if strict:
                    disabled = s.get("game_disabled", list(key), [], owner=CATALOG)
                    effective = previous if previous and not replace else upgraded_pack
                    require_coverage(*key, effective, disabled, full=require_full)
                if previous and not replace:
                    skipped += 1
                elif prepared[key]:
                    expected = [(r["entry_id"], r["headword"], r["gloss_zh"]) for r in units[key]]
                    install_unit(upgraded_pack, meta["stage"], expected)
                    upgraded += bool(replace)
                    published += not replace
                else:
                    missing += 1
            if not strict:
                db.session.commit()
        if strict:
            db.session.commit()
        click.echo(
            f"发布 {published} 个单元，升级 {upgraded} 个自动生成版本，保留 {skipped} 个已发布单元，{missing} 个素材不足。"
        )
    except (OSError, ValueError, KeyError, TypeError, IndexError) as exc:
        db.session.rollback()
        raise click.ClickException(str(exc)) from exc
