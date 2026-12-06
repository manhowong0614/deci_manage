"""R04 word-form tracking for explicitly evidenced plurals and comparisons."""

from collections import defaultdict
from pathlib import Path
import re

import click
from flask.cli import with_appcontext

from ext import db
from . import store as s
from .audio_level_depth import disable_map
from .challenge_bank import normalize, require
from .challenge_extensions import has_term, sense_matches
from .challenge_materials import option, rotate, text_record
from .challenge_release import selected_level_inventory
from .challenge_textbooks import ENGLISH, gloss_parts, make_form, related_sentence, source_rows, supplemental
from .h04_audio import write_json
from .lexical_level_depth import DATA, read_lexeme
from .reviewed_form_depth import rows
from .seven_games import anchor, catalogue, editions_for
from .training_levels import TRAINING_LEVELS

VERSION = "textbook-morphology-depth-1"
SINGLE = re.compile(r"[a-z]{2,24}\Z")
NOMINAL = re.compile(r"[a-z]+(?:[ -][a-z]+){0,3}\Z")
QUANTITY = re.compile(r"\b(?:two|three|four|five|six|several|both|many|these|those)\s*$", re.I)
IRREGULAR = {"child": "children", "person": "people", "man": "men", "woman": "women", "tooth": "teeth",
             "foot": "feet", "mouse": "mice", "life": "lives", "leaf": "leaves", "knife": "knives",
             "quiz": "quizzes", "hero": "heroes", "potato": "potatoes", "tomato": "tomatoes",
             "monarch": "monarchs"}
COMPARATIVES = {"short": "shorter", "bright": "brighter", "small": "smaller", "strong": "stronger",
                "large": "larger", "fast": "faster", "long": "longer", "deep": "deeper", "wide": "wider",
                "thin": "thinner", "hot": "hotter", "cold": "colder"}
LABELS = {"plural": "名词复数", "possessive": "名词所有格", "past": "动词过去式",
          "comparative": "形容词比较级", "superlative": "形容词最高级", "plain": "形容词原级"}


def plural(head):
    if head in IRREGULAR:
        return IRREGULAR[head]
    if head.endswith("y") and head[-2:-1] not in "aeiou":
        return head[:-1] + "ies"
    if head.endswith(("s", "x", "ch", "sh", "z")):
        return head + "es"
    return head + "s"


def has_pos(row, part):
    pattern = r"(?<![a-z])(?:n|noun)\.?(?![a-z])" if part == "n" else r"(?<![a-z])(?:adj|adjective)\.?(?![a-z])"
    return bool(re.search(pattern, row.get("pos") or "", re.I))


def marked_form(head, kind, spelling, sentence):
    spans = list(re.finditer(r"(?<![\w'’-])" + re.escape(spelling) + r"(?![\w'’-])", sentence, re.I))
    if len(spans) != 1 or has_term(sentence, head):
        return None
    span = spans[0]
    if kind == "plural":
        if spelling != plural(head) or not QUANTITY.search(sentence[:span.start()]):
            return None
    elif kind == "comparative":
        if spelling != COMPARATIVES.get(head) or not sentence[span.end():].lstrip().lower().startswith("than "):
            return None
    else:
        return None
    return span


def reviewed():
    bank = defaultdict(list)
    for lexical, kind, spelling, en, zh in rows(DATA / "level-word-form-contexts.tsv", 5):
        entry = read_lexeme(lexical)
        require(NOMINAL.fullmatch(entry.head) and NOMINAL.fullmatch(spelling)
                and text_record(en, zh, 5, 22) and marked_form(entry.head, kind, spelling, en),
                f"{entry.head} 的词形或证据语境未通过核验")
        bank[entry.head].append((entry.senses, kind, spelling, en, zh))
    return bank


