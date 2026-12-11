"""Read-only WordsFunny source catalogue. Numeric cursors follow the imported primary keys."""

import json
from urllib.parse import quote

from flask import current_app, request
from sqlalchemy import bindparam, text
from ext import db
from .api import ROOT, endpoint
from .dictionary_catalog import category_tree, classification
from .read_cache import cached
from . import store as s

MODULES = json.loads((ROOT / 'data/dictionary_modules.json').read_text(encoding="utf-8"))

CHILDREN = {
    "translation": "part_of_speech, gloss_zh, gloss_en",
    "phrase": "phrase_en, gloss_zh",
    "sentence": "sentence_en, gloss_zh",
    "synonym": "part_of_speech, synonym_en, gloss_zh",
    "cognate": "part_of_speech, cognate_en, gloss_zh",
}
WORD = "word_id,book_slug,word_slug,headword,phonetic_us,phonetic_uk,memory_hint"
MAX_VOCAB_ID = (1 << 63) - 1


def audio_fields(fields):
    if current_app.config.get("DECI_AUDIO_BASE_URL"):
        return fields + ",audio_oss_key,audio_format,audio_locale"
    return fields


def with_audio(record):
    key = record.pop("audio_oss_key", None)
    base = current_app.config.get("DECI_AUDIO_BASE_URL", "").rstrip("/")
    record["audio_url"] = base + "/" + quote(key, safe="/") if key and base else None
    record.setdefault("audio_format", None)
    record.setdefault("audio_locale", None)
    return record


def word_recordings(word_ids):
    ids = {wid for wid in word_ids if wid is not None}
    if not ids or not current_app.config.get("DECI_AUDIO_BASE_URL"):
        return {}
    query = text("SELECT word_id, audio_oss_key FROM deci_vocab_word WHERE word_id IN :ids").bindparams(
        bindparam("ids", expanding=True))
    return {row["word_id"]: with_audio(dict(row))["audio_url"]
            for row in db.session.execute(query, {"ids": sorted(ids)}).mappings()}


def rows(sql, **params):
    return [dict(row) for row in db.session.execute(text(sql), params).mappings()]


def page(table, fields, key, clauses, params):
    cursor = request.args.get("cursor", "0")
    size = request.args.get("limit", "30")
    s.check(
        cursor.isascii()
        and cursor.isdigit()
        and len(cursor) <= 19
        and int(cursor) <= MAX_VOCAB_ID
        and size.isascii()
        and size.isdigit()
        and len(size) <= 3
        and 1 <= int(size) <= 100
    )
    clauses.append(f"{key} > :cursor")
    items = rows(
        f"SELECT {fields} FROM deci_vocab_{table} WHERE {' AND '.join(clauses)} ORDER BY {key} LIMIT :size",
        **params,
        cursor=int(cursor),
        size=int(size) + 1,
    )
    return dict(items=items[: int(size)], next_cursor=str(items[-2][key]) if len(items) > int(size) else None)


def source_book(slug):
    if not slug:
        return None
    return cached("dictionary-book", slug, lambda: load_source_book(slug))


def load_source_book(slug):
    found = rows("""
        SELECT b.book_slug,b.title_zh,
               (SELECT COUNT(*) FROM deci_vocab_word w WHERE w.book_slug=b.book_slug) AS word_count
        FROM deci_vocab_book b WHERE b.book_slug=:slug
    """, slug=slug)
    return dict(found[0], **classification(found[0])) if found else None


def book_flash_batch(slug):
    book = source_book(slug)
    s.check(book and book['word_count'], 'EMPTY_POOL')
    position = s.get('dictionary_position', slug, {})
    last_id = position.get('last_id', 0)
    completed = position.get('completed', 0)
    query = """
        SELECT w.word_id,w.headword,
               (SELECT t.gloss_zh FROM deci_vocab_translation t
                WHERE t.word_slug=w.word_slug AND TRIM(t.gloss_zh)<>''
                ORDER BY t.translation_id LIMIT 1) AS gloss_zh
        FROM deci_vocab_word w WHERE w.book_slug=:slug AND w.word_id>:last
        ORDER BY w.word_id LIMIT 8
    """
    batch = rows(query, slug=slug, last=last_id)
    if not batch and last_id:
        completed = 0
        batch = rows(query, slug=slug, last=0)
    s.check(batch, 'EMPTY_POOL')
    words = [dict(sense_id=f"dictionary.{w['word_id']}", en=w['headword'], zh=w['gloss_zh'] or '')
             for w in batch]
    return dict(words=words, dictionary_slug=slug, pool_word_count=book['word_count'],
                pool_completed_before=completed, last_word_id=batch[-1]['word_id'])


@endpoint("GET", "/dictionary/categories")
def source_categories():
    return cached("dictionary-categories", None, load_source_categories)


def load_source_categories():
    books = rows("""
        SELECT b.book_id,b.book_slug,b.title_zh,b.cover_url,COUNT(w.word_id) AS word_count
        FROM deci_vocab_book b LEFT JOIN deci_vocab_word w ON w.book_slug=b.book_slug
        GROUP BY b.book_id,b.book_slug,b.title_zh,b.cover_url ORDER BY b.book_id
    """)
    return dict(items=category_tree(books))


