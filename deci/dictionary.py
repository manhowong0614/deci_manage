"""Dictionary and flashcards backed by the imported MySQL course editions."""

from hashlib import sha256
import re

from flask import request
from ext import db

from . import store as s
from .api import endpoint
from .course_game_material import course_material, course_words, dictionary_words, practice_books, practice_database
from .course_approval import approved, digest, links
from .course_originals import originals
from .course_lab import media_url
from .dictionary_catalog import CATEGORIES, category_tree, classification
from .read_cache import cached


MAX_VOCAB_ID = (1 << 53) - 1


def source_id(key):
    # The course namespace keeps old numeric dictionary bookmarks from resolving to new words.
    return (1 << 48) + int.from_bytes(sha256(key.encode()).digest()[:6], 'big')


def dictionary_roster(rows, book_for):
    roster = {}
    for row in rows:
        ident = source_id(row['id'])
        prior = roster.get(ident)
        if prior and prior['word_slug'] != row['id']:
            raise ValueError('Course dictionary ID collision')
        roster.setdefault(ident, dict(word_id=ident, word_slug=row['id'], book_slug=book_for(row['id']),
            headword=row['line'], phonetic_us=row['phonetic_us'], phonetic_uk=None, memory_hint='',
            audio_url=row['audio'], audio_format='wav' if row['audio'] else None,
            audio_locale='en-US' if row['audio'] else None, gloss_zh=row['clue'], unit_no=row['unit_no']))
    return roster


def course_dictionary(book_id=None):
    with practice_database() as conn:
        books = practice_books(conn)
        for book in books:
            if book_id and book['id'] != book_id:
                continue
            roster = dictionary_roster(course_words(conn, book['id'], include_phrases=True), lambda _: book['id'])
            meta = dict(book_id=source_id(book['id']), book_slug=book['id'], title_zh=book['title'],
                        cover_url=book['cover_url'], word_count=len(roster))
            labels = classification(meta)
            level = book['level'] or 'other'
            labels.update(category_id=level, category_name=CATEGORIES[level], series_name=book['edition'])
            yield dict(**meta, **labels), list(roster.values())


def page_bounds():
    cursor, size = request.args.get('cursor', '0'), request.args.get('limit', '30')
    s.check(cursor.isascii() and cursor.isdigit() and len(cursor)<=19 and int(cursor)<=MAX_VOCAB_ID
            and size.isascii() and size.isdigit() and len(size)<=3 and 1<=int(size)<=100)
    return int(cursor), int(size)


def paginated(items, key):
    cursor, size = page_bounds()
    items = sorted((item for item in items if item[key] > cursor), key=lambda item: item[key])[:size+1]
    return dict(items=items[:size], next_cursor=str(items[-2][key]) if len(items)>size else None)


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


def word_candidates(conn, books, term, cursor=0, limit=None):
    """Select cheap candidate keys first. Only dictionary_roster may publish a word."""
    params = list(books)
    filters = ["f.kind='head'", "t.edition_id IN (" + ','.join('?' for _ in books) + ")"]
    if term:
        # Prefix characters are literal. MySQL LOWER differs from Python casefold
        # for some Unicode text, so keep non-ASCII candidates for the final check.
        prefix = term.replace('!', '!!').replace('%', '!%').replace('_', '!_')
        filters.append("(LOWER(f.surface) LIKE ? ESCAPE '!' OR LENGTH(f.surface)<>CHAR_LENGTH(f.surface))")
        params.append(prefix + '%')
    suffix = ''
    if limit is not None:
        # Same unsigned 48-bit order as source_id, including any leading zeroes.
        if cursor >= (1 << 49) - 1:
            return {}
        if cursor >= 1 << 48:
            filters.append('LEFT(SHA2(t.id,256),12)>?')
            params.append(f'{cursor-(1<<48):012x}')
        # Multiple head forms must count as one target in a cursor window.
        suffix = ' GROUP BY t.edition_id,t.id ORDER BY LEFT(SHA2(t.id,256),12) LIMIT ?'
        params.append(limit)
    sql = """SELECT t.edition_id, t.id FROM deci_target_form f
             JOIN deci_learning_target t ON t.id=f.target_id WHERE """
    return {target: edition for edition, target in conn.execute(sql + ' AND '.join(filters) + suffix, params)}


