"""Application-managed phonics index. Never do DDL or generate plans on a student request."""

from collections import Counter
import json
from pathlib import Path
import sqlite3

import click
from flask.cli import with_appcontext

from . import phonics as ph
from .course_mysql import MySQLCourseConnection, mysql_course_database

SCHEMA = Path(__file__).resolve().parents[1] / "migrations" / "20261216_deci_phonics.sql"
COLUMNS = "id,word,locale,variant,source_ipa,source_name,ipa,status,reason,version,reviewer".split(",")


def install(conn):
    sql = SCHEMA.read_text("utf8")
    if isinstance(conn, sqlite3.Connection):
        sql = sql.replace(" ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin", "")
    for command in sql.split(";"):
        if command.strip():
            conn.execute(command.strip())


def batch(conn, table, fields, rows):
    if not rows:
        return
    sql = f"INSERT INTO {table} ({fields}) VALUES ({','.join('?' for _ in rows[0])})"
    if isinstance(conn, sqlite3.Connection):
        conn.executemany(sql, rows)
    else:
        conn.insert_many(sql, rows)


def seeds(conn):
    for table, fields, items in [
        ("deci_phonics_rule", "id,label,difficulty", [(k, *v) for k, v in ph.RULES.items()]),
        ("deci_phoneme", "id,ipa,clip_key,tip", [(k, v, "ph-" + k, ph.TIPS[k]) for k, v in ph.PHONES.items()]),
    ]:
        have = {r[0]: tuple(r) for r in conn.execute(f"SELECT {fields} FROM {table}")}
        batch(conn, table, fields, [row for row in items if row[0] not in have])
        for row in items:
            if row[0] in have and have[row[0]] != row:
                updates = ",".join(f"{f}=?" for f in fields.split(",")[1:])
                conn.execute(f"UPDATE {table} SET {updates} WHERE id=?", (*row[1:], row[0]))


def sources(conn, book=None):
    where = "AND t.edition_id=?" if book else ""
    rows = conn.execute(
        f"""SELECT f.id,f.surface,p.ipa,p.locale,p.variant,t.edition_id
        FROM deci_target_form f JOIN deci_learning_target t ON f.target_id=t.id
        LEFT JOIN deci_form_phonetic p ON p.form_id=f.id AND p.notation='IPA'
        WHERE f.kind='head' AND t.kind='vocabulary' {where}
        ORDER BY f.id,(p.locale='en-US') DESC,p.variant,p.locale""",
        (book,) if book else (),
    )
    last = None
    for form, word, ipa, locale, variant, edition in rows:
        if form == last:
            continue
        last = form
        args = (word, ipa or "", locale or "", variant or "")
        yield form, ph.source_key(*args), args, edition


def load(conn, table, field, keys, columns="*"):
    ids = list(set(keys))
    for i in range(0, len(ids), 400):
        chunk = ids[i : i + 400]
        marks = ",".join("?" for _ in chunk)
        yield from conn.execute(f"SELECT {columns} FROM {table} WHERE {field} IN ({marks})", chunk)


def persist(conn, rows, existing):
    added, segments = [], []
    for row in rows:
        key = row["id"]
        values = tuple(row[k] for k in COLUMNS)
        if key in existing:
            conn.execute("DELETE FROM deci_phonics_segment WHERE plan_id=?", (key,))
            fields = ",".join(f"{k}=?" for k in COLUMNS[1:])
            conn.execute(f"UPDATE deci_word_phonics SET {fields} WHERE id=?", (*values[1:], key))
        else:
            added.append(values)
        for i, part in enumerate(row["parts"]):
            segments.append(
                (key, i, part["rule"], part["letter"], json.dumps(part["positions"]), json.dumps(part["phones"]))
            )
    batch(conn, "deci_word_phonics", ",".join(COLUMNS), added)
    batch(conn, "deci_phonics_segment", "plan_id,seq,rule_id,grapheme,positions_json,phones_json", segments)


