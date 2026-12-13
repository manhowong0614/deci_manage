"""Use recorded cognate edges and bilingual sense alignment to fill genuine R08 variants."""

from collections import Counter, defaultdict
from itertools import islice
from pathlib import Path
import re

import click
from flask.cli import with_appcontext
from sqlalchemy import bindparam, inspect, text
from sqlalchemy.exc import OperationalError

from ext import db
from . import store as s
from .audio_level_depth import disable_map, merge
from .challenge_bank import normalize
from .challenge_extensions import sense_matches, verify_support, word_senses
from .challenge_release import selected_level_inventory
from .challenge_textbooks import gloss_parts
from .h04_audio import write_json
from .lexical_level_depth import Lexeme, publish_packages
from .reviewed_form_depth import affix_fits, form_family
from .seven_games import anchor, catalogue, editions_for
from .training_levels import TRAINING_LEVELS
from .wordnet_lexical import coarse_pos

VERSION = "textbook-cognate-depth-1"
ORIGIN = "得词已入库双语词典·同根词、词性及义项"
WORD = re.compile(r"[a-z]{3,22}\Z")
CHINESE = re.compile(r"[\u3400-\u9fff]{2,}\Z")
# Each listed ending requires an explicit cognate relation, two POS records and
# a shared bilingual root. Similar English spelling alone never makes a form.
RULES = {
    ("a", "r"): (("adverb", "-ly"), ("adverb", "-ally")),
    ("a", "n"): (("status", "-ness"), ("status", "-ity")),
    ("v", "n"): (("event", "-ment"), ("event", "-ation"), ("event", "-ion"), ("event", "-tion"),
                  ("event", "-ance"), ("event", "-ence"), ("person", "-er"), ("person", "-or")),
    ("v", "a"): (("adjective", "-able"), ("adjective", "-ible"), ("adjective", "-ive")),
    ("n", "a"): (("adjective", "-al"), ("adjective", "-ic"), ("adjective", "-ive")),
}
CLOSURES = {
    "a": ("的",),
    "r": ("地",),
    "v": (),
    "event": ("的过程", "的行为", "的结果", "过程", "行为", "结果", "作用"),
    "status": ("的状态", "的程度", "状态", "程度", "性"),
    "person": ("的人", "者", "人员", "员", "师", "家"),
    "n": (),
}


def shared_root(first, second, first_part, second_part, role):
    def variants(value, suffixes):
        value = normalize(value, chinese=True)
        result = {value}
        if value.startswith(("可", "能")) and len(value) > 2:
            result.add(value[1:])
        result.update(candidate[:-len(tail)] for candidate in tuple(result) for tail in suffixes
                      if candidate.endswith(tail) and len(candidate) - len(tail) >= 2)
        return {v for v in result if CHINESE.fullmatch(v) and v not in {"行为", "过程", "状态", "作用", "东西"}}
    a = variants(first, CLOSURES[first_part])
    b = variants(second, CLOSURES.get(role, CLOSURES[second_part]))
    return bool(a & b)


def affix_matches(base, child, suffix):
    if affix_fits(base, child, suffix):
        return True
    return ((suffix == "-ness" and base.endswith("y") and child == base[:-1] + "iness")
            or (suffix == "-ity" and base.endswith("ble") and child == base[:-2] + "ility"))


def relation(base, positive, b_pos, child, other, c_pos):
    if not (WORD.fullmatch(base) and WORD.fullmatch(child)) or base == child:
        return ()
    return [(Lexeme(base, positive), Lexeme(child, other), suffix, role)
            for role, suffix in RULES.get((b_pos, c_pos), ())
            if affix_matches(base, child, suffix) and shared_root(positive, other, b_pos, c_pos, role)]


def batches(values, length=550):
    iterator = iter(sorted(values))
    while wrap := tuple(islice(iterator, length)):
        yield wrap