def question(row, level, kind, spelling, en, zh, source, original):
    head = normalize(row["headword"])
    span = marked_form(head, kind, spelling, en)
    if not span:
        return None
    others = {normalize(t.group()): t.group() for t in ENGLISH.finditer(en)
              if not span.start() <= t.start() < span.end() and len(t.group()) >= 3}
    part = "n" if kind == "plural" else "a"
    foils = {}
    for other in original:
        entry = normalize(other["headword"])
        if entry == spelling and other["entry_id"] != row["entry_id"]:
            return None
        if SINGLE.fullmatch(entry) and entry not in (head, spelling) and has_pos(other, part):
            if not has_term(en, entry) and (part != "n" or plural(entry) != spelling):
                foils[entry] = other["headword"]
    if len(others) < 2 or len(foils) < 2:
        return None
    near = sorted(foils, key=lambda x: (x[0] != head[0], abs(len(x) - len(head)), x))[:2]
    difficulty = TRAINING_LEVELS[level][2]
    context = en[:span.start()] + "【" + span.group() + "】" + en[span.end():] if level == "low" else en
    noun = kind == "plural"
    names = "名词" if noun else "形容词"
    instructions = (
        f"看标出的{names}，选出它的教材原形。"
        if level == "low" else f"读例句，找出发生词形变化的{names}，再选它的教材原形。"
    )
    if level == "high":
        instructions = f"找出发生词形变化的{names}，选出教材原形和变化类型。"
    fields = dict(position=rotate([option("target", span.group()), *[
        option(f"p{i}", value) for i, value in enumerate(list(others.values())[:2])]], en),
        lemma=rotate([option("lemma", row["headword"]), *[
            option(f"l{i}", foils[x]) for i, x in enumerate(near)]], [en, level]))
    answer = dict(position="target", lemma="lemma")
    if level == "high":
        categories = ("plural", "possessive", "past") if noun else ("comparative", "superlative", "plain")
        fields["form"] = rotate([option(key, LABELS[key]) for key in categories], en)
        answer["form"] = kind
    face = dict(prompt=instructions, context=context, fields=fields)
    return make_form(row["entry_id"], "R04", difficulty, VERSION + "-" + s.digest([face, answer, zh])[:18],
                     face, dict(combinations=[answer]),
                     f"「{span.group()}」是「{row['headword']}」的{LABELS[kind]}。\n{source}译文：{zh}")


def examples_for(row, bank, refs, examples):
    head = normalize(row["headword"])
    formal = set(gloss_parts(row["gloss_zh"]))
    for senses, kind, spelling, en, zh in bank.get(head, ()):
        reviewed_nominal = kind == "plural" and " " in head and not (row.get("pos") or "").strip()
        if (has_pos(row, "n" if kind == "plural" else "a") or reviewed_nominal) and sense_matches(formal, senses):
            yield kind, spelling, en, zh, "审校编写例句"
    if not SINGLE.fullmatch(head) or not has_pos(row, "n"):
        return
    for slug, zh_senses in refs.get(head, {}).items():
        confirmed = formal & zh_senses
        if not confirmed:
            continue
        for en, zh in examples.get(slug, ()):
            pair = text_record(en, zh, 5, 22)
            if (pair and pair[0][0].isupper() and pair[0].endswith((".", "!", "?")) and "(" not in pair[0]
                    and len(re.findall(r"[a-zA-Z]", pair[0])) >= 12 and related_sentence(pair[1], confirmed)):
                yield "plural", plural(head), *pair, "教材配套词典原句"


@click.command("deci-plan-morphology-levels")
@click.argument("report", type=click.Path(dir_okay=False, path_type=Path))
@with_appcontext
def plan_morphology(report):
    """Build R04 forms only for missing cells and immutable current textbook anchors."""
    try:
        _, keys = catalogue()
        editions, disabled = editions_for(keys), disable_map()
        _, original = source_rows()
        needed = {}
        for key, edition in editions.items():
            blocked = set(disabled.get(s.digest(list(key)), ()))
            coverage = selected_level_inventory(edition, blocked)["R04"]
            if levels := [level for level in TRAINING_LEVELS if not coverage[level]]:
                needed[key] = levels, blocked
        refs, examples = supplemental({key: original[key] for key in needed})
        db.session.remove()
        bank, units, count = reviewed(), [], 0
        for key, (levels, blocked) in sorted(needed.items()):
            source = {x["entry_id"]: x for x in original[key]}
            added = []
            for level in levels:
                for word in editions[key]["words"]:
                    if word["word_tier"] != TRAINING_LEVELS[level][1]:
                        continue
                    row = source[word["id"]]
                    for kind, spelling, en, zh, origin in examples_for(row, bank, refs, examples):
                        form = question(row, level, kind, spelling, en, zh, origin, original[key])
                        if form and form["id"] not in blocked:
                            added.append(dict(word=anchor(word), form=form, game="R04", level=level))
                            break
                    else:
                        continue
                    break
            if added:
                units.append(dict(book_id=key[0], unit_id=key[1], rows=added))
                count += len(added)
        write_json(report, dict(format=VERSION, units=units))
    except (KeyError, OSError, TypeError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(f"通过词性、教材义项和词形语境预检 {count} 个 R04 档位")
