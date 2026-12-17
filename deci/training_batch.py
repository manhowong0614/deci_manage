"""Combine verified content packs into one revision per textbook unit."""

from collections import Counter, defaultdict
from hashlib import file_digest
from pathlib import Path

import click
from flask.cli import with_appcontext
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from ext import db
from . import store as s
from .audio_assets import lookup as audio_entry, read_audio
from .audio_level_depth import disable_map, merge
from .challenge_bank import GAMES, STATIC, media_url, require
from .challenge_release import CATALOG, install_unit, selected_level_inventory
from .h04_audio import read_json, write_json
from .image_assets import image_digest
from .lexical_level_depth import publish_packages
from .seven_games import assert_anchors, catalogue, editions_for
from .training_audit import build_report
from .training_levels import TRAINING_LEVELS

VERSION = "textbook-multi-pack-1"
CANDIDATE = "textbook-full-coverage-candidate-1"
FULL_SCOPE = (56, 260, 18720)
PACKS = frozenset({"textbook-reviewed-context-1", "textbook-reviewed-forms-1", "textbook-phrasal-inflection-1",
                   "textbook-lexical-depth-1", "textbook-visual-depth-1", "textbook-morphology-depth-1",
                   "textbook-h01-depth-1", VERSION})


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


def snapshot_key(books, editions, disabled):
    """Bind the candidate to the published catalog, including retired questions."""
    return s.digest([
        [(book, meta["stage"], [unit["id"] for unit in meta["units"]]) for book, meta in sorted(books.items())],
        [(book, unit, edition["version"], sorted(disabled.get(s.digest([book, unit]), ())))
         for (book, unit), edition in sorted(editions.items())],
    ])


def status(report):
    return {k: v for k, v in report.items() if k != "units"}


def require_full_coverage(coverage):
    scope = tuple(coverage[k] for k in ("books", "units_count", "total_cells"))
    require(scope == FULL_SCOPE, "正式目录不在本次约定的 56 册、260 单元、18,720 组合范围")
    require(coverage["ready_cells"] == FULL_SCOPE[2] and coverage["missing_cells"] == 0,
            f"全量验收未通过，仍缺 {coverage['missing_cells']} 个组合，未发布")


def candidate_media(rows):
    """Record the original bytes of new local clips and images for the locked recheck."""
    urls = set()
    for unit in rows:
        for row in unit["rows"]:
            face = row["form"]["face"]
            urls.update(face.get("media", {}).values())
            if face.get("image_url"):
                urls.add(face["image_url"])
            urls.update(c["image_url"] for c in face.get("choices", ()) if c.get("image_url"))
    signatures = {}
    for url in sorted(urls):
        if digest := image_digest(url):
            signatures[url] = digest
            continue
        if url.endswith(".wav") and (entry := audio_entry(url)):
            read_audio(url)  # Verify actual OSS bytes during both release checks.
            signatures[url] = entry[0]
            continue
        require(url.startswith("/deci/static/") and media_url(url), f"候选题包的素材不可在本地核验 {url}")
        target = STATIC / url.removeprefix("/deci/static/")
        with target.open("rb") as stream:
            signatures[url] = file_digest(stream, "sha256").hexdigest()
    return signatures


def publish_atomic(books, editions, grouped):
    """Call only after locking and validating the exact complete candidate in this transaction."""
    from .inbox import textbook

    for book, packages in sorted(grouped.items()):
        first_for_book = not s.get("game_unit_index", book, owner=CATALOG)
        for unit, _ in packages:
            edition = editions[book, unit]
            expected = [(w["id"], w["headword"], w["gloss_zh"]) for w in edition["words"]]
            install_unit(edition, books[book]["stage"], expected)
        if packages and first_for_book:
            textbook(book, books[book])
    db.session.commit()


def require_transactional_store():
    require(db.engine.dialect.name == "mysql", "全库统一发布须连接联调 MySQL")
    with db.engine.connect() as connection:
        found = dict(connection.execute(text(
            "SELECT TABLE_NAME, ENGINE FROM information_schema.TABLES WHERE TABLE_SCHEMA=DATABASE() "
            "AND TABLE_NAME IN ('deci_records', 'deci_write_locks')"
        )).all())
    require(found == {"deci_records": "InnoDB", "deci_write_locks": "InnoDB"},
            "题库和锁表都须支持事务，未发布")


def make_full_candidate(books, editions, disabled, packs):
    before = build_report(list(books.values()), editions, disabled)
    require(tuple(before[k] for k in ("books", "units_count", "total_cells")) == FULL_SCOPE,
            "正式目录不在本次约定的全库范围")
    basis = snapshot_key(books, editions, disabled)
    _, rows = prepare(editions, disabled, packs)
    after = build_report(list(books.values()), editions, disabled)
    unresolved = []
    for unit in after["units"]:
        if not unit["gaps"]:
            continue
        book, uid = unit["book_id"], unit["unit_id"]
        by_level = defaultdict(list)
        for gap in unit["gaps"]:
            by_level[gap["level"]].append(dict(game=gap["game"], state=gap["state"]))
        bands = []
        for level, missing in by_level.items():
            tier = TRAINING_LEVELS[level][1]
            words = [{k: w[k] for k in ("id", "headword", "gloss_zh")} for w in editions[book, uid]["words"]
                     if w["word_tier"] == tier]
            bands.append(dict(level=level, games=missing, textbook_words=words))
        unresolved.append(dict(book_id=book, unit_id=uid, levels=bands))
    candidate = dict(format=CANDIDATE, snapshot=basis, baseline=status(before), coverage=status(after),
                     source_fingerprints=[s.digest(p) for p in packs], units=rows, unresolved=unresolved,
                     media=candidate_media(rows))
    return dict(candidate, checksum=s.digest(candidate))


