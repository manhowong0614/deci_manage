"""Read-only textbook adapter. Legacy table names and sense IDs remain stable."""

import base64
import binascii
import math

from sqlalchemy import bindparam, inspect, text
from ext import db
from . import store as s

PREFIX = "deyan."
ENTRY_FIELDS = "entry_id, book_id, unit_id, lesson_id, headword, gloss_zh"


def textbook_stage(book_id):
    # The currently imported edition uses explicit school-level tokens in its keys.
    return next((stage for key, stage in (("hs", "senior"), ("ms", "junior")) if key in book_id.split("-")), None)


def textbook_books(stage, term=""):
    if stage not in ("junior", "senior") or not inspect(db.session.connection()).has_table("deyan_vocab_book"):
        return []
    rows = db.session.execute(
        text("""
        SELECT b.book_id, b.title_zh, b.course_type, e.edition_name, e.edition_label, e.edition_code,
               COUNT(w.entry_id) AS word_count
        FROM deyan_vocab_book b
        JOIN deyan_vocab_edition e ON e.edition_code=b.edition_code
        JOIN deyan_vocab_entry w ON w.book_id=b.book_id AND w.is_active=1
        GROUP BY b.book_id, b.title_zh, b.course_type, e.edition_name, e.edition_label, e.edition_code, b.volume_no
        ORDER BY b.course_type, b.volume_no, b.book_id
    """)
    ).mappings()
    return [
        dict(row)
        for row in rows
        if textbook_stage(row["book_id"]) == stage
        and all(
            part in " ".join(str(row[key] or "") for key in ("title_zh", "edition_name", "edition_label")).casefold()
            for part in term.casefold().split()
        )
    ]


def has_entries():
    return inspect(db.session.connection()).has_table("deyan_vocab_entry")


def word(row):
    return dict(
        sense_id=PREFIX + row["entry_id"],
        en=row["headword"],
        zh=row["gloss_zh"] or "",
        entry_id=row["entry_id"],
        book_id=row["book_id"],
        unit_id=row["unit_id"],
        lesson_id=row["lesson_id"],
    )


def find_word(sense_id):
    if not sense_id.startswith(PREFIX) or not has_entries():
        return None
    row = (
        db.session.execute(
            text(f"SELECT {ENTRY_FIELDS} FROM deyan_vocab_entry WHERE entry_id=:key AND is_active=1"),
            {"key": sense_id[len(PREFIX) :]},
        )
        .mappings()
        .first()
    )
    return word(row) if row else None


def word_page(args):
    s.check(has_entries(), "TEXTBOOK_SOURCE_UNAVAILABLE", 503)
    clauses = ["is_active=1"]
    params = {}
    for field in ("book_id", "unit_id"):
        if args.get(field):
            clauses.append(f"{field}=:{field}")
            params[field] = args[field]
    term = args.get("q", "").strip().lower()
    if term:
        params["term"] = "%" + term.replace("!", "!!").replace("%", "!%").replace("_", "!_") + "%"
        clauses.append("(LOWER(headword) LIKE :term ESCAPE '!' OR LOWER(gloss_zh) LIKE :term ESCAPE '!')")
    if args.get("cursor"):
        try:
            last = base64.b64decode(args["cursor"], altchars=b"-_", validate=True).decode()
        except (binascii.Error, ValueError, UnicodeError):
            raise s.Failure("INVALID_CURSOR") from None
        s.check(last.startswith(PREFIX) and last[len(PREFIX) :], "INVALID_CURSOR")
        params["last"] = last[len(PREFIX) :]
        clauses.append("entry_id>:last")
    sql = f"SELECT {ENTRY_FIELDS} FROM deyan_vocab_entry WHERE {' AND '.join(clauses)} ORDER BY entry_id LIMIT 31"
    rows = db.session.execute(text(sql), params).mappings().all()
    items = [word(r) for r in rows[:30]]
    cursor = base64.urlsafe_b64encode(items[-1]["sense_id"].encode()).decode() if len(rows) > 30 else None
    return items, cursor


def books(stage):
    source = textbook_books(stage)
    if not source:
        return []
    books = {
        b["book_id"]: dict(
            id=b["book_id"],
            edition=b["edition_name"],
            grade={"junior": "初中", "senior": "高中"}[stage],
            volume=b["title_zh"],
            course_type=b["course_type"],
            stage=stage,
            version=1,
            units=[],
        )
        for b in source
    }
    query = text("""
        SELECT u.book_id,u.unit_id,u.display_title,u.title_en,u.title_zh,COUNT(e.entry_id) AS n
        FROM deyan_vocab_unit u JOIN deyan_vocab_entry e ON e.book_id=u.book_id AND e.unit_id=u.unit_id
        WHERE u.book_id IN :books AND e.is_active=1
        GROUP BY u.book_id,u.unit_no,u.unit_id,u.display_title,u.title_en,u.title_zh
        ORDER BY u.book_id,u.unit_no,u.unit_id
    """).bindparams(bindparam("books", expanding=True))
    for u in db.session.execute(query, {"books": list(books)}).mappings():
        books[u["book_id"]]["units"].append(
            dict(
                id=u["unit_id"],
                name=u["display_title"] or u["title_en"] or u["title_zh"] or u["unit_id"],
                word_count=u["n"],
                groups=math.ceil(u["n"] / 8),
            )
        )
    return [b for b in books.values() if b["units"]]


def book(book_id):
    stage = textbook_stage(book_id)
    if stage:
        return next((b for b in books(stage) if b["id"] == book_id), None)


def group_words(book_id, unit_id, group):
    rows = db.session.execute(
        text("""
        SELECT e.entry_id,e.book_id,e.unit_id,e.lesson_id,e.headword,e.gloss_zh
        FROM deyan_vocab_entry e
        LEFT JOIN deyan_vocab_lesson l ON l.book_id=e.book_id AND l.unit_id=e.unit_id AND l.lesson_id=e.lesson_id
        WHERE e.book_id=:book AND e.unit_id=:unit AND e.is_active=1
        ORDER BY l.lesson_no,e.lesson_id,e.lesson_entry_no,e.entry_no,e.entry_id
        LIMIT 8 OFFSET :offset
    """),
        {"book": book_id, "unit": unit_id, "offset": 8 * group},
    ).mappings()
    return [word(row) for row in rows]
