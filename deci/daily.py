"""Authenticated daily-contest entry, frozen timed rounds and private reports."""

from collections import Counter
from datetime import timedelta

from flask import current_app, g, request

from . import store as s
from .accounts import money
from .api import endpoint
from .learning_activity import client_reward, stamp_event
from . import daily_rules as rules
from . import daily_settlement as boards


def today():
    return rules.day_at(rules.now_ms())


def stamp(day):
    return day.isoformat()


def parse_day(value):
    try:
        return rules.parse_day(value)
    except (ValueError, TypeError):
        raise s.Failure("INVALID_ACTION") from None


def membership(day):
    return s.get("dc_enrollment", rules.season(day))


def entry_terms(day, player=None):
    if player:
        fee = player["receipt"]["fee"]
        return fee, player.get("refund_days", rules.REFUND_DAYS if fee else 0)
    starts = current_app.config["DECI_DAILY_FREE_FROM"]
    if starts and rules.season(day) >= starts:
        return 0, 0
    return rules.ENTRY_FEE, rules.REFUND_DAYS


def save_membership(day, player, *, roster=False):
    s.put("dc_enrollment", rules.season(day), player)
    if roster:
        public = {k: player[k] for k in ("owner", "alias", "grades")}
        s.put("dc_member", player["owner"], public, owner=rules.season_owner(day))


def pack_available(pack):
    return bool(pack and pack["state"] == "published")


def pointer(day):
    rid = s.get("dc_pointer", stamp(day))
    return round_for(rid) if rid else None


def round_for(id):
    r = s.get("dc_round", id)
    s.check(r, "NOT_FOUND", 404)
    return r


def state(r, now, pack=None):
    if r["state"] != "active":
        return r["state"]
    date = parse_day(r["day"])
    pack = pack if pack is not None else rules.pack_record(date, r["grade"])
    if pack and pack["state"] == "cancelled":
        return "cancelled"
    return "expired" if now >= r["deadline_ms"] else "active"


def contest_calendar(date):
    first, cutoff, last = rules.cycle(date)
    return dict(
        day=stamp(date),
        issue=date.strftime("%Y%m%d"),
        month=rules.season(date),
        phase=rules.phase(date),
        first_day=stamp(first),
        qualification_ends=stamp(cutoff - timedelta(days=1)),
        finals_start=stamp(cutoff),
        last_day=stamp(last),
        refresh_at_ms=rules.midnight(date + timedelta(days=1)),
    )


