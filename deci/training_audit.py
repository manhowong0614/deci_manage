"""Read-only acceptance inventory for active textbook game and level combinations."""

from collections import Counter, defaultdict
from pathlib import Path

import click
from flask.cli import with_appcontext

from ext import db
from . import store as s, textbooks, unit_practice
from .challenge_bank import GAMES, validate_form
from .challenge_progress import board_pool
from .challenge_release import CATALOG
from .h04_audio import write_json
from .training_levels import TRAINING_LEVELS, level_for, prepare_levels


def unit_coverage(content, disabled=()):
    """Count the unassisted launch pool while keeping any broken form visible to operations."""
    variants = defaultdict(dict)
    broken = defaultdict(list)
    if content:
        blocked = set(disabled)
        for word in prepare_levels(content)["words"]:
            seen = set()
            for form in word["forms"]:
                game = form["game"]
                level = level_for(word["word_tier"], form["difficulty"])
                if not level or form["id"] in blocked or not form.get("available", True) or form.get("mastery_only"):
                    continue
                cold = bool(form["face"].get("cold"))
                if cold and game != "W03":
                    continue
                key = game, level, cold
                # Normal public play chooses the first form with no prior attempt.
                if key in seen:
                    continue
                seen.add(key)
                try:
                    validate_form(form)
                except (KeyError, TypeError, ValueError) as exc:
                    broken[key].append(dict(id=form["id"], reason=str(exc)))
                    continue
                variants[key][word["id"]] = form
    results = {}
    for game, spec in GAMES.items():
        mode_set = (False, True) if game == "W03" else (False,)
        by_level = {}
        for level in TRAINING_LEVELS:
            rollup = {}
            issues = []
            occupied = set()
            for cold in mode_set:
                key = game, level, cold
                options = variants.get(key, {})
                if spec.rule == "board":
                    options = board_pool(options)
                occupied.update(options)
                rollup["cold" if cold else "immediate"] = len(options)
                issues.extend(broken.get(key, []))
            by_level[level] = dict(words=len(occupied), modes=rollup, invalid=issues)
        results[game] = by_level
    return results


def build_report(books, editions, disabled, minimum=1):
    missing = Counter()
    games = Counter()
    units = []
    selectable = 0
    for book in books:
        for node in book["units"]:
            key = book["id"], node["id"]
            content = editions.get(key)
            levels = unit_coverage(content, disabled.get(s.digest(list(key)), ()))
            gaps = []
            for game, by_level in levels.items():
                for level, slot in by_level.items():
                    adequate = max(slot["modes"].values()) >= minimum
                    if not adequate or slot["invalid"]:
                        missing[level] += 1
                        games[game] += 1
                        gaps.append(dict(game=game, level=level,
                                         state="invalid" if slot["invalid"] else "insufficient",
                                         **slot))
                    else:
                        selectable += 1
            units.append(dict(book_id=key[0], unit_id=key[1], version=content["version"] if content else None,
                              levels=levels, gaps=gaps))
    return dict(books=len(books), units_count=len(units), total_cells=len(units) * len(GAMES) * len(TRAINING_LEVELS),
                ready_cells=selectable, missing_cells=sum(missing.values()), minimum=minimum,
                fully_open_units=sum(not unit["gaps"] for unit in units),
                fully_open_games=[game for game in GAMES if not games[game]],
                missing_by_level={level: missing[level] for level in TRAINING_LEVELS},
                missing_by_game={game: games[game] for game in GAMES}, units=units)


@click.command("deci-audit-training-coverage")
@click.argument("output", type=click.Path(dir_okay=False, path_type=Path))
@click.option("--min-words", default=1, type=click.IntRange(1, 20), show_default=True,
              help="每个单元、玩法和选课档位至少要有的真实出题词数。")
