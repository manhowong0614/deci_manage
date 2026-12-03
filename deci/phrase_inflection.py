"""Reviewed inflections of the verb inside an intact textbook expression."""

from collections import Counter, defaultdict
from pathlib import Path
import re

import click
from flask.cli import with_appcontext
from sqlalchemy.exc import OperationalError

from ext import db
from . import store as s
from .audio_level_depth import disable_map, merge
from .challenge_bank import normalize, require
from .challenge_extensions import has_term, sense_matches
from .challenge_inflections import FORMS, inflections, is_verb
from .challenge_materials import option, rotate
from .challenge_release import selected_level_inventory
from .challenge_textbooks import ENGLISH, gloss_parts, make_form, source_rows
from .h04_audio import write_json
from .lexical_level_depth import DATA, publish_packages, read_lexeme
from .reviewed_form_depth import rows
from .seven_games import anchor, catalogue, editions_for
from .training_levels import TRAINING_LEVELS

VERSION = "textbook-phrasal-inflection-1"
SPAN = re.compile(r"([^{}]*)\{([^{}]+)\}([^{}]*)")
PHRASE = re.compile(r"[a-z]+(?: [a-z]+){1,4}\Z")
SINGLE = re.compile(r"[a-z]{3,22}\Z")
ATTESTED_EXCEPTIONS = {
    "be": {"is": "third", "was": "past", "were": "past", "been": "past", "being": "ing"},
    "set": {"sets": "third", "setting": "ing"},
    "cut": {"cuts": "third", "cutting": "ing"},
    "deal": {"deals": "third", "dealing": "ing", "dealt": "past"},
    "put": {"puts": "third", "putting": "ing"},
    "mean": {"means": "third", "meant": "past", "meaning": "ing"},
    "hold": {"holds": "third", "held": "past", "holding": "ing"},
    "hang": {"hangs": "third", "hung": "past", "hanging": "ing"},
    "pay": {"pays": "third", "paid": "past", "paying": "ing"},
}


def phrase_variants(head):
    verb, _, tail = head.partition(" ")
    # Invariant past forms cannot show a spelling change and are intentionally omitted.
    return {f"{v} {tail}": kind for v, kind in ATTESTED_EXCEPTIONS.get(verb, inflections(verb)).items()}


def combine_examples(path=DATA / "level-reviewed-phrasal-verbs.tsv"):
    recs = defaultdict(list)
    for lexical, marked, zh in rows(path, 3):
        item = read_lexeme(lexical)
        span = SPAN.fullmatch(marked)
        require(span and PHRASE.fullmatch(item.head), f"{item.head} 不是已审校的短语动词")
        before, inflected, after = span.groups()
        form = normalize(inflected)
        sentence = before + inflected + after
        require(form in phrase_variants(item.head) and not has_term(sentence, item.head)
                and not has_term(before + " " + after, form),
                f"{item.head} 的词形变化与例句不符")
        recs[item.head].append((item, before, inflected, after, zh))
    return recs


def nearby_labels(before, after, actual):
    groups = []
    for side in (before, after):
        words = [t.group() for t in ENGLISH.finditer(side)]
        if len(words) >= 2:
            start = max(0, len(words) - 3) if side == before else 0
            label = " ".join(words[start:start + 3])
            if not has_term(label, normalize(actual)):
                groups.append(label)
    return groups


def base_foils(word, sentence, official, example_heads):
    head = normalize(word["headword"])
    values = {}
    for row in official:
        other = normalize(row["headword"])
        if other == head or has_term(sentence, other):
            continue
        if PHRASE.fullmatch(other) and (other in example_heads or is_verb(row)):
            alternatives = phrase_variants(other)
        elif SINGLE.fullmatch(other) and is_verb(row):
            alternatives = inflections(other)
        else:
            continue
        if not any(has_term(sentence, variant) for variant in alternatives):
            values.setdefault(other, row["headword"])
    ordered = sorted(values, key=lambda k: (not PHRASE.fullmatch(k), abs(len(k) - len(head)), k))
    return [values[k] for k in ordered[:2]]