@endpoint("GET", "/daily")
def daily_home():
    now = rules.now_ms()
    date = rules.day_at(now)
    player = membership(date)
    grade = rules.grade_on(player, date) if player else None
    entered = pointer(date)
    previous = pointer(date - timedelta(days=1))
    pack = rules.pack_record(date, grade) if grade else None
    status = (
        state(entered, rules.now_ms(), pack)
        if entered
        else ("not_enrolled" if player is None else "ready" if pack_available(pack) else "maintenance")
    )
    _, cutoff, last = rules.cycle(date)
    remaining = (last - date).days + 1
    completed = player["completed"] if player else 0
    fee, refund_days = entry_terms(date, player)
    slot = boards.seats(date).get(g.owner)
    season_owner = rules.season_owner(date)
    roster_closed = s.get("dc_seats", "final", owner=season_owner) is not None
    paid = s.get("dc_paid", f"{rules.season(date)}:qualification")
    collection = s.get("dc_collection", "totems", dict(themes=[], rewarded=False))
    range_start = date - timedelta(days=13)
    recent_rounds = {r["day"]: r for r in s.records("dc_round") if range_start.isoformat() <= r["day"] <= stamp(date)}
    recent = []
    for recent_day in rules.days(range_start, date):
        key = stamp(recent_day)
        battle = recent_rounds.get(key)
        outcome = state(battle, rules.now_ms()) if battle else "none"
        if outcome == "completed":
            correct = battle["result"]["correct"]
            outcome = "perfect" if correct == battle["result"]["total"] else "completed" if correct >= 8 else "low"
        recent.append(dict(day=key, status=outcome, id=battle["id"] if battle else None))
    upgrade_day = date + timedelta(days=1)
    pending_grade = next((r for r in player["grades"] if r["from"] > stamp(date)), None) if player else None
    eligibility = (
        "pending"
        if not roster_closed
        else ("not_qualified" if not slot else "qualified" if slot["grade"] == grade else "forfeited")
    )
    return dict(
        **contest_calendar(date),
        server_now_ms=now,
        grade=grade,
        enrolled=player is not None,
        state=status,
        round_id=entered["id"] if entered else None,
        previous_round_id=previous["id"] if previous else None,
        grade_change=pending_grade,
        can_upgrade=bool(grade and (pending_grade["grade"] if pending_grade else grade) < 9 and upgrade_day <= last),
        next_grade_change_forfeits=bool(slot and slot["grade"] == grade and upgrade_day >= cutoff),
        deadline_ms=rules.midnight(date + timedelta(days=1)),
        balance=s.profile()["balance"],
        fee=fee,
        refund_days=refund_days,
        completed_days=completed,
        refund_possible=bool(
            fee and remaining - int(bool(entered and status != "active")) >= max(0, refund_days - completed)
        ),
        refunded=bool(player and player["refunded"]),
        streak=player["streak"] if player else 0,
        shields=player["shields"] if player else 0,
        opportunities_left=int(status == "ready"),
        maintenance_reason=pack.get("reason") if pack else None,
        final_status=eligibility,
        qualification_paid=bool(paid),
        totems=collection["themes"],
        collection_rewarded=collection["rewarded"],
        recent=recent,
        rewards=dict(completion=20, perfect=30),
        inbox_reminder=s.get("inbox_options", "me", {}).get("daily_reminder", True),
    )


@endpoint("POST", "/daily/enroll")
def daily_enroll(body):
    s.check(body["confirm"], "CONFIRM_REQUIRED", 422)
    date = today()
    s.check(body["month"] == rules.season(date), "DAY_CHANGED", 409)
    season_owner = rules.season_owner(date)
    s.lock(season_owner)
    s.check(today() == date, "DAY_CHANGED", 409)
    previous = membership(date)
    if previous:
        return previous["receipt"]
    profile = s.profile()
    fee, refund_days = entry_terms(date)
    money(profile, -fee, f"daily:entry:{rules.season(date)}")
    s.save_profile(profile)
    result = dict(month=rules.season(date), grade=body["grade"], fee=fee, balance=profile["balance"])
    player = dict(
        owner=g.owner,
        alias=f"选手 {s.uid()[:10].upper()}",
        completed=0,
        refunded=False,
        refund_days=refund_days,
        streak=0,
        shields=1,
        last_completion=None,
        grades=[dict(grade=body["grade"], **{"from": stamp(date)})],
        receipt=result,
    )
    save_membership(date, player, roster=True)
    return result


@endpoint("POST", "/daily/grade")
def daily_raise_grade(body):
    s.check(body["confirm"], "CONFIRM_REQUIRED", 422)
    date = today()
    s.check(body["month"] == rules.season(date), "DAY_CHANGED", 409)
    owner = rules.season_owner(date)
    s.lock(owner)
    s.check(today() == date, "DAY_CHANGED", 409)
    current = membership(date)
    s.check(current, "NOT_ENROLLED", 403)
    tomorrow = date + timedelta(days=1)
    _, cutoff, last = rules.cycle(date)
    s.check(tomorrow <= last, "GRADE_CHANGE_CLOSED", 409)
    scheduled = next((row for row in current["grades"] if row["from"] == stamp(tomorrow)), None)
    if scheduled and scheduled["grade"] == body["grade"]:
        return dict(
            grade=scheduled["grade"],
            effective_day=stamp(tomorrow),
            forfeits_final=scheduled.get("forfeits_final", False),
        )
    s.check(
        body["grade"] > (scheduled["grade"] if scheduled else rules.grade_on(current, date)), "GRADE_CAN_ONLY_RISE", 409
    )
    roster = rules.current_record("dc_seats", "final", owner=owner) or {}
    slot = roster.get(g.owner)
    forfeits = bool(slot and slot["grade"] == rules.grade_on(current, date) and tomorrow >= cutoff)
    s.check(not forfeits or body.get("accept_forfeit"), "FINAL_FORFEIT_CONFIRM", 409)
    change = dict(grade=body["grade"], **{"from": stamp(tomorrow)}, forfeits_final=forfeits)
    if scheduled:
        current["grades"].remove(scheduled)
    current["grades"].append(change)
    save_membership(date, current, roster=True)
    return dict(grade=change["grade"], effective_day=stamp(tomorrow), forfeits_final=forfeits)