@click.option("--require-full", is_flag=True, help="有缺题或选中题面损坏时以失败退出，仍写出报告。")
@with_appcontext
def audit_training(output, min_words, require_full):
    """Read the published senior catalog and write reproducible per-level acceptance results."""
    books = textbooks.books("senior")
    if not books:
        raise click.ClickException("暂无已发布的正式高中教材")
    editions = {(e["book_id"], e["unit_id"]): e for e in s.records("game_edition", owner=CATALOG)}
    records = s.DeciRecord
    disabled = dict(db.session.execute(db.select(records.digest, records.value).where(
        records.owner == CATALOG, records.kind == "game_disabled"
    )).all())
    report = build_report(books, editions, disabled, min_words)
    output.parent.mkdir(parents=True, exist_ok=True)
    write_json(output, report)
    click.echo(f"{report['books']} 册 · {report['units_count']} 单元 · "
               f"{report['ready_cells']}/{report['total_cells']} 档位达标 · 缺 {report['missing_cells']}")
    if require_full and report["missing_cells"]:
        raise click.ClickException(f"24 款三档验收未通过，见 {output}")


def published_catalog():
    books = [b for stage in ("junior", "senior") for b in textbooks.books(stage)]
    indexed = {(book["id"], unit) for book in books
               for unit, row in s.get("game_unit_index", book["id"], {}, owner=CATALOG).items() if row.get("total")}
    editions = {(e["book_id"], e["unit_id"]): e for e in s.records("game_edition", owner=CATALOG)
                if (e["book_id"], e["unit_id"]) in indexed}
    records = s.DeciRecord
    disabled = dict(db.session.execute(db.select(records.digest, records.value).where(
        records.owner == CATALOG, records.kind == "game_disabled"
    )).all())
    return books, editions, disabled


def selectable_content(content, blocked):
    if not content:
        return {"words": []}
    blocked = set(blocked)
    if not blocked:
        return content
    return dict(content, words=[dict(word, forms=[f for f in word["forms"] if f["id"] not in blocked])
                                for word in content["words"]])


def unit_practice_report(books, editions, disabled):
    counts = Counter()
    cases = []
    for book in books:
        for node in book["units"]:
            key = book["id"], node["id"]
            content = selectable_content(editions.get(key), disabled.get(s.digest(list(key)), ()))
            for game in GAMES:
                practice, forms = unit_practice.plan(content, {"history": {}}, game, ())
                selected = list(forms.items())[:practice["count"]]
                invalid = []
                for _, form in selected:
                    try:
                        validate_form(form)
                    except (KeyError, TypeError, ValueError) as exc:
                        invalid.append(dict(id=form["id"], reason=str(exc)))
                status = "full" if practice["count"] == practice["target"] else (
                    "short" if practice["count"] else "insufficient" if practice["pool"] else "empty"
                )
                if invalid:
                    status = "invalid"
                counts[status] += 1
                cases.append(dict(book_id=key[0], unit_id=key[1], game=game, status=status,
                                  form_ids=[f["id"] for _, f in selected], invalid=invalid, **practice))
    return dict(books=len(books), total=len(cases), counts=dict(counts), cases=cases)


@click.command("deci-audit-unit-practice")
@click.argument("output", type=click.Path(dir_okay=False, path_type=Path))
@with_appcontext
def audit_unit_practice(output):
    """Audit new learners' whole-unit launch plans without changing the published catalog."""
    books, editions, disabled = published_catalog()
    if not books:
        raise click.ClickException("暂无已发布的正式教材目录")
    report = unit_practice_report(books, editions, disabled)
    counts = Counter(report["counts"])
    output.parent.mkdir(parents=True, exist_ok=True)
    write_json(output, report)
    click.echo(f"{report['total']} 个整单元玩法 · 满 8 词 {counts['full']} · 短练 {counts['short']} · "
               f"未达最低词量 {counts['insufficient']} · 无题 {counts['empty']} · 题面异常 {counts['invalid']}")
    if counts["invalid"]:
        raise click.ClickException(f"开局候选含异常题面，见 {output}")

