"""Publish original, optional exercises only where a book lacks a game. Never attribute examples to PDF pages."""
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import argparse
from pathlib import Path
from import_primary_batch import engine_for
from release_course_practice import voice_assets, add_voice_assets
from deci.course_lab import add, encoded
from deci.course_oss import CourseOSS
from deci.course_mysql import mysql_course_database
from deci.course_game_material import course_words
from deci.course_route_books import bookshelf
from deci.course_mission_items import candidates
from deci.writing_games import full_sentence, WORD


def prepare(conn, book, data):
    key = book['id']
    if not key.startswith(('primary-en-', 'pep-en-senior-', 'bnu-en-grade7')):
        return []
    if 'phrase-spotlight' in candidates(conn, book, None, salt=key, modes=['phrase-spotlight']):
        return []
    known = {r['line'].casefold() for r in course_words(conn, key)}
    planned = []
    for no, line in enumerate(data.decode('utf8').splitlines(), 1):
        head, phrase, gloss, *fields = line.split('\t')
        if head not in known or (book['stage'] == '小学' and len(fields) != 4):
            continue
        if head not in WORD.findall(phrase.lower()) or phrase not in fields[0] or len(fields) not in (2,4):
            raise ValueError(phrase)
        planned.append((no, head, 'phrase', phrase, gloss))
        for en, zh in zip(fields[::2], fields[1::2]):
            if not full_sentence(en, 20) or head not in WORD.findall(en.lower()) or not zh:
                raise ValueError((en, zh))
            planned.append((no, head, 'sentence', en, zh))
    if len(set(row[1] for row in planned)) < 3:
        raise ValueError((key, 'Insufficient anchors'))
    return planned


def publish(engine, store, book, data, rows):
    key = book['id']
    sha = sha256(data).hexdigest()
    source = key + '/extension-' + sha[:16]
    with mysql_course_database(engine) as conn:
        if conn.execute("SELECT 1 FROM deci_content_source WHERE id=?", (source,)).fetchone():
            return
    voices = voice_assets(store, key, [en for _, _, kind, en, _ in rows
                                      if kind == 'sentence' and book['stage'] == '小学'])
    with mysql_course_database(engine, write=True) as conn:
        if conn.execute("SELECT 1 FROM deci_content_source WHERE id=?", (source,)).fetchone():
            return
        add_voice_assets(conn, key, voices)
        add(conn, 'content_source', id=source, edition_id=key, file_sha256=sha,
            metadata_json=encoded(dict(filename='course_extension.tsv', usage='original_practice_only')))
        for i, (no, anchor, kind, en, zh) in enumerate(rows):
            ident = source + f'/{i:03}'
            add(conn, 'content_evidence', id=ident, source_id=source, file_page=no,
                printed_label='得词原创拓展', locator_json=encoded(dict(source_type='extension', anchor=anchor)))
            add(conn, 'course_practice_text', id=ident, edition_id=key, evidence_id=ident, kind=kind,
                text_en=en, text_zh=zh, asset_id=voices.get(en, {}).get('id'))
    print(key, len(rows), len(voices), flush=True)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--mysql-config', type=Path, required=True)
    p.add_argument('--oss-config', type=Path, required=True)
    p.add_argument('--apply', action='store_true')
    args = p.parse_args()
    engine = engine_for(args.mysql_config)
    data = Path(__file__).with_name('course_extension.tsv').read_bytes()
    with mysql_course_database(engine) as conn:
        work = [(b, rows) for b in bookshelf(conn) if (rows := prepare(conn, b, data))]
    print(len(work), sum(len(rows) for b, rows in work), flush=True)
    if args.apply:
        def release(task):
            book, rows = task
            publish(engine, CourseOSS(args.oss_config), book, data, rows)
        with ThreadPoolExecutor(max_workers=3) as pool:
            list(pool.map(release, work))
