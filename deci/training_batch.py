"""Combine verified content packs into one revision per textbook unit."""

from collections import Counter, defaultdict
from pathlib import Path

import click
from flask.cli import with_appcontext
from sqlalchemy.exc import OperationalError

from ext import db
from . import store as s
from .audio_level_depth import disable_map, merge
from .challenge_bank import GAMES, require
from .challenge_release import selected_level_inventory
from .h04_audio import read_json, write_json
from .lexical_level_depth import publish_packages
from .seven_games import assert_anchors, catalogue, editions_for
from .training_audit import build_report
from .training_levels import TRAINING_LEVELS

VERSION = "textbook-multi-pack-1"
PACKS = frozenset({"textbook-reviewed-context-1", "textbook-reviewed-forms-1", "textbook-phrasal-inflection-1",
                   "textbook-lexical-depth-1", "textbook-visual-depth-1"})


def prepare(editions, disabled, packs):
    grouped, summary = defaultdict(list), []
    candidates = defaultdict(list)
    seen = {}
    for pack in packs:
        require(pack["format"] in PACKS, "不是本批支持的审校题包")
        for item in pack["units"]:
            key = item["book_id"], item["unit_id"]
            require(key in editions, "题包包含非正式教材单元")
            for row in item["rows"]:
                word, form, game, level = row["word"], row["form"], row["game"], row["level"]
                require(game in GAMES and form["game"] == game and level in TRAINING_LEVELS
                        and TRAINING_LEVELS[level][1:] == (word["word_tier"], form["difficulty"]),
                        "审校题包的玩法、教材词档与题面难度不一致")
                key_id = form["id"]
                if key_id in seen:
                    require(seen[key_id] == (key, row), "同一题面 ID 对应多个发布内容")
                else:
                    seen[key_id] = (key, row)
                    candidates[key].append((word, form, level))
    for (book, unit), items in sorted(candidates.items()):
        edition = editions[book, unit]
        assert_anchors(edition, [w for w, _, _ in items])
        blocked = set(disabled.get(s.digest([book, unit]), ()))
        inventory = selected_level_inventory(edition, blocked)
        items = [(w, f, level) for w, f, level in items if f["id"] not in blocked and not inventory[f["game"]][level]]
        if items:
            merged = merge(edition, [(w["id"], f) for w, f, _ in items], blocked, VERSION)
            if merged:
                grouped[book].append((unit, items))
                summary.append(dict(book_id=book, unit_id=unit, rows=[
                    dict(game=f["game"], level=level, word=w, form=f) for w, f, level in items]))
    return grouped, summary


@click.command("deci-install-training-batch")
@click.argument("report", type=click.Path(dir_okay=False, path_type=Path))
@click.argument("packs", nargs=-1, required=True, type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option("--publish", is_flag=True)
@click.option("--require-full", is_flag=True, help="仅当本批合并后所有档位均可开局，才允许发布。")
@with_appcontext
def install_training_batch(report, packs, publish, require_full):
    try:
        books, keys = catalogue()
        editions, disabled = editions_for(keys), disable_map()
        db.session.remove()
        grouped, preview = prepare(editions, disabled, [read_json(path) for path in packs])
        coverage = build_report(list(books.values()), editions, disabled)
        stats = {key: value for key, value in coverage.items() if key != "units"}
        write_json(report, dict(format=VERSION, coverage=stats, units=preview))
        if require_full and coverage["missing_cells"]:
            raise click.ClickException(f"合并预检仍缺 {coverage['missing_cells']} 档，未发布。")
        if publish:
            publish_packages(books, grouped, VERSION)
    except OperationalError as exc:
        db.session.invalidate()
        raise click.ClickException("联调 MySQL 未完成本批提交，先做实际验收再重跑。") from exc
    except (OSError, KeyError, TypeError, ValueError) as exc:
        db.session.rollback()
        raise click.ClickException(str(exc)) from exc
    counts = Counter(game for item in preview for game, level in {(r["game"], r["level"]) for r in item["rows"]})
    click.echo(f"{'已发布' if publish else '预检通过'} {sum(counts.values())} 个真实档位 {dict(counts)}")
