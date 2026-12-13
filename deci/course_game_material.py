"""Practice material indexed by a formally imported textbook edition."""

from contextlib import contextmanager
import json
import re

from ext import db
from .course_lab import media_url
from .course_mysql import mysql_course_database
from .course_route_books import bookshelf
from .course_difficulty import stage_key


@contextmanager
def practice_database():
    if db.engine.dialect.name != 'mysql':
        yield None
        return
    with mysql_course_database(db.engine) as conn:
        yield conn if conn.has_table('deci_course_edition') else None


def practice_books(conn):
    return [dict(**book, level=stage_key(book['stage'])) for book in bookshelf(conn)] if conn else []


def american_phonetics():
    with practice_database() as conn:
        if conn:
            yield from conn.execute('''SELECT DISTINCT f.surface, p.ipa FROM deci_target_form f
                JOIN deci_form_phonetic p ON p.form_id=f.id
                WHERE p.locale='en-US' AND p.notation='IPA' ''')


def course_words(conn, book, include_phrases=False):
    rows = conn.execute('''SELECT t.id, f.id AS form_id, f.surface AS line, f.surface AS headword,
        s.meaning_zh AS clue, lt.id AS lesson_target_id, u.id AS unit_id, l.id AS lesson_id, u.unit_no, l.lesson_no,
        (SELECT p.ipa FROM deci_form_phonetic p WHERE p.form_id=f.id AND p.notation='IPA'
         ORDER BY (p.locale='en-US') DESC,p.variant LIMIT 1) AS phonetic_us,
        (SELECT r.asset_id FROM deci_content_recording r WHERE r.form_id=f.id AND r.pace='natural'
         ORDER BY (r.locale='en-US') DESC,r.id LIMIT 1) AS asset_id
        FROM deci_learning_target t JOIN deci_target_form f ON f.target_id=t.id AND f.kind='head'
        JOIN deci_target_sense s ON s.target_id=t.id AND s.order_no=1
        JOIN deci_lesson_target lt ON lt.target_id=t.id AND lt.role='core'
        JOIN deci_course_lesson l ON l.id=lt.lesson_id
        JOIN deci_course_unit u ON u.id=l.unit_id AND u.edition_id=t.edition_id
        WHERE t.edition_id=? AND (t.kind='vocabulary' OR (? AND t.kind='phrase'))
        ORDER BY u.unit_no,l.lesson_no,lt.order_no,t.id,f.id''', (book, include_phrases))
    return [dict(row, audio=media_url(row['asset_id'])) for row in rows]


def course_material(conn, kind, book, *, lesson=None, vocabulary=None, earlier_units=(), lesson_scope=None):
    if not conn:
        return []
    def in_scope(row):
        if lesson_scope is not None:
            return (row['unit_id'], row['lesson_no']) in lesson_scope
        return (row['unit_id'] in earlier_units or
                (row['unit_id'] == lesson['unit_id'] and
                 isinstance(row['lesson_no'], int) and row['lesson_no'] <= lesson['lesson_no']))
    words = course_words(conn, book) if vocabulary is None else vocabulary
    if lesson or lesson_scope is not None:
        words = [row for row in words if in_scope(row)]
    if kind == 'word':
        return words
    if not conn.has_table('deci_course_practice_text'):
        return []
    text = [dict(row, audio=media_url(row['asset_id'])) for row in conn.execute('''
        SELECT t.id,t.text_en AS line,t.text_zh AS clue,t.asset_id,e.locator_json,
        (SELECT p.unit_id FROM deci_course_source_page p WHERE p.evidence_id=e.id AND p.edition_id=t.edition_id LIMIT 1) AS unit_id
        FROM deci_course_practice_text t JOIN deci_content_evidence e ON e.id=t.evidence_id
        WHERE t.edition_id=? AND t.kind=? ORDER BY e.file_page,t.id''', (book, kind))]
    for row in text:
        row['lesson_no'] = json.loads(row.pop('locator_json')).get('lesson_no')
    if lesson or lesson_scope is not None:
        text = [row for row in text if in_scope(row)]
    known = {row['line'].casefold() for row in words}
    for row in text:
        tokens = re.findall(r"[a-z]+(?:[-'][a-z]+)*", row['line'].casefold())
        row['headwords'] = tuple(dict.fromkeys(word for word in sorted(tokens, key=len, reverse=True) if word in known))
        row['headword'] = next(iter(row['headwords']), '')
    return text


def round_level(value):
    return int(value) if re.fullmatch(r'[1-6]', str(value)) else 1


def round_question_count(level):
    return 4 + level