@endpoint("GET", "/dictionary/books")
def source_books():
    result = page("book", "book_id,book_slug,title_zh,cover_url", "book_id", [], {})
    books = result["items"]
    if books:
        query = text("""
            SELECT book_slug,COUNT(*) FROM deci_vocab_word
            WHERE book_slug IN :slugs GROUP BY book_slug
        """).bindparams(bindparam("slugs", expanding=True))
        counts = dict(db.session.execute(query, {"slugs": [b["book_slug"] for b in books]}).all())
        for book in books:
            book["word_count"] = counts.get(book["book_slug"], 0)
            book.update(classification(book))
    return result


@endpoint("GET", "/dictionary/words")
def source_words():
    params, clauses = {}, []
    if book := request.args.get("book_slug"):
        params["book"] = book
        clauses.append("book_slug=:book")
    if term := request.args.get("q", "").strip():
        params["term"] = term.lower().replace("!", "!!").replace("%", "!%").replace("_", "!_") + "%"
        clauses.append("LOWER(headword) LIKE :term ESCAPE '!'")
    result = page("word", audio_fields(WORD), "word_id", clauses, params)
    result["items"] = [with_audio(w) for w in result["items"]]
    return result


@endpoint("GET", "/dictionary/words/{id}")
def source_detail(id):
    s.check(id.isascii() and id.isdigit() and len(id) <= 19 and int(id) <= MAX_VOCAB_ID, "NOT_FOUND", 404)
    word_id = int(id)
    uses_audio = bool(current_app.config.get("DECI_AUDIO_BASE_URL"))
    word = cached("dictionary-word", [word_id, uses_audio], lambda: load_source_detail(word_id),
                  ttl="DECI_CACHE_WORD_TTL")
    s.check(word, "NOT_FOUND", 404)
    word["sentences"] = [with_audio(row) for row in word["sentences"]]
    return with_audio(word)


def load_source_detail(word_id):
    found = rows(f"SELECT {audio_fields(WORD)} FROM deci_vocab_word WHERE word_id=:id", id=word_id)
    if not found:
        return None
    word = found[0]
    for table, fields in CHILDREN.items():
        if table == "sentence":
            fields = audio_fields(fields)
        word[table + "s"] = rows(
            f"SELECT {table}_id,{fields} FROM deci_vocab_{table} WHERE word_slug=:slug ORDER BY {table}_id",
            slug=word["word_slug"],
        )
    return word


# Curriculum manifests use source word slugs rather than installation-specific numeric IDs.
def module_catalog(slug):
    book = source_book(slug)
    s.check(book, 'NOT_FOUND', 404)
    roster = rows("SELECT word_id,word_slug FROM deci_vocab_word WHERE book_slug=:slug ORDER BY word_id", slug=slug)
    by_slug = {w['word_slug']: w['word_id'] for w in roster}
    groups = []
    for chapter in MODULES.get(slug, []):
        ids = [by_slug.pop(key) for key in chapter['words'] if key in by_slug]
        if ids:
            groups.append((chapter['id'], chapter['title'], 'module', ids))
    # Unclassified words stay playable without assigning them to a textbook chapter.
    remaining = list(by_slug.values())
    for start in range(0, len(remaining), 24):
        number = start // 24 + 1
        groups.append((f'group-{number}', f'练习组 {number}', 'group', remaining[start:start + 24]))

    history = {r['sense_id']: r for r in s.records('word') if r['sense_id'].startswith('dictionary.')}
    def state(wid):
        return history.get(f'dictionary.{wid}', {})
    def known(wid):
        row = state(wid)
        return row.get('dictionary_mastered', bool(row.get('seen') and not row.get('misses')))

    modules, memberships = [], {}
    unlocked, missing = True, 0
    for key, title, kind, ids in groups:
        mastered = sum(known(wid) for wid in ids)
        modules.append(dict(id=key, title=title, kind=kind, total=len(ids), mastered=mastered,
                            unlocked=unlocked, missing=missing))
        memberships[key] = sorted(ids, key=lambda wid: (known(wid), state(wid).get('seen', 0), wid))
        if unlocked:
            missing = max(0, (4 * len(ids) + 4) // 5 - mastered)
            unlocked = missing == 0
    result = dict(book_slug=slug, title=book['title_zh'], total=len(roster),
                  mastered=sum(m['mastered'] for m in modules), modules=modules)
    return result, memberships


@endpoint("GET", "/dictionary/books/{slug}/modules")
def dictionary_map(slug):
    return module_catalog(slug)[0]


def module_deck(slug, key):
    catalog, members = module_catalog(slug)
    node = next((m for m in catalog['modules'] if m['id'] == key), None)
    s.check(node, 'NOT_FOUND', 404)
    s.check(node['unlocked'], 'CHAPTER_LOCKED', 403, missing=node['missing'])
    ids = members[key][:8]
    query = text("""
        SELECT w.word_id,w.headword,(SELECT t.gloss_zh FROM deci_vocab_translation t
            WHERE t.word_slug=w.word_slug AND TRIM(t.gloss_zh)<>'' ORDER BY t.translation_id LIMIT 1) AS gloss
        FROM deci_vocab_word w WHERE w.book_slug=:slug AND w.word_id IN :ids
    """).bindparams(bindparam('ids', expanding=True))
    result = db.session.execute(query, {'slug': slug, 'ids': ids}).mappings()
    words = {r['word_id']: dict(sense_id=f"dictionary.{r['word_id']}", en=r['headword'],
                                zh=r['gloss'] or '') for r in result}
    return dict(dictionary_slug=slug, module_id=key, module_title=node['title'],
                words=[words[wid] for wid in ids])
