"""Build a reviewable map candidate from verified textbook and dictionary evidence."""

from collections import Counter, defaultdict
from copy import deepcopy
from pathlib import Path
import re
import sys

import click

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import create_app  # noqa: E402
from deci import store as s  # noqa: E402
from deci.audio_level_depth import disable_map  # noqa: E402
from deci.challenge_bank import normalize  # noqa: E402
from deci.challenge_mastery_content import distinct_variants, extend, supplement_usage  # noqa: E402
from deci.challenge_progress import required_by_word  # noqa: E402
from deci.challenge_release import CATALOG, mastery_inventory, verify  # noqa: E402
from deci.challenge_textbooks import (  # noqa: E402
    context_form, extended_material, matching_glosses, related_sentence, source_rows, supplemental,
)
from deci.h04_audio import write_json  # noqa: E402
from ext import db  # noqa: E402


def reserve_candidates(content, source, refs, examples, deleted):
    by_head = Counter(normalize(word["headword"]) for word in content["words"])
    reserved = {}
    for word in content["words"]:
        head = normalize(word["headword"])
        if by_head[head] != 1 or any(f.get("mastery_only") for f in word["forms"]):
            continue
        standard = [f for f in word["forms"] if f["game"] == "W01" and f["difficulty"] == "hard"
                    and f["id"] not in deleted and f.get("available", True)]
        if not any(head in {normalize(a) for a in f["answer"]["accepted"]} for f in standard):
            continue
        row = source[word["id"]]
        senses = refs.get(head, {})
        glosses = matching_glosses(row, set().union(*senses.values()) if senses else set())
        if not glosses:
            continue
        stems = [g[:-1] if row["pos"] == "adj." and g.endswith("的") else g for g in glosses]
        used = {f["variant_key"] for f in word["forms"]}
        faces = " ".join(f["face"]["prompt"] + " " + f["feedback"] for f in word["forms"]).casefold()
        for slug, meanings in senses.items():
            if not set(glosses) & meanings:
                continue
            for sentence, translation in examples.get(slug, ()):
                if not related_sentence(translation, stems):
                    continue
                clean = " ".join(sentence.split())
                attested = context_form(row, clean, translation)
                if not attested or attested["variant_key"] in used or clean.casefold() in faces:
                    continue
                blank, n = re.subn(r"(?<![\w'’-])" + re.escape(head) + r"(?![\w'’-])", "___", clean, flags=re.I)
                if n == 1 and blank.count("___") == 1:
                    reserved[head] = (blank, translation)
                    break
            if head in reserved:
                break
    return reserved


def deficits(unit, disabled):
    required = required_by_word(unit)
    needs = defaultdict(list)
    for word in unit["words"]:
        variants = distinct_variants(word, disabled)
        for ability in required[word["id"]]:
            count = len(variants[ability])
            if count < 2:
                needs[ability].append(dict(word_id=word["id"], headword=word["headword"], missing=2-count))
    return dict(needs)


@click.command()
@click.argument("report", type=click.Path(path_type=Path, dir_okay=False))
@click.argument("package", type=click.Path(path_type=Path, dir_okay=False))
def main(report, package):
    """Perform a read-only audit and preserve the exact proposed changes, without publishing."""
    with create_app().app_context():
        if db.engine.dialect.name != "mysql":
            raise click.ClickException("请连接正式联调 MySQL 教材库")
        books, units = source_rows()
        books = {k: v for k, v in books.items() if v["stage"] == "senior"}
        units = {k: v for k, v in units.items() if k[0] in books}
        refs, examples = supplemental(units)
        phrases = extended_material(refs, units).get("phrases", {})
        disabled = disable_map()
        current = {(e["book_id"], e["unit_id"]): e for e in s.records("game_edition", owner=CATALOG)}
        stats, delta, drafts = Counter(), [], []
        for book, info in sorted(books.items()):
            for node in info["units"]:
                key = book, node["id"]
                official = {row["entry_id"]: row for row in units[key]}
                prior = current.get(key)
                if not prior:
                    continue
                deleted = set(disabled.get(s.digest(list(key)), ()))
                before = mastery_inventory(prior, deleted)
                stats["units"] += 1
                if before["can_clear"]:
                    stats["before_two_star"] += 1
                target = deepcopy(prior)
                added = supplement_usage(target, (official, refs, examples, phrases), deleted)
                reserve = reserve_candidates(target, official, refs, examples, deleted)
                if reserve and before["reserved"] < before["reserved_required"]:
                    target, count = extend(target, {}, dict(list(reserve.items())[:before["reserved_required"]]))
                    added += count
                after = mastery_inventory(target, deleted)
                full = after["can_clear"] and after["reserved"] >= after["reserved_required"]
                if added:
                    verify(target)
                    stats["forms_added"] += added
                    stats["units_expanded"] += 1
                    original = {f["id"] for word in prior["words"] for f in word["forms"]}
                    drafts.append(dict(book_id=book, unit_id=node["id"], base_version=prior["version"],
                                       disabled=sorted(deleted), publishable=full, words=[
                        dict(word_id=word["id"], forms=forms)
                        for word in target["words"]
                        if (forms := [f for f in word["forms"] if f["id"] not in original])
                    ]))
                if after["can_clear"]:
                    stats["after_two_star"] += 1
                if full:
                    stats["after_three_star_stock"] += 1
                    if added:
                        stats["publishable_changed_units"] += 1
                delta.append(dict(book_id=book, unit_id=node["id"], before=before, after=after,
                                  additions=added, gaps=deficits(target, deleted)))
        report.parent.mkdir(parents=True, exist_ok=True)
        package.parent.mkdir(parents=True, exist_ok=True)
        write_json(report, dict(summary=dict(stats), units=delta))
        write_json(package, dict(format="deci-map-attested-candidate-v1", entries=drafts))
        click.echo(str(dict(stats, publishable_changed_units=stats["publishable_changed_units"])))


if __name__ == "__main__":
    main()
