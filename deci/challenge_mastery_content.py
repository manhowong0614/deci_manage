"""Add original bilingual contexts and reserved spelling to an existing edition."""

from collections import defaultdict
from copy import deepcopy
import csv
from pathlib import Path

import click
from flask.cli import with_appcontext

from ext import db
from . import store as s
from .challenge_bank import GAMES, independent_form, normalize, require
from .challenge_materials import collocations
from .challenge_release import CATALOG, mastery_inventory, publish_manifest, verify
from .challenge_textbooks import (
    context_form, easier_context, extended_material, make_form, matching_glosses, related_sentence,
    source_rows, supplemental,
)


def read_material(path, columns):
    result = {}
    with path.open(encoding="utf-8-sig", newline="") as source:
        for line, row in enumerate(csv.reader(source, delimiter="\t"), 1):
            if not row:
                continue
            require(len(row) == columns and all(cell.strip() for cell in row), f"{path.name} 第 {line} 行字段不完整")
            head = normalize(row[0])
            require(head not in result, f"{path.name} 第 {line} 行目标词重复")
            result[head] = row[1:]
    return result


def add_forms(word, forms):
    existing = {(f["game"], f["difficulty"], f["variant_key"]) for f in word["forms"]}
    added = 0
    for form in forms:
        identity = (form["game"], form["difficulty"], form["variant_key"])
        if identity not in existing:
            word["forms"].append(form)
            existing.add(identity)
            added += 1
    return added


def distinct_variants(word, disabled):
    variants = defaultdict(set)
    for f in word["forms"]:
        if f["id"] not in disabled and f.get("available", True) and not f.get("mastery_only") and independent_form(f):
            variants[GAMES[f["game"]].ability].add((f["game"], f["variant_key"]))
    return variants


def source_data(key):
    _, all_units = source_rows()
    require(key in all_units, "原始教材单元不存在")
    units = {key: all_units[key]}
    refs, examples = supplemental(units)
    phrases = extended_material(refs, units).get("phrases", {})
    return {r["entry_id"]: r for r in units[key]}, refs, examples, phrases


def supplement_usage(unit, data, disabled=()):
    """Only add independent, sense-linked bilingual usage from the imported dictionary."""
    rows, refs, examples, phrases = data
    disabled = set(disabled)
    additions = 0
    for word in unit["words"]:
        variants = distinct_variants(word, disabled)
        if len(variants["U"]) >= 2 or min(len(variants["M"]), len(variants["F"])) < 2:
            continue
        row = rows[word["id"]]
        candidates = refs.get(normalize(word["headword"]), {})
        glosses = matching_glosses(row, set().union(*candidates.values()) if candidates else set())
        slugs = [slug for slug, senses in candidates.items() if set(glosses) & senses]
        stems = [g[:-1] if row["pos"] == "adj." and g.endswith("的") else g for g in glosses]
        used_phrases = {
            normalize(answer)
            for f in word["forms"] if f["game"] == "W03"
            for answer in f["answer"].get("accepted", ())
        }
        found = len(variants["U"])
        for slug in slugs:
            if found >= 2:
                break
            for en, zh in examples.get(slug, ()):
                if not related_sentence(zh, stems):
                    continue
                form = context_form(row, en, zh)
                if not form or ("W04", form["variant_key"]) in variants["U"]:
                    continue
                forms = [form, easier_context(row, form, en)]
                added = add_forms(word, forms)
                additions += added
                if added and any(f["id"] not in disabled for f in forms):
                    variants["U"].add(("W04", form["variant_key"]))
                    found += 1
                if found >= 2:
                    break
        for slug in slugs:
            if found >= 2:
                break
            for en, zh in phrases.get(slug, ()):
                if not isinstance(en, str) or normalize(en) in used_phrases:
                    continue
                forms = [f for f in collocations(row, glosses, [(en, zh)], make_form, include_entry=False)
                         if f["face"].get("cold")]
                if not forms:
                    continue
                used_phrases.add(normalize(en))
                added = add_forms(word, forms)
                additions += added
                if added and any(f["id"] not in disabled for f in forms):
                    found += 1
                if found >= 2:
                    break
    return additions


