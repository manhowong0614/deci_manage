"""Freeze contest leaderboards and pay a durable, independently retryable wallet queue."""

from collections import defaultdict
from datetime import timedelta
import json
from pathlib import Path

import click
from flask.cli import with_appcontext

from ext import db
from . import store as s
from .accounts import money
from . import daily_rules as rules


def ranked(rows):
    result = []
    for rank, row in enumerate(sorted(rows, key=rules.day_order), 1):
        result.append(dict(row, rank=rank, stars=rules.stars(rank)))
    return result


def seats(day):
    return s.get("dc_seats", "final", {}, owner=rules.season_owner(day))


def eligible_seat(day, grade, owner):
    return seats(day).get(owner, {}).get("grade") == grade


def read_day(day, grade):
    return s.get("dc_day_board", "closed", owner=rules.board_owner(day, grade))


def live_day(day, grade, *, final=False):
    closed = read_day(day, grade)
    if closed:
        return closed["final" if final else "normal"], "cancelled" if closed["cancelled"] else "settled"
    pack = rules.pack_record(day, grade)
    if not pack or pack["state"] == "cancelled":
        return [], "maintenance" if not pack else "cancelled"
    scores = s.records("dc_score", owner=rules.board_owner(day, grade))
    if final:
        assigned = seats(day)
        scores = [r for r in scores if assigned.get(r["owner"], {}).get("grade") == grade]
    return ranked(scores), "provisional" if day == rules.day_at(rules.now_ms()) else "awaiting_settlement"


def stage_rows(day, grade, final):
    first, cutoff, last = rules.cycle(day)
    span = rules.days(cutoff, last) if final else rules.days(first, cutoff - timedelta(days=1))
    totals = {}
    for date in span:
        board = read_day(date, grade)
        if not board:
            continue
        for row in board["final" if final else "normal"]:
            key = row["owner"]
            total = totals.setdefault(
                key, dict(owner=key, alias=row["alias"], stars=0, correct=0, elapsed_ms=0, first_ms=row["submitted_ms"])
            )
            total["stars"] += row["stars"]
            total["correct"] += row["correct"]
            total["elapsed_ms"] += row["elapsed_ms"]
            total["first_ms"] = min(total["first_ms"], row["submitted_ms"])
    ranked_totals = sorted((r for r in totals.values() if r["stars"]), key=rules.stage_order)
    return [dict(row, rank=i) for i, row in enumerate(ranked_totals, 1)]


def enrollments(day):
    return {r["owner"]: r for r in s.records("dc_member", owner=rules.season_owner(day))}


def queue(owner, award, month, *, theme=None):
    identifier = f"{month}:{award}"
    s.put(
        "dc_payout",
        [owner, identifier],
        dict(owner=owner, award=award, month=month, id=identifier, theme=theme),
        owner=rules.AWARDS,
    )


def close_day(day, grade):
    owner = rules.board_owner(day, grade)
    s.lock(owner)
    if rules.current_record("dc_day_board", "closed", owner=owner) is None:
        pack = rules.pack_record(day, grade, fresh=True)
        cancelled = not pack or pack["state"] == "cancelled"
        normal = [] if cancelled else ranked(s.records("dc_score", owner=owner))
        final = []
        if not cancelled and rules.phase(day) == "final":
            assigned = seats(day)
            final = ranked(r for r in normal if assigned.get(r["owner"], {}).get("grade") == grade)
        s.put("dc_day_board", "closed", dict(normal=normal, final=final, cancelled=cancelled), owner=owner)
        if normal:
            from .inbox import send
            previous = {}
            for offset in range(1, 15):
                prior = read_day(day - timedelta(days=offset), grade) or {}
                for row in prior.get("normal", []):
                    previous.setdefault(row["owner"], row["rank"])
            for row in normal:
                rank = row["rank"]
                old = previous.get(row["owner"])
                detail = f'{day.isoformat()} 同年级正式日榜第 {rank} 名'
                if old and old != rank:
                    detail += f'，比上次正式排名{"上升" if old > rank else "下降"} {abs(old-rank)} 位'
                send([day.isoformat(), grade], 'rank', '每日挑战已定榜', detail + '。', f'daily_board:{day.isoformat()}:{grade}', owner=row['owner'])
    db.session.commit()


