"""A seven-calendar-day parent view over scored practice and verified completions."""

from datetime import date, datetime, time, timedelta

from flask import g

from ext import db
from . import store as s
from .challenge_progress import edition
from .learning_activity import EVENT, ZONE, animal_attempts, animal_source, day

SOURCES = {"textbook": "教材与词汇练习", "review": "正式复习", "contest": "每日挑战赛", "clinic": "错词专题"}
ABILITIES = {"M": "词义", "F": "音形", "U": "语境", "contrast": "易混词", "derivation": "词族"}


def read(kind, key, low, high, *, numeric=True):
    record = s.DeciRecord
    value = record.value[key].as_integer() if numeric else record.value[key].as_string()
    return db.session.scalars(
        db.select(record.value).where(record.owner == g.owner, record.kind == kind, value >= low, value < high)
    ).all()


def unix(value):
    return int(datetime.combine(value, time.min, tzinfo=ZONE).timestamp())


def rolling_events(first, end):
    low, high = first.isoformat(), end.isoformat()
    result = {(x["source"], x["id"]): x for x in read(EVENT, "day", low, high, numeric=False)}
    begin, finish = unix(first), unix(end)

    # Earlier clients stored course, contest and practice settlement in their own records.
    def fallback(source, identifier, at, correct, total, observed, book_id=None):
        current = day(at)
        if low <= current < high and observed:
            result.setdefault(
                (source, identifier),
                dict(
                    source=source,
                    id=identifier,
                    day=current,
                    correct=correct,
                    total=total,
                    observed=observed,
                    book_id=book_id,
                ),
            )

    for item in read("history", "settled_at", begin, finish):
        mode = item["mode"]
        n = item["total"] if mode != "flash" else 0
        source = item.get("learning_source", "review" if mode == "review" else "textbook")
        fallback(source, item["round_id"], item["settled_at"], item["correct"] if n else 0, n, item["total"])
    for round_ in read("animal_round", "created_at", begin - 86400, finish):
        if round_["state"] == "settled" and round_.get("settled_at") is None:
            entries = [item["submitted_at"] for item in round_["items"] if item.get("submitted_at")]
            at = max(entries, default=round_["created_at"])
            fallback(animal_source(round_), round_["id"], at, **animal_attempts(round_))
    for round_ in read("dc_round", "day", low, high, numeric=False):
        if round_["state"] == "completed":
            item = round_["result"]
            fallback(
                "contest", round_["id"], item["submitted_ms"] // 1000, item["correct"], item["total"], item["total"]
            )
    for item in read("clinic_result", "at", begin, finish):
        detail = item["report"]
        fallback(
            "clinic",
            item.get("id", s.digest([item["plan_id"], item["at"], detail])),
            item["at"],
            detail["correct"],
            detail["total"],
            detail["total"],
        )
    return list(result.values())


def numbers(rows):
    total = sum(row["total"] for row in rows)
    correct = sum(row["correct"] for row in rows)
    return dict(
        rounds=len(rows),
        correct=correct,
        total=total,
        observed=sum(row["observed"] for row in rows),
        accuracy=round(100 * correct / total, 1) if total else None,
    )


def targets(current):
    weak, due, candidates = set(), set(), []
    for unit in s.records("unit_progress"):
        for word, abilities in unit["history"].items():
            for ability, state in abilities.items():
                if state.get("level") == "R0":
                    weak.add(word)
                    candidates.append((state.get("error_at", state.get("last_at", 0)), word, ability, unit))
                elif state.get("due") and state["due"] <= current:
                    due.add(word)
    examples, loaded, seen = [], {}, set()
    for _, identifier, ability, unit in sorted(candidates, key=lambda item: item[0], reverse=True):
        if identifier in seen:
            continue
        ids = (unit["book_id"], unit["unit_id"])
        if ids not in loaded:
            content = edition(*ids)
            loaded[ids] = {w["id"]: w["headword"] for w in content["words"]} if content else {}
        head = loaded[ids].get(identifier)
        if head:
            seen.add(identifier)
            examples.append(dict(word=head, focus=ABILITIES.get(ability, "教材复习")))
        if len(examples) == 6:
            break
    legacy = sorted((row for row in s.records("word") if row.get("wrong")), key=lambda row: (-row["misses"], row["en"]))
    for row in legacy:
        identifier = row["sense_id"]
        weak.add(identifier)
        if identifier not in seen and len(examples) < 6:
            seen.add(identifier)
            examples.append(dict(word=row["en"], focus="生词与错词"))
    return len(weak), len(due - weak), examples


def weekly_report():
    current = date.fromisoformat(day())
    first = current - timedelta(days=6)
    previous = first - timedelta(days=7)
    records = rolling_events(previous, current + timedelta(days=1))
    days = []
    for index in range(7):
        label = (first + timedelta(days=index)).isoformat()
        days.append(dict(day=label, **numbers([row for row in records if row["day"] == label])))
    current_rows = [row for row in records if row["day"] >= first.isoformat()]
    last_rows = [row for row in records if row["day"] < first.isoformat()]
    attendance = {row["day"] for row in s.records("attendance")}
    active = {row["day"] for row in current_rows} | {
        label for label in attendance if first.isoformat() <= label <= current.isoformat()
    }
    last_active = {row["day"] for row in last_rows} | {
        label for label in attendance if previous.isoformat() <= label < first.isoformat()
    }
    kinds = []
    for code, label in SOURCES.items():
        subset = [row for row in current_rows if row["source"] == code]
        if subset:
            kinds.append(dict(id=code, label=label, **numbers(subset)))
    weak, due, examples = targets(current.isoformat())
    advice = []
    if not current_rows:
        advice.append(
            dict(title="先建立一个轻松的开始", text="从当前教材做完一小局，再看下一天想练什么。", route="textbook")
        )
    if weak:
        advice.append(dict(title="先复习薄弱词", text="从词库或教材复测里挑几项，隔天再验证一次。", route="review"))
    if due:
        advice.append(dict(title="处理到期复测", text="用不同题面复测，确认隔天还能记得。", route="review"))
    if current_rows and not advice:
        advice.append(dict(title="保持已形成的节奏", text="继续当前教材，等有到期复测再回头巩固。", route="textbook"))
    return dict(
        start=first.isoformat(),
        end=current.isoformat(),
        **numbers(current_rows),
        active_days=len(active),
        prior_active_days=len(last_active),
        days=days,
        sources=kinds,
        weak_count=weak,
        due_count=due,
        weak_words=examples,
        advice=advice,
        books_count=len({row["book_id"] for row in current_rows if row.get("book_id")}),
    )