@click.command("deci-stage-full-training")
@click.argument("candidate", type=click.Path(dir_okay=False, path_type=Path))
@click.argument("packs", nargs=-1, type=click.Path(exists=True, dir_okay=False, path_type=Path))
@with_appcontext
def stage_full_training(candidate, packs):
    """Build one read-only candidate with real forms and separately marked unresolved cells."""
    try:
        books, keys = catalogue()
        payload = make_full_candidate(books, editions_for(keys), disable_map(), [read_json(path) for path in packs])
        write_json(candidate, payload)
        require_full_coverage(payload["coverage"])
    except (OSError, KeyError, TypeError, ValueError) as exc:
        db.session.rollback()
        raise click.ClickException(str(exc)) from exc
    click.echo(f"全量验收通过 {FULL_SCOPE[2]}/{FULL_SCOPE[2]}，尚未发布")


@click.command("deci-publish-full-training")
@click.argument("candidate", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@with_appcontext
def publish_full_training(candidate):
    """Recheck a complete candidate under the catalog lock and commit it once."""
    try:
        payload = read_json(candidate)
        checksum = payload.pop("checksum", None)
        require(payload["format"] == CANDIDATE and s.digest(payload) == checksum, "候选题包已变化，须重新预检")
        require_full_coverage(payload["coverage"])
        require(not payload["unresolved"], "仍含未解决组合，未发布")
        require_transactional_store()
        db.session.rollback()
        s.lock(CATALOG)
        books, keys = catalogue()
        editions, disabled = editions_for(keys), disable_map()
        require(snapshot_key(books, editions, disabled) == payload["snapshot"], "正式题库或停用记录已变化，须重新预检")
        grouped, checked = prepare(editions, disabled, [dict(format=VERSION, units=payload["units"])])
        require(checked == payload["units"], "候选题面已变化，须重新预检")
        require(candidate_media(checked) == payload["media"], "图音素材已变化，须重新预检")
        require_full_coverage(build_report(list(books.values()), editions, disabled))
        from .challenge_textbooks import source_rows
        from .training_acceptance import matrix_cases

        _, official = source_rows()
        cases, vocabulary = matrix_cases(books, official, editions, disabled)
        require(len(cases) == FULL_SCOPE[2] and not vocabulary and all(c["state"] == "ready" for c in cases),
                "实际开局题池或教材词汇与验收不一致，未提交")
        publish_atomic(books, editions, grouped)
    except OperationalError as exc:
        db.session.invalidate()
        raise click.ClickException("统一提交未完成，请先核对实际发布版本。") from exc
    except (OSError, KeyError, TypeError, ValueError) as exc:
        db.session.rollback()
        raise click.ClickException(str(exc)) from exc
    click.echo(f"已统一提交 {FULL_SCOPE[2]}/{FULL_SCOPE[2]}")


@click.command("deci-install-training-batch")
@click.argument("report", type=click.Path(dir_okay=False, path_type=Path))
@click.argument("packs", nargs=-1, required=True, type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option("--publish", is_flag=True)
@click.option("--require-full", is_flag=True, help="仅当本批合并后所有档位均可开局，才允许发布。")
@with_appcontext
def install_training_batch(report, packs, publish, require_full):
    try:
        source_packs = [read_json(path) for path in packs]
        if publish and require_full:
            require_transactional_store()
            s.lock(CATALOG)
        books, keys = catalogue()
        editions, disabled = editions_for(keys), disable_map()
        if not (publish and require_full):
            db.session.remove()
        grouped, preview = prepare(editions, disabled, source_packs)
        coverage = build_report(list(books.values()), editions, disabled)
        stats = {key: value for key, value in coverage.items() if key != "units"}
        write_json(report, dict(format=VERSION, coverage=stats, units=preview))
        if require_full:
            require_full_coverage(coverage)
        if publish:
            if require_full:
                publish_atomic(books, editions, grouped)
            else:
                publish_packages(books, grouped, VERSION)
    except OperationalError as exc:
        db.session.invalidate()
        raise click.ClickException("联调 MySQL 未完成本批提交，先做实际验收再重跑。") from exc
    except (OSError, KeyError, TypeError, ValueError) as exc:
        db.session.rollback()
        raise click.ClickException(str(exc)) from exc
    counts = Counter(game for item in preview for game, level in {(r["game"], r["level"]) for r in item["rows"]})
    click.echo(f"{'已发布' if publish else '预检通过'} {sum(counts.values())} 个真实档位 {dict(counts)}")