def freeze_seats(day):
    owner = rules.season_owner(day)
    s.lock(owner)
    if rules.current_record("dc_seats", "final", owner=owner) is None:
        cutoff = rules.cycle(day)[1]
        roster = enrollments(day)
        selected = {}
        for grade in rules.GRADES:
            count = 0
            for row in stage_rows(day, grade, final=False):
                player = roster.get(row["owner"])
                if not player or rules.grade_on(player, cutoff) != grade:
                    continue
                count += 1
                selected[row["owner"]] = dict(grade=grade, rank=count, stars=row["stars"])
                queue(row["owner"], "qualification", rules.season(day))
                if count == 30:
                    break
        s.put("dc_seats", "final", selected, owner=owner)
    db.session.commit()


def close_season(day):
    owner = rules.season_owner(day)
    s.lock(owner)
    if rules.current_record("dc_champions", "final", owner=owner) is None:
        last = rules.cycle(day)[2]
        roster = enrollments(day)
        winners = {}
        for grade in rules.GRADES:
            winner = next(
                (
                    r
                    for r in stage_rows(day, grade, final=True)
                    if r["owner"] in roster and rules.grade_on(roster[r["owner"]], last) == grade
                ),
                None,
            )
            if winner:
                winners[str(grade)] = winner
                queue(winner["owner"], "champion", rules.season(day), theme=day.month)
        s.put("dc_champions", "final", winners, owner=owner)
    db.session.commit()


def apply_payout(row):
    owner, identifier = row["owner"], row["id"]
    s.lock(owner)
    key = [owner, identifier]
    pending = rules.current_record("dc_payout", key, owner=rules.AWARDS)
    if pending and not s.get("dc_paid", identifier, owner=owner):
        profile = s.profile(owner=owner)
        kind, month = row["award"], row["month"]
        amount = 60 if kind == "qualification" else 300
        money(profile, amount, f"daily:{kind}:{month}", owner=owner)
        if row["theme"]:
            collection = s.get("dc_collection", "totems", dict(themes=[], rewarded=False), owner=owner)
            collection["themes"] = sorted(set(collection["themes"]) | {row["theme"]})
            if len(collection["themes"]) == 12 and not collection["rewarded"]:
                money(profile, 1000, "daily:totem_collection", owner=owner)
                collection["rewarded"] = True
            s.put("dc_collection", "totems", collection, owner=owner)
        s.put("profile", "me", profile, owner=owner)
        s.put("dc_paid", identifier, dict(amount=amount, month=month, award=kind), owner=owner)
    if pending:
        item = s.row("dc_payout", key, owner=rules.AWARDS)
        if item is not None:
            db.session.delete(item)
    db.session.commit()


def finalize(through):
    checkpoint = s.get("dc_job", "through", owner=rules.PACKS)
    marked = rules.parse_day(checkpoint) if checkpoint else None
    grouped = defaultdict(set)
    if marked is None or through > marked:
        for item in s.records("dc_pack_index", owner=rules.PACKS):
            date = rules.parse_day(item["day"])
            if date <= through and (marked is None or date > marked):
                grouped[rules.cycle(date)[0]].add((date, item["grade"]))
        month = rules.cycle(marked + timedelta(days=1) if marked else through)[0]
        while month <= through:
            grouped.setdefault(month, set())
            month = rules.cycle(month)[2] + timedelta(days=1)
    db.session.commit()
    for month, entries in sorted(grouped.items()):
        _, cutoff, last = rules.cycle(month)
        for day, grade in sorted(entries):
            if day < cutoff:
                close_day(day, grade)
        if through >= cutoff - timedelta(days=1):
            freeze_seats(month)
        for day, grade in sorted(entries):
            if day >= cutoff:
                close_day(day, grade)
        if through >= last:
            close_season(month)
    if grouped:
        s.lock("daily:worker")
        latest = rules.current_record("dc_job", "through", owner=rules.PACKS)
        if latest is None or latest < through.isoformat():
            s.put("dc_job", "through", through.isoformat(), owner=rules.PACKS)
        db.session.commit()
    queued = s.records("dc_payout", owner=rules.AWARDS)
    db.session.commit()
    for row in queued:
        apply_payout(row)