def media(pack):
    return [dict(id=q["id"], url=q["audio_url"]) for q in pack["questions"] if q["kind"] == "listening"]


@endpoint("GET", "/daily/preflight")
def daily_preflight():
    date = today()
    player = membership(date)
    s.check(player, "NOT_ENROLLED", 403)
    current = pointer(date)
    s.check(not current, "DAILY_ALREADY_STARTED", 409, round_id=current["id"] if current else None)
    grade = rules.grade_on(player, date)
    pack = rules.pack_record(date, grade)
    s.check(pack_available(pack), "DAILY_MAINTENANCE", 409)
    return dict(day=stamp(date), grade=grade, version=pack["version"], total=10, audio=media(pack))


def question_view(q):
    item = {k: q[k] for k in ("id", "kind", "headword", "phonetics", "options", "audio_url", "gloss") if k in q}
    if q["kind"] == "spelling":
        item["length"] = len(q["answer"])
        item["keys"] = [dict(id=str(i), letter=letter) for i, letter in enumerate(q["keys"])]
    return item


def report(r, current_state, *, wrong_only=False):
    answers = []
    complete = current_state == "completed"
    for q, a in zip(r["questions"], r["answers"]):
        if wrong_only and a["correct"]:
            continue
        row = dict(question=question_view(q), submitted=a["display"], elapsed_ms=a["elapsed_ms"])
        if complete:
            correct = (
                q["answer"]
                if q["kind"] == "spelling"
                else next(o["label"] for o in q["options"] if o["id"] == q["answer"])
            )
            row.update(correct=a["correct"], solution=correct, explanation=q["explanation"], word_id=q["word_id"])
        answers.append(row)
    return answers


def view(r, *, wrong_only=False, include_review=False):
    now = rules.now_ms()
    status = state(r, now)
    out = {k: r[k] for k in ("id", "day", "grade", "version", "started_ms", "deadline_ms")}
    out.update(
        state=status,
        total=10,
        answered=len(r["answers"]),
        server_now_ms=now,
        question=None,
        next_pending=False,
        result=r.get("result"),
    )
    if status == "active":
        out["next_pending"] = r["opened_ms"] is None
        if not out["next_pending"]:
            out["question"] = question_view(r["questions"][len(r["answers"])])
            out["question"]["played"] = r["played"]
            out["question_opened_ms"] = r["opened_ms"]
    if status == "completed":
        ranks, rank_state = boards.live_day(parse_day(r["day"]), r["grade"])
        row = next((entry for entry in ranks if entry["round_id"] == r["id"]), None)
        out["ranking"] = dict(
            state=rank_state,
            rank=row["rank"] if row else None,
            stars=row["stars"] if row and rank_state == "settled" else None,
            reason=None if row else "below_threshold",
        )
    if include_review and status != "active":
        out["review"] = report(r, status, wrong_only=wrong_only)
    return out


