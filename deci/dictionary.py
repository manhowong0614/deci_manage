"""Dictionary and flashcards backed by the imported MySQL course editions."""

from hashlib import sha256
import re

from flask import request

from . import store as s
from .api import endpoint
from .course_game_material import course_material, course_words, practice_books, practice_database
from .dictionary_catalog import CATEGORIES, category_tree, classification
from .read_cache import cached


MAX_VOCAB_ID = (1 << 53) - 1


def source_id(key):
    # The course namespace keeps old numeric dictionary bookmarks from resolving to new words.
    return (1 << 48) + int.from_bytes(sha256(key.encode()).digest()[:6], 'big')


def course_dictionary(book_id=None):
    with practice_database() as conn:
        books = practice_books(conn)
        for book in books:
            if book_id and book['id'] != book_id:
                continue
            roster = {}
            for row in course_words(conn, book['id'], include_phrases=True):
                ident = source_id(row['id'])
                prior = roster.get(ident)
                if prior and prior['word_slug'] != row['id']:
                    raise ValueError('Course dictionary ID collision')
                roster.setdefault(ident, dict(word_id=ident, word_slug=row['id'], book_slug=book['id'],
                    headword=row['line'], phonetic_us=row['phonetic_us'], phonetic_uk=None, memory_hint='',
                    audio_url=row['audio'], audio_format='wav' if row['audio'] else None,
                    audio_locale='en-US' if row['audio'] else None, gloss_zh=row['clue'], unit_no=row['unit_no']))
            meta = dict(book_id=source_id(book['id']), book_slug=book['id'], title_zh=book['title'],
                        cover_url=book['cover_url'], word_count=len(roster))
            labels = classification(meta)
            level = book['level'] or 'other'
            labels.update(category_id=level, category_name=CATEGORIES[level], series_name=book['edition'])
            yield dict(**meta, **labels), list(roster.values())


def paginated(items, key):
    cursor, size = request.args.get('cursor', '0'), request.args.get('limit', '30')
    s.check(cursor.isascii() and cursor.isdigit() and len(cursor)<=19 and int(cursor)<=MAX_VOCAB_ID
            and size.isascii() and size.isdigit() and len(size)<=3 and 1<=int(size)<=100)
    items = sorted((item for item in items if item[key] > int(cursor)), key=lambda item: item[key])[:int(size)+1]
    return dict(items=items[:int(size)], next_cursor=str(items[-2][key]) if len(items)>int(size) else None)


def source_book(slug):
    return cached('course-dictionary-book', slug, lambda: load_source_book(slug)) if slug else None


def load_source_book(slug):
    return next((book for book, _ in course_dictionary(slug)), None)


def word_recordings(word_ids):
    ids = set(word_ids) - {None}
    return {row['word_id']: row['audio_url'] for _, words in course_dictionary() for row in words
            if row['word_id'] in ids and row['audio_url']} if ids else {}


def flash_word(row):
    return dict(sense_id=f"dictionary.{row['word_id']}", en=row['headword'], zh=row['gloss_zh'])


def book_flash_batch(slug):
    book, words = next(course_dictionary(slug), (None, []))
    s.check(book and words, 'EMPTY_POOL')
    position = s.get('dictionary_position', slug, {})
    ordered = sorted(words, key=lambda row: row['word_id'])
    batch = [row for row in ordered if row['word_id'] > position.get('last_id', 0)][:8]
    completed = position.get('completed', 0)
    if not batch:
        batch, completed = ordered[:8], 0
    return dict(words=[flash_word(row) for row in batch], dictionary_slug=slug, pool_word_count=len(words),
                pool_completed_before=completed, last_word_id=batch[-1]['word_id'])


@endpoint('GET', '/dictionary/categories')
def source_categories():
    return cached('course-dictionary-categories', None, load_source_categories)


def load_source_categories():
    return dict(items=category_tree(book for book, _ in course_dictionary()))


@endpoint('GET', '/dictionary/books')
def source_books():
    return paginated((book for book, _ in course_dictionary()), 'book_id')


@endpoint('GET', '/dictionary/words')
def source_words():
    term = request.args.get('q', '').strip().casefold()
    editions = list(course_dictionary(request.args.get('book_slug')))
    matches = [dict(row, book_title=book['title_zh']) for book, words in editions for row in words
               if row['headword'].casefold().startswith(term)]
    return dict(paginated(matches, 'word_id'), total=len(matches), editions=len(editions))


@endpoint('GET', '/dictionary/words/{id}')
def source_detail(id):
    s.check(id.isascii() and id.isdigit() and len(id)<=19 and int(id)<=MAX_VOCAB_ID, 'NOT_FOUND', 404)
    word = cached('course-dictionary-word', int(id), lambda: load_source_detail(int(id)), ttl='DECI_CACHE_WORD_TTL')
    s.check(word, 'NOT_FOUND', 404)
    return word


def load_source_detail(word_id):
    word = next((row for _, words in course_dictionary() for row in words if row['word_id']==word_id), None)
    if not word:
        return None
    boundary = re.compile(r"(?<![a-z])"+re.escape(word['headword'].casefold())+r"(?![a-z])")
    result = dict(word, translations=[dict(translation_id=word_id, gloss_zh=word['gloss_zh'], gloss_en='', part_of_speech='')],
                  synonyms=[], cognates=[])
    with practice_database() as conn:
        for kind in ('phrase','sentence'):
            result[kind+'s'] = [{f'{kind}_id':row['id'],f'{kind}_en':row['line'], 'gloss_zh':row['clue'], 'audio_url':row['audio']}
                                for row in course_material(conn, kind, word['book_slug']) if boundary.search(row['line'].casefold())]
    return result


def module_catalog(slug):
    book, words = next(course_dictionary(slug), (None, []))
    s.check(book, 'NOT_FOUND', 404)
    history = {row['sense_id']:row for row in s.records('word') if row['sense_id'].startswith('dictionary.')}
    def state(word):
        return history.get(f"dictionary.{word['word_id']}", {})
    def known(word):
        row=state(word)
        return row.get('dictionary_mastered', bool(row.get('seen') and not row.get('misses')))
    modules, memberships = [], {}
    missing = 0
    for unit in sorted({row['unit_no'] for row in words}):
        key = f'unit-{unit}'
        group = [row for row in words if row['unit_no']==unit]
        mastered = sum(known(row) for row in group)
        modules.append(dict(id=key,title=f'Unit {unit}',kind='module',total=len(group),mastered=mastered,
                            unlocked=missing==0,missing=missing))
        memberships[key] = sorted(group,key=lambda row:(known(row),state(row).get('seen',0),row['word_id']))
        if not missing:
            missing=max(0,(4*len(group)+4)//5-mastered)
    return dict(book_slug=slug,title=book['title_zh'],total=len(words),mastered=sum(m['mastered'] for m in modules),
                modules=modules), memberships


@endpoint('GET', '/dictionary/books/{slug}/modules')
def dictionary_map(slug):
    return module_catalog(slug)[0]


def module_deck(slug, key):
    catalog, members = module_catalog(slug)
    node = next((m for m in catalog['modules'] if m['id']==key), None)
    s.check(node, 'NOT_FOUND', 404)
    s.check(node['unlocked'], 'CHAPTER_LOCKED', 403, missing=node['missing'])
    return dict(dictionary_slug=slug,module_id=key,module_title=node['title'],words=[flash_word(row) for row in members[key][:8]])