def dictionary_records(heads):
    links = defaultdict(set)
    result = defaultdict(set)
    connector = """SELECT w.headword, c.cognate_en, c.gloss_zh, c.part_of_speech
                      FROM deci_vocab_cognate c JOIN deci_vocab_word w ON w.word_slug = c.word_slug
                      WHERE {by} IN :values"""
    translation = text("""SELECT w.headword, t.gloss_zh, t.part_of_speech
                          FROM deci_vocab_translation t JOIN deci_vocab_word w ON w.word_slug = t.word_slug
                          WHERE w.headword IN :values""").bindparams(bindparam("values", expanding=True))
    with db.engine.connect() as cx:
        schema = inspect(cx)
        if not all(schema.has_table(table) for table in ('deci_vocab_word', 'deci_vocab_translation', 'deci_vocab_cognate')):
            return links, result
        for by in ("w.headword", "c.cognate_en"):
            q = text(connector.format(by=by)).bindparams(bindparam("values", expanding=True))
            for portion in batches(heads):
                for head_, child_, gloss_, part_ in cx.execute(q, dict(values=portion)):
                    if not isinstance(head_, str) or not isinstance(child_, str):
                        continue
                    base, child = normalize(head_), normalize(child_)
                    part = coarse_pos(part_)
                    if part and WORD.fullmatch(base) and WORD.fullmatch(child) and base != child:
                        for zh in gloss_parts(gloss_):
                            links[base].add((child, zh, part))
        for portion in batches(links):
            for base_, gloss_, part_ in cx.execute(translation, dict(values=portion)):
                if not isinstance(base_, str):
                    continue
                base, part = normalize(base_), coarse_pos(part_)
                if part and base in links:
                    for zh in gloss_parts(gloss_):
                        result[base].add((zh, part))
    return links, result


def all_families(heads, links, references):
    ranked = defaultdict(set)
    for base, children in links.items():
        for gloss, part in references.get(base, ()):
            for child, child_gloss, child_pos in children:
                for formed in relation(base, gloss, part, child, child_gloss, child_pos):
                    if base in heads:
                        ranked[base].add(formed)
                    if child in heads:
                        ranked[child].add(formed)
    return {head: sorted(options, key=lambda row: (row[0].head, row[1].head, row[2], row[0].senses, row[1].senses))
            for head, options in ranked.items()}


def candidates(content, game_levels, family, disabled):
    unit_words = word_senses(content["words"])
    found = []
    for level, (_, band, _) in TRAINING_LEVELS.items():
        if game_levels[level]:
            continue
        seen = set()
        for word in content["words"]:
            head = normalize(word["headword"])
            if word["word_tier"] != band or head in seen:
                continue
            notes = [note for note in family.get(head, ()) if any(lex.head == head and
                     sense_matches(gloss_parts(word["gloss_zh"]), lex.senses) for lex in note[:2])]
            # Do not let two alternative answers compete for a polysemous identical option:
            # a single displayed pair explicitly identifies the intended word family.
            for note in notes:
                f = form_family(word, note, level, unit_words, dictionary_source=ORIGIN)
                if f["id"] not in disabled:
                    verify_support(f, head, unit_words)
                    found.append((anchor(word), f, level))
                    seen.add(head)
                    break
            if len(seen) >= 2:
                break
    return found


@click.command("deci-release-cognate-levels")
@click.argument("report", type=click.Path(dir_okay=False, path_type=Path))
@click.option("--publish", is_flag=True)
@with_appcontext
def release_cognate_levels(report, publish):
    try:
        books, keys = catalogue()
        editions, disabled = editions_for(keys), disable_map()
        db.session.remove()
        targets, heads = {}, set()
        for key, edition in editions.items():
            blocked = set(disabled.get(s.digest(list(key)), ()))
            levels = selected_level_inventory(edition, blocked)["R08"]
            bands = {TRAINING_LEVELS[k][1] for k, n in levels.items() if not n}
            if bands:
                heads.update(normalize(w["headword"]) for w in edition["words"] if w["word_tier"] in bands and
                             WORD.fullmatch(normalize(w["headword"])))
                targets[key] = levels, blocked
        links, refs = dictionary_records(heads)
        family = all_families(heads, links, refs)
        grouped, preview, counts = defaultdict(list), [], Counter()
        for (book, unit), (levels, blocked) in sorted(targets.items()):
            edition = editions[book, unit]
            forms = candidates(edition, levels, family, blocked)
            if forms and merge(edition, [(w["id"], f) for w, f, _ in forms], blocked, VERSION):
                grouped[book].append((unit, forms))
                counts.update({level for _, _, level in forms})
                preview.append(dict(book_id=book, unit_id=unit, rows=[
                    dict(game=f["game"], level=level, word=w, form=f) for w, f, level in forms]))
        write_json(report, dict(format=VERSION, units=preview))
        if publish:
            publish_packages(books, grouped, VERSION)
    except OperationalError as exc:
        db.session.invalidate()
        raise click.ClickException("MySQL 同根词数据读取或提交未完成，请核对覆盖后重跑。") from exc
    except (KeyError, TypeError, ValueError, OSError) as exc:
        db.session.rollback()
        raise click.ClickException(str(exc)) from exc
    click.echo(f"{'已发布' if publish else '预检通过'} {sum(counts.values())} 个词族档位 {dict(counts)}")