def extend(previous, contexts, reserved):
    result = deepcopy(previous)
    index = defaultdict(list)
    for word in result["words"]:
        index[normalize(word["headword"])].append(word)
    additions = 0
    for head in contexts.keys() | reserved.keys():
        require(len(index[head]) == 1, f"{head} 必须唯一匹配本单元的官方词条")
    for head, record in contexts.items():
        word = index[head][0]
        row = dict(entry_id=word["id"], headword=word["headword"])
        one, zh_one, two, zh_two = record
        a, b = context_form(row, one, zh_one), context_form(row, two, zh_two)
        require(a and b and a["variant_key"] != b["variant_key"], f"{head} 的两个语境必须真实使用该词且彼此独立")
        pair = make_form(
            word["id"], "W04", "hard", "two-" + s.digest([a["variant_key"], b["variant_key"]])[:20],
            dict(prompt="在两个不同语境里分别还原词块。", scenes=a["face"]["scenes"] + b["face"]["scenes"]),
            dict(scenes=a["answer"]["scenes"] + b["answer"]["scenes"]), a["feedback"] + "\n" + b["feedback"],
        )
        additions += add_forms(word, [easier_context(row, a, one), easier_context(row, b, two), a, b, pair])
    for head, (sentence, translation) in reserved.items():
        word = index[head][0]
        require(sentence.count("___") == 1, f"{head} 的保留题必须恰好一个空格")
        accepted = next(
            (f["answer"]["accepted"] for f in word["forms"] if f["game"] == "W01" and f["difficulty"] == "hard"
             and f.get("available", True) and not f.get("mastery_only")),
            (),
        )
        require(accepted and head in {normalize(value) for value in accepted}, f"{head} 不具备教材拼写资格")
        variant = "reserved-" + s.digest(normalize(sentence))[:20]
        form = make_form(
            word["id"], "W01", "hard", variant,
            dict(prompt=f"根据语境写出完整的教材词形。\n{sentence}\n参考译文：{translation}"),
            dict(accepted=list(accepted)), "参考原句：" + sentence.replace("___", head) + "\n" + translation,
        )
        additions += add_forms(word, [dict(form, mastery_only=True)])
    if additions:
        result["version"] = "textbook-mastery-1-" + s.digest(result["words"])[:16]
    return result, additions


@click.command("deci-extend-mastery")
@click.argument("book")
@click.argument("unit")
@click.argument("contexts", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.argument("reserved", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option("--attested", is_flag=True, help="额外补充义项匹配的真实词典例句和独立搭配。")
@click.option("--publish", is_flag=True, help="写入新版，不修改学员进度；不指定时仅验证。")
@with_appcontext
def extend_command(book, unit, contexts, reserved, attested, publish):
    """Validate or publish editorial material as an additive unit edition."""
    key = [book, unit]
    try:
        contexts = read_material(contexts, 5)
        reserved = read_material(reserved, 3)
        source = source_data((book, unit)) if attested else None
        if publish:
            db.session.rollback()
            s.lock(CATALOG)
        prior = s.get("game_edition", key, owner=CATALOG)
        require(prior, "请先发布教材单元的基础版")
        disabled = s.get("game_disabled", key, [], owner=CATALOG)
        candidate, added = extend(prior, contexts, reserved)
        if source and (new := supplement_usage(candidate, source, disabled)):
            added += new
            candidate["version"] = "textbook-mastery-1-" + s.digest(candidate["words"])[:16]
        verify(candidate)
        before = mastery_inventory(prior, disabled)
        after = mastery_inventory(candidate, disabled)
        require(after["can_clear"], "补题后仍不满足教材二星通关条件")
        require(after["reserved"] >= after["reserved_required"], "补题后仍不满足三星保留题数量")
        if publish and added:
            publish_manifest(candidate)
            db.session.commit()
    except (ValueError, KeyError, TypeError) as exc:
        db.session.rollback()
        raise click.ClickException(str(exc)) from exc
    verb = "已发布" if publish and added else "已是该版本" if publish else "预检通过"
    click.echo(f"{verb} {book}/{unit} · {candidate['version']} · 新增 {added} 题面")
    click.echo(f"可跨日掌握 {before['ready']} → {after['ready']}/{after['total']}，二星需要 {after['required']}；"
               f"三星保留词 {after['reserved']}")