def forms_for(word, example, level, game, official, example_heads):
    item, before, changed, after, translation = example
    parts = gloss_parts(word["gloss_zh"])
    confirmed = [g for g in parts if sense_matches((g,), item.senses)]
    if not confirmed:
        return None
    sentence = before + changed + after
    _, _, difficulty = TRAINING_LEVELS[level]
    if game == "R02":
        face = dict(prompt=f"读例句，写出「{word['headword']}」在这句话里的中文意思。\n{sentence}")
        answer = dict(accepted=confirmed)
        feedback = f"审校例句的译文：{translation}\n这里表示「{confirmed[0]}」。"
    else:
        positions = nearby_labels(before, after, changed)
        foils = base_foils(word, sentence, official, example_heads)
        if len(set(positions)) != 2 or len(foils) != 2:
            return None
        answers = dict(position="changed", lemma="base")
        foils_pos = [option(f"other{i}", p) for i, p in enumerate(positions)]
        foils_lemma = [option(f"foill{i}", w) for i, w in enumerate(foils)]
        fields = dict(position=rotate([option("changed", changed), *foils_pos], sentence),
                      lemma=rotate([option("base", word["headword"]), *foils_lemma], word["id"]))
        kind = phrase_variants(item.head)[normalize(changed)]
        if level == "high":
            fields["form"] = rotate([option(k, label) for k, label in FORMS.items()], [sentence, word["id"]])
            answers["form"] = kind
        context = before + f"【{changed}】" + after if level == "low" else sentence
        instructions = {
            "low": "看例句中标出的短语，选出它的完整原形。只还原动词，保留短语其余成分。",
            "medium": "在句中找到变形的教材短语，选出它的完整原形。",
            "high": "独立找出变形短语，分别选出完整原形和首个动词发生的变化。",
        }
        face = dict(prompt=instructions[level], context=context, fields=fields)
        answer = dict(combinations=[answers])
        feedback = f"「{changed}」来自「{word['headword']}」，本句动词是{FORMS[kind]}。\n审校例句译文：{translation}"
    return make_form(word["id"], game, difficulty, VERSION + "-" + s.digest([face, answer])[:18], face, answer, feedback)


@click.command("deci-release-phrasal-levels")
@click.argument("report", type=click.Path(dir_okay=False, path_type=Path))
@click.option("--publish", is_flag=True)
@with_appcontext
def release_phrasal_levels(report, publish):
    try:
        books, keys = catalogue()
        eds, disabled = editions_for(keys), disable_map()
        _, source = source_rows()
        db.session.remove()
        examples = combine_examples()
        grouped, preview, totals = defaultdict(list), [], Counter()
        for (book, unit), edition in sorted(eds.items()):
            blocked = set(disabled.get(s.digest([book, unit]), ()))
            coverage = selected_level_inventory(edition, blocked)
            additions = []
            for level, (_, tier, _) in TRAINING_LEVELS.items():
                for game in ("R04", "R02"):
                    if coverage[game][level] or game == "R02" and level != "high":
                        continue
                    chosen = set()
                    for word in edition["words"]:
                        head = normalize(word["headword"])
                        if word["word_tier"] != tier or head in chosen:
                            continue
                        for example in examples.get(head, ()):
                            new = forms_for(word, example, level, game, source[book, unit], examples)
                            if new and new["id"] not in blocked:
                                additions.append((anchor(word), new, level))
                                chosen.add(head)
                                break
                        if len(chosen) == 2:
                            break
            if additions and merge(edition, [(w["id"], f) for w, f, _ in additions], blocked, VERSION):
                grouped[book].append((unit, additions))
                totals.update({(f["game"], level) for _, f, level in additions})
                preview.append(dict(book_id=book, unit_id=unit, rows=[
                    dict(game=f["game"], level=level, word=w, form=f) for w, f, level in additions]))
        write_json(report, dict(format=VERSION, units=preview))
        if publish:
            publish_packages(books, grouped, VERSION)
    except OperationalError as exc:
        db.session.invalidate()
        raise click.ClickException("MySQL 读取或提交未完成，请核对覆盖后重跑。") from exc
    except (KeyError, TypeError, ValueError, OSError) as exc:
        db.session.rollback()
        raise click.ClickException(str(exc)) from exc
    click.echo(f"{'已发布' if publish else '预检通过'} {sum(totals.values())} 个档位 {dict(totals)}")
