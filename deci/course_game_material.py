"""Practice material indexed by a formally imported textbook edition."""

from contextlib import contextmanager
import json
import re

from ext import db
from .course_lab import media_url
from .course_mysql import mysql_course_database
from .course_route_books import bookshelf
from .course_difficulty import stage_key
from .course_approval import approved, approved_targets, allowed, links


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


def first_sense_part(locator):
    evidence = json.loads(locator or '{}')
    parts = evidence.get('sense_pos')
    part = parts[0] if isinstance(parts, list) and parts else evidence.get('pos')
    return part if isinstance(part, str) else ''


def course_words(conn, book, include_phrases=False, *, include_review=False):
    return _word_rows(conn, approved(conn, book), 't.edition_id=?', [book], include_phrases, include_review)


def dictionary_words(conn, target_ids):
    if not target_ids:
        return []
    release = approved_targets(conn, target_ids)
    if not release:
        return []
    scope = 't.id IN (' + ','.join('?' for _ in release) + ')'
    return _word_rows(conn, release, scope, list(release), True, False)


def _word_rows(conn, release, scope, params, include_phrases, include_review):
    sql = f'''SELECT t.id, f.id AS form_id, f.surface AS line, f.surface AS headword,
        e.id AS proof_id, e.file_page, lt.role,
        s.meaning_zh AS clue, e.locator_json, lt.id AS lesson_target_id, u.id AS unit_id, l.id AS lesson_id, u.unit_no, l.lesson_no,
        (SELECT p.ipa FROM deci_form_phonetic p WHERE p.form_id=f.id AND p.notation='IPA'
         ORDER BY (p.locale='en-US') DESC,p.variant LIMIT 1) AS phonetic_us,
        (SELECT r.asset_id FROM deci_content_recording r WHERE r.form_id=f.id AND r.pace='natural'
         ORDER BY (r.locale='en-US') DESC,r.id LIMIT 1) AS asset_id
        FROM deci_learning_target t JOIN deci_target_form f ON f.target_id=t.id AND f.kind='head'
        JOIN deci_target_sense s ON s.target_id=t.id AND s.order_no=1
        LEFT JOIN deci_content_evidence e ON e.id=s.evidence_id
        JOIN deci_lesson_target lt ON lt.target_id=t.id
        JOIN deci_course_lesson l ON l.id=lt.lesson_id
        JOIN deci_course_unit u ON u.id=l.unit_id AND u.edition_id=t.edition_id
        WHERE {scope} AND (t.kind='vocabulary' OR (? AND t.kind='phrase'))
          AND (lt.role='core' OR (? AND lt.role='review'))'''
    params.extend((include_phrases, include_review))
    rows = conn.execute(sql + ' ORDER BY u.unit_no,l.lesson_no,lt.order_no,t.id,f.id', params)
    result = []
    for row in rows:
        unit = row['unit_id']
        if row['role']=='review' and release is not None:
            unit = release.get(row['id'],{}).get('unit')
        if not allowed(release, 'target', row['id'], unit, row['line'], row['clue'],
                       row['asset_id'], row['proof_id'], row['file_page']):
            continue
        word = dict(row, audio=media_url(row['asset_id']))
        for field in ('proof_id','file_page','role'):
            word.pop(field)
        fallback = first_sense_part(word.pop('locator_json'))
        # pos_label skips ambiguous categories. Keep every reviewed part of speech.
        senses = release[row['id']]['senses'] if release is not None else ()
        word['part'] = ' '.join(dict.fromkeys(s['pos'] for s in senses if s.get('pos'))) or fallback
        result.append(word)
    return result


def course_material(conn, kind, book, *, lesson=None, vocabulary=None, earlier_units=(), lesson_scope=None, extension=False):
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
    release = approved(conn, book)
    text = [dict(row, audio=media_url(row['asset_id'])) for row in conn.execute('''
        SELECT t.id,t.text_en AS line,t.text_zh AS clue,t.asset_id,e.locator_json,e.file_page,e.id AS proof_id,
        (SELECT p.unit_id FROM deci_course_source_page p WHERE p.evidence_id=e.id AND p.edition_id=t.edition_id LIMIT 1) AS unit_id
        FROM deci_course_practice_text t JOIN deci_content_evidence e ON e.id=t.evidence_id
        WHERE t.edition_id=? AND t.kind=? AND (t.id LIKE '%/extension-%')=?
        ORDER BY e.file_page,t.id''', (book, kind, int(extension)))]
    verified = []
    for row in text:
        locator = json.loads(row.pop('locator_json'))
        if extension:
            row['anchor'] = locator['anchor']
        row['lesson_no'] = locator.get('lesson_no')
        if not row['unit_id'] and isinstance(locator.get('unit_no'), int):
            row['unit_id'] = f"{book}/u{locator['unit_no']:02}"
        if allowed(release, kind, row['id'], row['unit_id'], row['line'], row['clue'],
                   row['asset_id'], row.pop('proof_id'), row.pop('file_page')):
            if release is not None and release[row['id']].get('source_sentence'):
                row['source_sentence'] = release[row['id']]['source_sentence']
            verified.append(row)
    text = verified
    if lesson or lesson_scope is not None:
        text = [row for row in text if in_scope(row)]
    known = {row['line'].casefold() for row in words}
    anchored = {}
    if release is not None and kind=='sentence' and not extension:
        for target, sentence, _, _ in links(conn, book):
            anchored.setdefault(sentence, []).append(release[target]['en'])
    for row in text:
        tokens = re.findall(r"[a-z]+(?:[-'][a-z]+)*", row['line'].casefold())
        row['headwords'] = tuple(dict.fromkeys(word for word in sorted(tokens, key=len, reverse=True) if word in known))
        if release is not None and kind=='sentence' and not extension:
            row['headwords'] = tuple(anchored.get(row['id'], ()))
        row['headword'] = row.get('anchor') or next(iter(row['headwords']), '')
    return text


def round_level(value):
    return int(value) if re.fullmatch(r'[1-6]', str(value)) else 1


def round_question_count(level):
    return 4 + level
