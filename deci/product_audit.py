"""Read-only deployment checks. Learner identities, credentials and raw responses stay out of reports."""

from collections import Counter
from datetime import timedelta
from pathlib import Path

import click
from flask import current_app
from flask.cli import with_appcontext
from sqlalchemy import text

from ext import db
from . import daily_rules, store as s
from .challenge_release import CATALOG, mastery_inventory
from .challenge_textbooks import source_rows
from .daily_settlement import read_day
from .h04_audio import write_json
from .identity import Operator
from .image_assets import published_images
from .learning_reminders import settings as reminder_settings
from .mini_program import credentials
from .textbook_map import reserved_pairs
from .textbook_pronunciation import directory as pronunciation_directory, index as pronunciation_index, public_pronunciation
from .training_audit import published_catalog, selectable_content, unit_practice_report
from .training_catalog import speech_judge


def training_summary(report):
    outcomes = Counter(report["counts"])
    playable = {"full", "short"}
    sizes = Counter(row["count"] for row in report["cases"] if row["status"] in playable)
    per_game = {}
    for row in report["cases"]:
        game = per_game.setdefault(row["game"], Counter())
        game[row["status"]] += 1
    return dict(total=report["total"], playable=sum(outcomes[state] for state in playable),
                by_words=dict(sorted(sizes.items())), statuses=dict(outcomes),
                by_game={game: dict(counts) for game, counts in sorted(per_game.items())},
                blocked=[{k: r[k] for k in ("book_id", "unit_id", "game", "status", "invalid")}
                         for r in report["cases"] if r["status"] not in playable])


def map_summary(books, editions, disabled):
    units = []
    first_blocks = []
    book_counts = Counter()
    for book in books:
        book_runs = []
        for node in book["units"]:
            key = book["id"], node["id"]
            blocked = disabled.get(s.digest(list(key)), ())
            content = selectable_content(editions.get(key), blocked)
            if content["words"]:
                metrics = mastery_inventory(content)
                reserve = reserved_pairs(content)
                needed = metrics["reserved_required"]
                first = [f["id"] for _, f in reserve[:needed]]
                repeat = bool(needed and len(reserve) >= needed and len(reserved_pairs(content, used=first)) >= needed)
                row = dict(book_id=key[0], unit_id=key[1], published=True, **metrics,
                           three_star_ready=bool(metrics["can_clear"] and needed and len(reserve) >= needed),
                           new_reserve_retry=bool(metrics["can_clear"] and repeat))
            else:
                row = dict(book_id=key[0], unit_id=key[1], published=False, can_clear=False,
                           total=node["word_count"], ready=0, required=(4 * node["word_count"] + 4) // 5,
                           three_star_ready=False, new_reserve_retry=False)
            book_runs.append(row)
        if book_runs:
            if book_runs[0]["can_clear"]:
                book_counts["starts_clearable"] += 1
            blocker = next((row for row in book_runs if not row["can_clear"]), None)
            if blocker:
                first_blocks.append(blocker)
            else:
                book_counts["fully_clearable"] += 1
        units.extend(book_runs)
    return dict(units=len(units), published=sum(r["published"] for r in units),
                two_star_ready=sum(r["can_clear"] for r in units),
                three_star_ready=sum(r["three_star_ready"] for r in units),
                new_reserve_retry=sum(r["new_reserve_retry"] for r in units),
                starts_clearable=book_counts["starts_clearable"], fully_clearable=book_counts["fully_clearable"],
                first_blocks=first_blocks, cases=units)


def daily_status(today):
    record = s.DeciRecord
    queue = db.session.scalar(db.select(db.func.count()).select_from(record).where(
        record.owner == daily_rules.AWARDS, record.kind == "dc_payout"
    )) or 0
    days = []
    for delta in range(-1, 8):
        current = today + timedelta(days=delta)
        grades = {}
        for grade in daily_rules.GRADES:
            pack = daily_rules.pack_record(current, grade)
            if not pack:
                status = "missing"
            elif pack.get("state") != "published":
                status = pack.get("state") or "invalid"
            else:
                try:
                    daily_rules.review_pack({k: v for k, v in pack.items() if k != "state"})
                except (KeyError, TypeError, ValueError):
                    status = "invalid"
                else:
                    status = "ready"
            grades[grade] = status
        closed = sum(read_day(current, grade) is not None for grade in daily_rules.GRADES) if delta < 0 else None
        days.append(dict(day=current.isoformat(), grades=grades, ready=sum(v == "ready" for v in grades.values()), closed=closed))
    return dict(checkpoint=s.get("dc_job", "through", owner=daily_rules.PACKS), queued_payouts=queue, days=days)


def pronunciation_status():
    _, rows = source_rows()
    published = pronunciation_index()
    audio_dir = pronunciation_directory() / "audio"
    audio_verified = {}
    counts = Counter()
    for unit in rows.values():
        for row in unit:
            counts["entries"] += 1
            item = public_pronunciation(row["entry_id"], row["headword"], row["gloss_zh"], published)
            if not item.get("phonetic"):
                continue
            counts["with_ipa"] += 1
            clip = item["audio_url"].rsplit("/", 1)[-1]
            if clip not in audio_verified:
                try:
                    with (audio_dir / clip).open("rb") as stream:
                        h = stream.read(3)
                    audio_verified[clip] = h == b"ID3" or (len(h) == 3 and h[0] == 255 and h[1] & 224 == 224)
                except OSError:
                    audio_verified[clip] = False
            counts["with_audio"] += audio_verified[clip]
    return dict(counts, playable_clips=sum(audio_verified.values()))


def integration_status():
    try:
        credentials()
    except s.Failure as exc:
        wechat = exc.payload["code"]
    else:
        wechat = "configured_readable"
    cfg = current_app.config
    return dict(wechat=wechat, reminder_ready=bool(reminder_settings()[0]),
                dictionary_audio_configured=bool(cfg.get("DECI_AUDIO_BASE_URL")), speech_adapter=bool(speech_judge()),
                station_paused=bool(cfg.get("DECI_STATION_PAUSED")), operator_accounts=bool(db.session.scalar(
                    db.select(db.func.count()).select_from(Operator))), backend_oss_image_paths=len(published_images()))


@click.command("deci-audit-product")
@click.argument("output", type=click.Path(dir_okay=False, path_type=Path))
@with_appcontext
def audit_product(output):
    """Recheck the current MySQL content and integrations without changing any records."""
    if db.engine.dialect.name != "mysql":
        raise click.ClickException("产品实库验收要求使用联调 MySQL")
    try:
        db.session.execute(text("START TRANSACTION READ ONLY"))
        today = daily_rules.day_at(daily_rules.now_ms())
        books, editions, disabled = published_catalog()
        result = dict(day=today.isoformat(), database=db.engine.url.database,
                      books=len(books), stages=dict(Counter(b["stage"] for b in books)),
                      training=training_summary(unit_practice_report(books, editions, disabled)),
                      map=map_summary(books, editions, disabled), daily=daily_status(today),
                      pronunciation=pronunciation_status(), integrations=integration_status())
        output.parent.mkdir(parents=True, exist_ok=True)
        write_json(output, result)
    finally:
        db.session.rollback()
    click.echo(f"{result['books']} 册教材 · {result['training']['playable']}/{result['training']['total']} 个玩法可开 · "
               f"地图二星可达 {result['map']['two_star_ready']}/{result['map']['units']}")
