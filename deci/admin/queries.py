"""Server-computed, bounded operational views over current Deci records."""

from datetime import datetime, time, timedelta

from flask import request

from ext import db
from .. import store as s, textbooks
from ..catalog import GLOBAL, STAGES, meta
from ..challenge_progress import ZONE
from ..challenge_release import CATALOG
from ..daily_rules import board_owner
from ..lottery import DRAW_KIND

RECORD = s.DeciRecord
PAGE_SIZE = 25


def page(statement):
    number = min(10_000, max(1, request.args.get("page", 1, type=int)))
    rows = db.session.execute(statement.limit(PAGE_SIZE + 1).offset((number - 1) * PAGE_SIZE)).all()
    return rows[:PAGE_SIZE], dict(
        number=number, prev=number - 1 if number > 1 else None, next=number + 1 if len(rows) > PAGE_SIZE else None
    )


def value_query(kind, *, owner=None):
    stmt = db.select(RECORD.owner, RECORD.value).where(RECORD.kind == kind)
    return stmt.where(RECORD.owner == owner) if owner else stmt


def by_number(key):
    return RECORD.value[key].as_integer()


def by_text(key):
    return RECORD.value[key].as_string()


def count_model(model):
    return db.session.scalar(db.select(db.func.count()).select_from(model)) or 0


def count_records(kind, *conditions):
    return (
        db.session.scalar(db.select(db.func.count()).select_from(RECORD).where(RECORD.kind == kind, *conditions)) or 0
    )


def lottery_metrics(day):
    count, coins = db.session.execute(
        db.select(db.func.count(), db.func.coalesce(db.func.sum(by_number("coins")), 0))
        .select_from(RECORD)
        .where(RECORD.kind == DRAW_KIND, by_text("day") == day)
    ).one()
    return dict(draws=int(count), coins=int(coins))


def lottery_distribution(day):
    coin = by_number("coins")
    rows = db.session.execute(
        db.select(coin, db.func.count())
        .select_from(RECORD)
        .where(RECORD.kind == DRAW_KIND, by_text("day") == day)
        .group_by(coin)
    ).all()
    return {int(value): int(count) for value, count in rows}


def catalog_rows(stage):
    official = textbooks.books(stage)
    known = {item["id"] for item in official}
    custom = [meta(book) for book in s.records("book", GLOBAL) if book["stage"] == stage and book["id"] not in known]
    books = sorted(
        [(book, "正式教材") for book in official] + [(book, "运营自建") for book in custom],
        key=lambda row: (row[0]["edition"], row[0]["grade"], row[0]["volume"]),
    )
    ids = [s.digest(book["id"]) for book, _ in books]
    if not ids:
        return []
    indexes = dict(
        db.session.execute(
            db.select(RECORD.digest, RECORD.value).where(
                RECORD.owner == CATALOG, RECORD.kind == "game_unit_index", RECORD.digest.in_(ids)
            )
        ).all()
    )
    return [
        dict(
            id=book["id"],
            title=" · ".join([book["edition"], book["grade"], book["volume"]]),
            source=source,
            units=len(book["units"]),
            published=len(indexes.get(s.digest(book["id"]), {})),
        )
        for book, source in books
    ]


def grade_counts(date):
    owners = [board_owner(date, grade) for grade in range(1, 10)]
    stmt = db.select(RECORD.owner, db.func.count()).where(RECORD.kind == "dc_completion", RECORD.owner.in_(owners))
    return dict(db.session.execute(stmt.group_by(RECORD.owner)).all())


def shanghai_time(value):
    if value is None:
        return "—"
    if isinstance(value, datetime):
        if value.tzinfo is None:
            from datetime import timezone

            value = value.replace(tzinfo=timezone.utc)
        instant = value.astimezone(ZONE)
    else:
        instant = datetime.fromtimestamp(value, ZONE)
    return instant.strftime("%Y-%m-%d %H:%M")


def day_range(day):
    start = datetime.combine(day, time.min, tzinfo=ZONE)
    return int(start.timestamp()), int((start + timedelta(days=1)).timestamp())


STAGE_LABEL = dict(zip(STAGES, ("小学", "初中", "高中")))
