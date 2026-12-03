"""Calendar, content validation, scoring order and storage keys for the daily contest."""

from calendar import monthrange
from collections import Counter
from datetime import date, datetime, time, timedelta
import re
from time import time_ns
from zoneinfo import ZoneInfo

from . import store as s
from .challenge_bank import media_url

ZONE = ZoneInfo("Asia/Shanghai")
GRADES = range(1, 10)
PACKS = "daily:content"
AWARDS = "daily:awards"
ENTRY_FEE = 500
REFUND_DAYS = 12
FORMAT = {"meaning": 4, "listening": 3, "spelling": 3}


def now_ms():
    return time_ns() // 1_000_000


def day_at(ms):
    return datetime.fromtimestamp(ms / 1000, ZONE).date()


def midnight(day):
    return int(datetime.combine(day, time.min, ZONE).timestamp()) * 1000


def parse_day(value):
    day = date.fromisoformat(value)
    if value != day.isoformat():
        raise ValueError("日期须为 YYYY-MM-DD")
    return day


def cycle(day):
    first = day.replace(day=1)
    last = day.replace(day=monthrange(day.year, day.month)[1])
    return first, last - timedelta(days=6), last


def days(first, last):
    return (first + timedelta(days=i) for i in range((last - first).days + 1))


def phase(day):
    return "final" if day >= cycle(day)[1] else "qualifying"


def season(day):
    return day.strftime("%Y-%m")


def season_owner(day):
    return "daily:season:" + season(day)


def board_owner(day, grade):
    return f"daily:day:{day.isoformat()}:{grade}"


def grade_on(membership, day):
    stamp = day.isoformat()
    return next((x["grade"] for x in reversed(membership["grades"]) if x["from"] <= stamp), None)


def require(condition, explanation):
    if not condition:
        raise ValueError(explanation)


def text(value, size=400):
    return isinstance(value, str) and 1 <= len(value.strip()) <= size


def review_pack(pack):
    """Only publish complete, explicitly reviewed packs with disjoint targets."""
    require(
        isinstance(pack, dict) and set(pack) == {"day", "grade", "version", "reviewed", "questions"},
        "题包含未声明字段或缺少必填字段",
    )
    parse_day(pack["day"])
    require(type(pack["grade"]) is int and pack["grade"] in GRADES, "年级须为 1–9")
    require(pack["reviewed"] is True and text(pack["version"], 80), "须确认审校并填写版本")
    questions = pack["questions"]
    require(isinstance(questions, list) and len(questions) == 10, "每日赛固定为 10 题")
    require(Counter(q["kind"] for q in questions) == FORMAT, "题量比例须为选择 4、听音 3、拼写 3")
    ids, targets = set(), set()
    for q in questions:
        common = {"id", "kind", "word_id", "sense", "answer", "explanation"}
        fields = {
            "meaning": {"headword", "phonetics", "options"},
            "listening": {"audio_url", "options"},
            "spelling": {"gloss", "phonetics", "keys"},
        }[q["kind"]]
        require(set(q) == common | fields, "题面字段不符合当前题型")
        require(
            all(text(q[k], 80) for k in ("id", "word_id")) and text(q["sense"]) and text(q["explanation"], 1500),
            "缺少题面标识、义项或解析",
        )
        require(q["id"] not in ids and q["word_id"].casefold() not in targets, "题包不得重复题目或目标词")
        ids.add(q["id"])
        targets.add(q["word_id"].casefold())
        if q["kind"] == "spelling":
            answer, keys = q["answer"], q["keys"]
            require(isinstance(answer, str) and re.fullmatch("[a-z]{2,24}", answer), "拼写答案仅允许单个英文词")
            require(
                isinstance(keys, list)
                and len(answer) <= len(keys) <= 30
                and all(isinstance(k, str) and re.fullmatch("[a-z]", k) for k in keys),
                "候选键须为独立的小写字母",
            )
            require(not (Counter(answer) - Counter(keys)), "键盘无法组成答案")
            require(text(q["phonetics"]) and text(q["gloss"]), "拼写须提供中文释义和音标")
        else:
            options = q["options"]
            require(
                isinstance(options, list)
                and len(options) == 4
                and all(
                    isinstance(o, dict) and set(o) == {"id", "label"} and text(o["id"], 80) and text(o["label"])
                    for o in options
                ),
                "选择题须有四个完整候选",
            )
            require(
                len({o["id"] for o in options}) == len({o["label"].strip().casefold() for o in options}) == 4
                and q["answer"] in {o["id"] for o in options},
                "候选和正确键须唯一",
            )
            if q["kind"] == "meaning":
                require(text(q["headword"]) and text(q["phonetics"]), "词义选择须提供英文和音标")
            else:
                require(
                    media_url(q["audio_url"])
                    and all(re.fullmatch(r"[A-Za-z][A-Za-z' -]*", o["label"]) for o in options),
                    "听音须提供有效音频和英文候选",
                )


def stars(rank):
    if rank <= 1:
        return 10
    if rank <= 3:
        return 8
    if rank <= 10:
        return 5
    if rank <= 30:
        return 3
    return int(rank <= 100)


def day_order(row):
    return -row["correct"], row["elapsed_ms"], row["submitted_ms"], row["round_id"]


def stage_order(row):
    return -row["stars"], -row["correct"], row["elapsed_ms"], row["first_ms"], int(row["owner"].split(":")[1])


def pack_key(day, grade):
    return [day.isoformat(), grade]


def pack_record(day, grade, *, fresh=False):
    getter = current_record if fresh else s.get
    return getter("dc_pack", pack_key(day, grade), owner=PACKS)


def current_record(kind, key, *, owner):
    """Read the latest committed row while holding its day or queue lock."""
    from ext import db

    query = (
        db.select(s.DeciRecord.value)
        .where(s.DeciRecord.owner == owner, s.DeciRecord.kind == kind, s.DeciRecord.digest == s.digest(key))
        .with_for_update()
    )
    return db.session.scalar(query)