@endpoint('GET', '/dictionary/words')
def source_words():
    cursor, size = page_bounds()
    term = request.args.get('q', '').strip().casefold()
    slug = request.args.get('book_slug')
    count = request.args.get('include_total', '1') != '0'
    matches = []
    with practice_database() as conn:
        books = {book['id']: book for book in practice_books(conn) if not slug or book['id'] == slug}
        # Clients browsing the catalogue only need a cursor. Review a small
        # window and advance past unpublished candidates until the page is full.
        window = None if count else size + 8
        while books:
            candidates = word_candidates(conn, books, term, 0 if count else cursor, window)
            if not candidates:
                break
            keys = list(candidates)
            for offset in range(0, len(keys), 256):
                words = dictionary_words(conn, keys[offset:offset+256])
                roster = dictionary_roster(words, candidates.__getitem__)
                matches.extend(dict(row, book_title=books[row['book_slug']]['title']) for row in roster.values()
                               if row['headword'].casefold().startswith(term))
            if count or len(matches) > size or len(candidates) < window:
                break
            cursor = max(map(source_id, candidates))
    result = dict(paginated(matches, 'word_id'), editions=len(books))
    if count:
        result['total'] = len(matches)
    return result


@endpoint('GET', '/dictionary/words/{id}')
def learner_detail(id):
    # Only the shared source material may enter the public cache.
    word = source_detail(id)
    sense_id = flash_word(word)['sense_id']
    return dict(word, sense_id=sense_id, saved=bool(s.get('word', sense_id, {}).get('saved')))


def source_detail(id):
    s.check(id.isascii() and id.isdigit() and len(id)<=19 and int(id)<=MAX_VOCAB_ID, 'NOT_FOUND', 404)
    word_id, edition, revision = int(id), None, None
    if db.engine.dialect.name=='mysql':
        # The public ID contains the first six SHA-256 bytes of the target id.
        with practice_database() as conn:
            matches = conn.execute("""SELECT edition_id,id FROM deci_course_review_item
                WHERE kind='target' AND state='approved' AND LEFT(SHA2(id,256),12)=?""",
                (f'{word_id-(1<<48):012x}',)).fetchall()
            s.check(len(matches)==1, 'NOT_FOUND', 404)
            edition, slug = matches[0]
            release = approved(conn, edition)
            s.check(slug in release, 'NOT_FOUND', 404)
            # A withdrawn sentence or a corrected sense must invalidate even a warm cache.
            unit = release[slug]['unit']
            pairs = sorted(links(conn, edition, slug))
            revision = digest(sorted(item['fingerprint'] for item in release.values() if item['unit']==unit),
                              pairs, originals(conn, edition, pairs, slug))
    word = cached('course-dictionary-word-v3', (word_id, revision),
                  lambda: load_source_detail(word_id, edition), ttl='DECI_CACHE_WORD_TTL')
    s.check(word, 'NOT_FOUND', 404)
    return word


def load_source_detail(word_id, edition=None):
    word = next((row for _, words in course_dictionary(edition) for row in words if row['word_id']==word_id), None)
    if not word:
        return None
    boundary = re.compile(r"(?<![a-z])"+re.escape(word['headword'].casefold())+r"(?![a-z])")
    result = dict(word, translations=[dict(translation_id=word_id, gloss_zh=word['gloss_zh'], gloss_en='', part_of_speech='')],
                  synonyms=[], cognates=[])
    with practice_database() as conn:
        edition = word['book_slug']
        release = approved(conn, edition)
        if release is not None:
            entry = release.get(word['word_slug'])
            if not entry:
                return None
            result['translations'] = [
                dict(translation_id=source_id(f"{word['word_slug']}/{n}"), gloss_zh=sense['zh'],
                     gloss_en='',part_of_speech=sense['pos'],sense_no=n)
                for n,sense in enumerate(entry['senses'],1)]
            result['source_page'] = entry['page']
            result['reference_page'] = entry.get('reference_page')
            pairs = list(links(conn,edition,word['word_slug']))
            linked = {ident:(surface,number) for _,ident,surface,number in pairs}
            result['sentences'] = [
                dict(sentence_id=r['id'],sentence_en=r['line'],gloss_zh=r['clue'],audio_url=r['audio'],
                     origin_kind='textbook',source_label='教材原句',
                     source_page=release[r['id']]['page'],matched_form=linked[r['id']][0],sense_no=linked[r['id']][1])
                for r in course_material(conn,'sentence',edition) if r['id'] in linked]
            result['sentences'].extend(
                dict(sentence_id=r['id'],sentence_en=r['en'],gloss_zh=r['zh'],audio_url=media_url(r['asset']),
                     origin_kind='original',source_label='得词原创',source_page=None,
                     matched_form=r['form'],sense_no=r['sense_no'])
                for r in originals(conn,edition,pairs,word['word_slug']))
            result['phrases'] = [
                dict(phrase_id=r['id'],phrase_en=r['line'],gloss_zh=r['clue'],audio_url=r['audio'])
                for r in course_material(conn,'phrase',edition)
                if r['unit_id']==entry['unit'] and boundary.search(r['line'].casefold())]
            return result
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