def save_pack(day, grade, value):
    key = rules.pack_key(day, grade)
    s.put("dc_pack", key, value, owner=rules.PACKS)
    s.put("dc_pack_index", key, dict(day=day.isoformat(), grade=grade), owner=rules.PACKS)


def publish_pack(pack):
    rules.review_pack(pack)
    day, grade = rules.parse_day(pack["day"]), pack["grade"]
    s.lock(rules.board_owner(day, grade))
    today = rules.day_at(rules.now_ms())
    rules.require(day >= today, "不可补发已截止的题包")
    existing = rules.pack_record(day, grade, fresh=True)
    content = dict(pack, state="published")
    if existing and existing != content:
        rules.require(
            existing["state"] == "published" and day > today and existing["version"] != pack["version"],
            "已开场的版本不能替换；未来题包换版须用新版本号",
        )
    if existing != content:
        save_pack(day, grade, content)
    return day, grade


def cancel_pack(day, grade, reason):
    rules.require(type(grade) is int and grade in rules.GRADES, "年级须为 1–9")
    owner = rules.board_owner(day, grade)
    s.lock(owner)
    rules.require(day >= rules.day_at(rules.now_ms()), "已截止的场次不能取消")
    rules.require(not s.records("dc_completion", owner=owner), "已发放完赛奖励，不能撤销该场")
    rules.require(rules.text(reason, 250), "取消原因不能为空")
    pack = rules.pack_record(day, grade, fresh=True)
    if not pack or pack["state"] != "cancelled":
        item = dict(pack or {}, day=day.isoformat(), grade=grade, state="cancelled", reason=reason.strip())
        save_pack(day, grade, item)


@click.command("deci-daily-publish")
@click.argument("manifest", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@with_appcontext
def publish(manifest):
    """Publish a reviewed 4/3/3 pack for one day and grade."""
    try:
        day, grade = publish_pack(json.loads(manifest.read_text(encoding="utf-8-sig")))
        db.session.commit()
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        db.session.rollback()
        raise click.ClickException(str(exc)) from exc
    click.echo(f"已发布 {day.isoformat()} {grade} 年级")


@click.command("deci-daily-cancel")
@click.argument("date")
@click.argument("grade", type=click.IntRange(1, 9))
@click.option("--reason", required=True)
@with_appcontext
def cancel(date, grade, reason):
    """Cancel an unavailable session before any formal completion."""
    try:
        cancel_pack(rules.parse_day(date), grade, reason)
        db.session.commit()
    except ValueError as exc:
        db.session.rollback()
        raise click.ClickException(str(exc)) from exc
    click.echo(f"已取消 {date} {grade} 年级")


@click.command("deci-daily-finalize")
@click.option("--through", help="截止到哪个已结束日期，默认北京时间昨天。")
@with_appcontext
def finalize_command(through):
    """Settle ended daily boards, qualification, champions and wallet payouts."""
    try:
        yesterday = rules.day_at(rules.now_ms()) - timedelta(days=1)
        target = rules.parse_day(through) if through else yesterday
        rules.require(target <= yesterday, "不能提前定榜")
        finalize(target)
    except ValueError as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(f"已处理截至 {target.isoformat()} 的日榜及赛事发奖")