@endpoint("POST", "/daily/rounds")
def daily_start(body):
    date = today()
    s.check(body["day"] == stamp(date), "DAY_CHANGED", 409)
    current = pointer(date)
    if current:
        return view(current)
    player = membership(date)
    s.check(player, "NOT_ENROLLED", 403)
    grade = rules.grade_on(player, date)
    s.lock(rules.board_owner(date, grade))
    s.check(today() == date, "DAY_CHANGED", 409)
    pack = rules.pack_record(date, grade, fresh=True)
    s.check(pack_available(pack), "DAILY_MAINTENANCE", 409)
    s.check(body["version"] == pack["version"] and body["grade"] == grade, "DAILY_PACK_CHANGED", 409)
    required = {item["id"] for item in media(pack)}
    s.check(set(body["media_ready"]) == required and len(body["media_ready"]) == len(required), "AUDIO_NOT_READY", 409)
    now = rules.now_ms()
    deadline = rules.midnight(date + timedelta(days=1))
    s.check(now < deadline, "DAY_CHANGED", 409)
    rid = s.uid()
    r = dict(
        id=rid,
        day=stamp(date),
        grade=grade,
        version=pack["version"],
        state="active",
        started_ms=now,
        deadline_ms=deadline,
        opened_ms=now,
        played=False,
        questions=pack["questions"],
        answers=[],
    )
    s.put("dc_round", rid, r)
    s.put("dc_pointer", stamp(date), rid)
    return view(r)


@endpoint("GET", "/daily/rounds/{id}")
def daily_get_round(id):
    r = round_for(id)
    wrong = request.args.get("filter") == "wrong"
    s.check(not wrong or r["state"] == "completed", "WRONG_STATE", 409)
    return view(r, wrong_only=wrong, include_review=True)


def active_question(r):
    s.check(state(r, rules.now_ms()) == "active", "WRONG_STATE", 409)
    return r["questions"][len(r["answers"])]


@endpoint("POST", "/daily/rounds/{id}/ready")
def daily_ready(body, id):
    r = round_for(id)
    active_question(r)
    s.check(len(r["answers"]) + 1 == body["number"], "WRONG_STATE", 409)
    if r["opened_ms"] is None:
        r["opened_ms"] = rules.now_ms()
        r["played"] = False
        s.put("dc_round", id, r)
    return view(r)


@endpoint("POST", "/daily/rounds/{id}/played")
def daily_played(body, id):
    r = round_for(id)
    q = active_question(r)
    s.check(
        r["opened_ms"] is not None and q["id"] == body["question_id"] and q["kind"] == "listening", "WRONG_STATE", 409
    )
    if not r["played"]:
        r["played"] = True
        s.put("dc_round", id, r)
    return view(r)


def judge(q, body, played):
    if q["kind"] == "spelling":
        keys = body.get("keys")
        s.check(keys and "choice_id" not in body and len(keys) == len(q["answer"]) and len(set(keys)) == len(keys))
        available = {str(i): k for i, k in enumerate(q["keys"])}
        s.check(all(k in available for k in keys))
        display = "".join(available[k] for k in keys)
        return display.casefold() == q["answer"], display
    s.check("keys" not in body)
    options = {o["id"]: o["label"] for o in q["options"]}
    choice = body.get("choice_id")
    s.check(choice in options)
    if q["kind"] == "listening":
        s.check(played, "AUDIO_NOT_PLAYED", 409)
    return choice == q["answer"], options[choice]


def advance_streak(player, date):
    last = parse_day(player["last_completion"]) if player["last_completion"] else None
    gaps = 0
    if last:
        for day in rules.days(last + timedelta(days=1), date - timedelta(days=1)):
            grade = rules.grade_on(player, day)
            # Missing and officially cancelled packs do not break continuity.
            gaps += int(pack_available(rules.pack_record(day, grade)))
    shield_used = gaps == 1 and bool(player["shields"])
    if shield_used:
        player["shields"] -= 1
    player["streak"] = player["streak"] + 1 if gaps == 0 or shield_used else 1
    player["last_completion"] = stamp(date)
    return shield_used


