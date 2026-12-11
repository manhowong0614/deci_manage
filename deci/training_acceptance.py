"""Read-only, per-unit release cases for the complete training matrix."""

from collections import Counter
from pathlib import Path

import click
from flask.cli import with_appcontext

from . import store as s
from .audio_level_depth import disable_map
from .challenge_bank import GAMES, normalize, require, validate_form
from .challenge_progress import board_pool, pool
from .challenge_release import CATALOG
from .challenge_textbooks import source_rows
from .h04_audio import read_json, write_json
from .training_audit import unit_coverage
from .training_batch import CANDIDATE, FULL_SCOPE, VERSION, candidate_media, prepare, snapshot_key
from .training_levels import TRAINING_LEVELS, prepare_levels


def identity(word, key):
    return word[key], normalize(word["headword"])


def matrix_cases(books, official, editions, disabled):
    cases, problems = [], []
    for book, meta in sorted(books.items()):
        for node in meta["units"]:
            key = book, node["id"]
            baseline = editions.get(key)
            expected = set(identity(w, "entry_id") for w in official[key])
            assigned = set(identity(w, "id") for w in baseline["words"]) if baseline else set()
            if expected != assigned:
                problems.append(dict(book_id=book, unit_id=node["id"],
                                     missing=sorted(expected - assigned), unexpected=sorted(assigned - expected)))
            removed = set(disabled.get(s.digest(list(key)), ()))
            unit = prepare_levels(baseline) if baseline else {"words": []}
            selectable = dict(unit, words=[dict(w, forms=[f for f in w["forms"] if f["id"] not in removed])
                                           for w in unit["words"]])
            tiers = {tier: {w["id"]: w for w in selectable["words"] if w["word_tier"] == tier}
                     for _, tier, _ in TRAINING_LEVELS.values()}
            report = unit_coverage(baseline, removed)
            for game, spec in GAMES.items():
                for level, (_, tier, difficulty) in TRAINING_LEVELS.items():
                    modes = (False, True) if game == "W03" else (False,)
                    expected_slot = report[game][level]
                    by_mode, errors, selected = {}, [], []
                    for cold in modes:
                        mode = "cold" if cold else "immediate"
                        forms = pool(selectable, {"history": {}}, game, difficulty, cold=cold, word_tier=tier)
                        valid = {}
                        for word_id, form in forms.items():
                            try:
                                validate_form(form)
                                require(word_id in tiers[tier] and identity(tiers[tier][word_id], "id") in expected,
                                        "开局主考词不在本单元教材或词档")
                            except (KeyError, ValueError, TypeError) as exc:
                                errors.append(dict(form=form["id"], reason=str(exc)))
                            else:
                                valid[word_id] = form
                        if spec.rule == "board":
                            valid = board_pool(valid)
                        by_mode[mode] = len(valid)
                        if valid:
                            word_id, form = next(iter(valid.items()))
                            selected.append(dict(mode=mode, form_id=form["id"], word_id=word_id,
                                                 headword=tiers[tier][word_id]["headword"]))
                    if not baseline:
                        state = "missing_edition"
                    elif not tiers[tier]:
                        state = "missing_words"
                    elif errors or expected_slot["invalid"]:
                        state = "invalid_form"
                    elif by_mode != expected_slot["modes"]:
                        state = "pool_mismatch"
                    elif not selected:
                        state = "missing_form"
                    else:
                        state = "ready"
                    cases.append(dict(book_id=book, unit_id=node["id"], game=game, level=level, state=state,
                                      word_count=len(tiers[tier]), playable=by_mode, sample=selected, errors=errors))
    return cases, problems


@click.command("deci-test-training-matrix")
@click.argument("output", type=click.Path(dir_okay=False, path_type=Path))
@click.option("--candidate", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@with_appcontext
def test_training_matrix(output, candidate):
    """Run every textbook/game/level new-player case against MySQL without publishing."""
    try:
        books, official = source_rows()
        books = {b: meta for b, meta in books.items() if meta["stage"] == "senior"}
        editions = {(e["book_id"], e["unit_id"]): e for e in s.records("game_edition", owner=CATALOG)
                    if e["book_id"] in books}
        disabled = disable_map()
        if candidate:
            package = read_json(candidate)
            checksum = package.pop("checksum")
            require(package["format"] == CANDIDATE and s.digest(package) == checksum, "候选题包指纹不符")
            require(snapshot_key(books, editions, disabled) == package["snapshot"], "教材版本或停用状态已变化")
            _, rows = prepare(editions, disabled, [dict(format=VERSION, units=package["units"])])
            require(rows == package["units"] and candidate_media(rows) == package["media"], "候选题面和素材已经变化")
        cases, problems = matrix_cases(books, official, editions, disabled)
        counts = dict(Counter(c["state"] for c in cases))
        scope = len(books), sum(len(x["units"]) for x in books.values()), len(cases)
        output.parent.mkdir(parents=True, exist_ok=True)
        write_json(output, dict(scope=scope, candidate=bool(candidate), summary=counts, vocabulary=problems, cases=cases))
        require(scope == FULL_SCOPE and counts.get("ready") == FULL_SCOPE[2] and not problems,
                f"训练矩阵未通过：{counts}，教材词表有差异的单元 {len(problems)} 个")
    except (OSError, KeyError, TypeError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(f"训练矩阵通过 {len(cases)}/{FULL_SCOPE[2]}")