def rebuild(conn, book=None, *, write=True, pending=None):
    materials = list(sources(conn, book))
    plans = {key: args for _, key, args, _ in materials}
    previous = {}
    installed = (
        conn.has_table("deci_word_phonics")
        if isinstance(conn, MySQLCourseConnection)
        else bool(conn.execute("SELECT 1 FROM sqlite_master WHERE name='deci_word_phonics'").fetchone())
    )
    if installed:
        previous = {r["id"]: dict(r) for r in load(conn, "deci_word_phonics", "id", plans)}
    updates = []
    rows = {}
    for key, args in plans.items():
        old = previous.get(key)
        if old and (old["status"] in ("approved", "rejected") or old["version"] == ph.VERSION):
            rows[key] = old
        else:
            rows[key] = ph.generate(*args)
            updates.append(rows[key])
    if write:
        if not installed and isinstance(conn, sqlite3.Connection):
            install(conn)
        seeds(conn)
        persist(conn, updates, previous)
    if pending is not None:
        to_check = {k: dict(r, forms=[]) for k, r in rows.items() if r["status"] == "review"}
        for form, key, _, edition in materials:
            if key in to_check:
                to_check[key]["forms"].append({"book": edition, "form_id": form})
        pending.extend(to_check.values())
    forms = Counter(rows[k]["status"] for _, k, _, _ in materials)
    books = {edition for _, _, _, edition in materials}
    ready = {edition for _, k, _, edition in materials if rows[k]["status"] in ("verified", "approved")}
    return dict(
        books=len(books),
        books_with_plans=len(ready),
        forms=len(materials),
        shared_plans=len(rows),
        changed=len(updates),
        status=dict(forms),
        reasons=dict(Counter(r["reason"] for r in rows.values() if r["status"] == "review")),
    )


def sync_edition(conn, book):
    # Older capture paths use CaptureWrites. A read flushes the pending parent rows.
    if hasattr(conn, "pending"):
        conn.execute("SELECT 1")
        conn = conn.connection
    return rebuild(conn, book)


def review(conn, changes):
    """Only update pending plans. A reviewer must supply full positions and attested IPA."""
    rows = []
    for change in changes:
        key = change["id"]
        source = conn.execute("SELECT * FROM deci_word_phonics WHERE id=?", (key,)).fetchone()
        if not source or source["status"] != "review" or key in [r["id"] for r in rows]:
            raise ValueError("Expected a unique pending plan")
        row = dict(source)
        reviewer = change["reviewer"].strip()
        if not reviewer or len(reviewer) > 96:
            raise ValueError("Missing reviewer")
        row.update(reviewer=reviewer, parts=[], status="rejected")
        if change["status"] == "approved":
            if row["reason"] == "ambiguous" and not row["source_ipa"]:
                raise ValueError("Resolve the reading on the source form before approving a shared heteronym")
            ipa = change["ipa"]
            phones = tuple(k for p in change["parts"] for k in p["phones"])
            if (
                not ph.validate(row["word"], phones, change["parts"])
                or "".join(ph.PHONES[k] for k in phones) != ipa
                or (row["source_ipa"] and ph.parse_ipa(row["source_ipa"]) != phones)
            ):
                raise ValueError("Reviewed spelling or IPA does not match the source")
            row.update(status="approved", reason="", source_name="manual", ipa=ipa, parts=change["parts"])
        elif change["status"] != "rejected":
            raise ValueError("Expected approved or rejected")
        rows.append(row)
    persist(conn, rows, {r["id"] for r in rows})


@click.command("course-phonics")
@click.option("--apply", is_flag=True, help="Install missing tables and backfill plans. Default is read-only.")
@click.option("--book", help="Limit indexing to this edition.")
@click.option("--pending", type=click.Path(path_type=Path), help="Export pending plans to a new JSON file.")
@click.option("--review", "decisions", type=click.File("r", encoding="utf8"), help="Apply checked JSON decisions.")
@with_appcontext
def command(apply, book, pending, decisions):
    from ext import db

    if db.engine.dialect.name != "mysql":
        raise click.ClickException("The configured course database must be MySQL.")
    if decisions and (not apply or book):
        raise click.ClickException("Review decisions change shared plans. Use --apply without --book.")
    if apply:
        with db.engine.begin() as sql:
            install(MySQLCourseConnection(sql))
    out = []
    with mysql_course_database(db.engine, write=apply) as conn:
        if decisions:
            review(conn, json.load(decisions))
        result = rebuild(conn, book, write=apply, pending=out if pending else None)
    if pending:
        with pending.open("x", encoding="utf8") as fp:
            json.dump(out, fp, ensure_ascii=False, indent=2)
    click.echo(json.dumps(result, ensure_ascii=False))