def finish(r, now):
    date = parse_day(r["day"])
    player = membership(date)
    correct = sum(a["correct"] for a in r["answers"])
    elapsed = max(0, now - r["started_ms"])
    seconds = sum(a["correct"] and a["elapsed_ms"] <= 3000 for a in r["answers"])
    profile = s.profile()
    amount = dict(completion=20, perfect=30 if correct == 10 else 0, refund=0)
    money(profile, amount["completion"], f"daily:completion:{r['day']}")
    money(profile, amount["perfect"], f"daily:perfect:{r['day']}")
    shield_used = advance_streak(player, date)
    player["completed"] += 1
    fee, refund_days = entry_terms(date, player)
    if fee and player["completed"] >= refund_days and not player["refunded"]:
        amount["refund"] = fee
        money(profile, amount["refund"], f"daily:refund:{rules.season(date)}")
        player["refunded"] = True
    check_in = stamp_event(profile, "contest", r["id"], now // 1000, correct=correct, total=10, observed=10)
    s.save_profile(profile)
    save_membership(date, player)
    r.update(state="completed", submitted_ms=now, opened_ms=None)
    r["result"] = dict(
        correct=correct,
        total=10,
        elapsed_ms=elapsed,
        submitted_ms=now,
        fast_correct=seconds,
        royal=correct == 10 and seconds == 10,
        rewards=amount,
        check_in=check_in,
        wallet=client_reward(profile, amount["completion"] + amount["perfect"]),
        balance=profile["balance"],
        completed_days=player["completed"],
        refunded=player["refunded"],
        streak=player["streak"],
        shields=player["shields"],
        shield_used=shield_used,
    )
    owner = rules.board_owner(date, r["grade"])
    s.put("dc_completion", g.owner, dict(round_id=r["id"]), owner=owner)
    if correct >= 8:
        score = dict(
            owner=g.owner,
            alias=player["alias"],
            correct=correct,
            elapsed_ms=elapsed,
            submitted_ms=now,
            round_id=r["id"],
        )
        s.put("dc_score", g.owner, score, owner=owner)


@endpoint("POST", "/daily/rounds/{id}/answers")
def daily_answer(body, id):
    r = round_for(id)
    fingerprint = s.digest(body)
    old = next((a for a in r["answers"] if a["submission_id"] == body["submission_id"]), None)
    if old:
        s.check(old["hash"] == fingerprint, "KEY_REUSED", 409)
        return view(r)
    q = active_question(r)
    s.check(r["opened_ms"] is not None and q["id"] == body["question_id"], "WRONG_STATE", 409)
    correct, display = judge(q, body, r["played"])
    date = parse_day(r["day"])
    final = len(r["answers"]) == 9
    if final:
        s.lock(rules.board_owner(date, r["grade"]))
    now = rules.now_ms()
    pack = rules.pack_record(date, r["grade"], fresh=final)
    s.check(now < r["deadline_ms"] and pack_available(pack), "WRONG_STATE", 409)
    r["answers"].append(
        dict(
            submission_id=body["submission_id"],
            hash=fingerprint,
            display=display,
            correct=correct,
            elapsed_ms=max(0, now - r["opened_ms"]),
        )
    )
    r.update(opened_ms=None, played=False)
    if final:
        finish(r, now)
    s.put("dc_round", id, r)
    return view(r)


@endpoint("POST", "/daily/rounds/{id}/abandon")
def daily_abandon(body, id):
    s.check(body["confirm"], "CONFIRM_REQUIRED", 422)
    r = round_for(id)
    status = state(r, rules.now_ms())
    if status == "active":
        r["state"] = "abandoned"
        s.put("dc_round", id, r)
    elif status == "completed":
        raise s.Failure("WRONG_STATE", 409)
    return view(r)


@endpoint("POST", "/daily/rounds/{id}/share")
def daily_share(body, id):
    r = round_for(id)
    s.check(r["state"] == "completed", "WRONG_STATE", 409)
    result = r["result"]
    return dict(
        day=r["day"],
        grade=r["grade"],
        title="得词每日挑战赛",
        correct=result["correct"] if body.get("score") else None,
        elapsed_ms=result["elapsed_ms"] if body.get("time") else None,
    )


@endpoint("GET", "/daily/history")
def daily_history():
    current = today()
    requested = request.args.get("month", rules.season(current))
    date = parse_day(requested + "-01")
    s.check(date <= current, "INVALID_ACTION")
    rounds = [r for r in s.records("dc_round") if r["day"][:7] == requested]
    return dict(
        month=requested,
        items=[
            dict(id=r["id"], day=r["day"], grade=r["grade"], state=state(r, rules.now_ms()), result=r.get("result"))
            for r in sorted(rounds, key=lambda x: x["day"], reverse=True)
        ],
    )


def public_row(r, *, dated=False, settled=False):
    allowed = ("rank", "alias", "correct", "elapsed_ms", "eligible", "projection_rank")
    out = {k: r[k] for k in allowed if k in r}
    if dated:
        out.update(stars=r["stars"] if settled else None, projected_stars=None if settled else r["stars"])
    else:
        out["stars"] = r["stars"]
    return out


@endpoint("GET", "/daily/boards")
def daily_leaderboard():
    current = today()
    date = parse_day(request.args.get("day", stamp(current)))
    player = membership(date)
    default = rules.grade_on(player, date) if player else None
    grade = int(request.args.get("grade", default or 1))
    scope = request.args.get("scope", "day")
    s.check(date <= current, "INVALID_ACTION")
    owner = rules.season_owner(date)
    assigned = s.get("dc_seats", "final", owner=owner)
    champions = s.get("dc_champions", "final", owner=owner)
    slot = (assigned or {}).get(g.owner)
    cutoff = rules.cycle(date)[1]
    last = rules.cycle(date)[2]
    daily = scope in ("day", "final_day")
    if daily:
        if scope == "final_day":
            s.check(rules.phase(date) == "final", "WRONG_STATE", 409)
        rows, board_state = boards.live_day(date, grade, final=scope == "final_day")
        limit = 100
    else:
        final = scope == "final"
        rows = boards.stage_rows(date, grade, final=final)
        roster = boards.enrollments(date)
        query_day = min(current, last)
        if final:
            rows = [
                row
                for row in rows
                if row["owner"] in roster and rules.grade_on(roster[row["owner"]], query_day) == grade
            ]
            for index, row in enumerate(rows, 1):
                row["rank"] = index
        else:
            eligible_count = 0
            for row in rows:
                if assigned is not None:
                    eligible = (assigned.get(row["owner"]) or {}).get("grade") == grade
                    projected = (assigned.get(row["owner"]) or {}).get("rank") if eligible else None
                else:
                    eligible = row["owner"] in roster and rules.grade_on(roster[row["owner"]], query_day) == grade
                    eligible_count += int(eligible)
                    projected = eligible_count if eligible else None
                row.update(eligible=eligible, projection_rank=projected)
        board_state = (
            ("settled" if champions is not None else "provisional")
            if final
            else ("settled" if assigned is not None else "provisional")
        )
        limit = 30 if final else 100
    own = next((row for row in rows if row["owner"] == g.owner), None)
    current_round = pointer(date) if daily else None
    reason = None
    if daily and own is None:
        if not current_round or current_round["grade"] != grade or current_round["state"] != "completed":
            reason = "no_completed_score"
        elif current_round["result"]["correct"] < 8:
            reason = "below_threshold"
        elif scope == "final_day":
            reason = "not_qualified"
    settled = board_state == "settled"
    champion = (champions or {}).get(str(grade))
    threshold = next((public_row(r) for r in rows if r.get("projection_rank") == 30), None)
    calendar = (
        []
        if scope != "final"
        else [
            dict(day=stamp(d), state="upcoming" if d > current else boards.live_day(d, grade, final=True)[1])
            for d in rules.days(cutoff, last)
        ]
    )
    return dict(
        **contest_calendar(date),
        grade=grade,
        scope=scope,
        state=board_state,
        qualification_limit=30,
        qualification_line=threshold,
        qualified=bool(
            slot and slot["grade"] == grade and (not player or rules.grade_on(player, min(current, last)) == grade)
        ),
        champion=public_row(champion) if champion else None,
        items=[public_row(row, dated=daily, settled=settled) for row in rows[:limit]],
        me=public_row(own, dated=daily, settled=settled) if own else None,
        reason=reason,
        calendar=calendar,
    )
