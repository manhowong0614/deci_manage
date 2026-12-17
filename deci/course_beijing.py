"""Import the verified Beijing Grade 3 volumes into MySQL and private OSS."""

from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import json
from pathlib import Path
import re

import click
from flask.cli import with_appcontext
from config import oss_config_path

from .challenge_bank import validate_form
from .challenge_progress import board_pool
from .course_book import ready_item
from .course_book_import import CaptureWrites, exercise
from .course_lab import EDITION, add, digest, encoded, media_url
from .course_mysql import CourseSchemaMissing, mysql_course_database
from .course_oss import CourseOSS
from .course_route_books import BEIJING_GRADE3B, beijing_route

PDF_PAGES = 90
REVIEW_RANGES = {13: (1, 12), 14: (1, 12), 27: (15, 26), 28: (15, 26)}


@dataclass(frozen=True)
class BeijingVolume:
    id: str
    volume: str
    isbn: str
    edition_month: str
    source_sha: str
    pdf_size: int
    glossary_count: int
    pilot: bool = False

    def key(self, ident):
        return f'{self.id}/{ident}'


VOLUMES = {
    EDITION: BeijingVolume(EDITION, '三年级上册', '9787200188646', '2024-08',
                          '42c0354e71ec561051e78ea41ddd081af6d13ef67316a60182c683e6bea46d76', 69_646_559, 160, True),
    BEIJING_GRADE3B: BeijingVolume(BEIJING_GRADE3B, '三年级下册', '9787200191783', '2024-12',
                                   '129026f92912b738d68154a9eac9c3e2161999732c29779f1973a6eb0d209de7', 43_752_154, 141),
}


def validate_capture(book, volume):
    if (book['edition_key'] != volume.id or book['source_sha256'] != volume.source_sha
            or [unit['no'] for unit in book['units']] != list(range(1, 9))
            or [lesson['no'] for lesson in book['lessons']] != list(range(1, 29))
            or [page['file_page'] for page in book['pages']] != list(range(8, 85))
            or len({word['index_key'] for word in book['words']}) != volume.glossary_count
            or len(book['words']) != volume.glossary_count):
        raise ValueError('Expected the reconciled 8-unit, 28-lesson Beijing edition capture.')
    lesson_pages = {lesson['printed_page'] + offset + 7: lesson['no']
                    for lesson in book['lessons'] for offset in (0, 1)}
    if {page['file_page']: page['lesson_no'] for page in book['pages'] if page['lesson_no']} != lesson_pages:
        raise ValueError('Lesson pages do not match the printed table of contents.')


def read_original(pdf, volume):
    with pdf.open('rb') as stream:
        original = stream.read(volume.pdf_size + 1)
    if len(original) != volume.pdf_size or digest(original) != volume.source_sha:
        raise ValueError('The supplied PDF does not match the verified textbook edition.')
    return original


def verified_assets(original, store, volume):
    import pymupdf

    source_key = f'deci/course-sources/v1/{volume.id}/{volume.source_sha}.pdf'
    prefix = f'deci/course-materials/v1/{volume.id}/book'

    def publish(ident, data, name, page, label):
        checksum = digest(data)
        oss_key = f'{prefix}/{name}-{checksum}.jpg'
        store.put_verified(oss_key, data, 'image/jpeg')
        return dict(id=volume.key(ident), edition_id=volume.id, kind='image', mime='image/jpeg',
                    sha256=checksum, oss_key=oss_key, byte_length=len(data),
                    metadata_json=encoded(dict(file_page=page, label=label)))

    with pymupdf.open(stream=original, filetype='pdf') as document, ThreadPoolExecutor(max_workers=8) as pool:
        if len(document) != PDF_PAGES:
            raise ValueError('Unexpected number of PDF pages.')
        source = pool.submit(store.put_verified, source_key, original, 'application/pdf')
        assets = []
        extra_text = {}
        for page in document:
            number = page.number + 1
            if number < 8 or number > 84:
                extra_text[number] = re.sub(r'[\x00-\x08\x0b-\x1f]', '', page.get_text()).strip()
            if number == 1:
                # The first page is a wraparound cover, with the front on the right of the spine.
                front = pymupdf.Rect(page.rect.width * 0.523, 0, page.rect.width, page.rect.height)
                cover = page.get_pixmap(clip=front, matrix=pymupdf.Matrix(1.02, 1.02), colorspace=pymupdf.csRGB)
                assets.append(pool.submit(publish, 'book-cover', cover.tobytes('jpeg', jpg_quality=87),
                                          'cover', 1, '教材封面'))
            scale = 1200 / max(page.rect.width, page.rect.height)
            image = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), colorspace=pymupdf.csRGB)
            ident = f'book-page-{number:03}'
            assets.append(pool.submit(publish, ident, image.tobytes('jpeg', jpg_quality=85),
                                      ident, number, '教材原页'))
        source.result()
        links = [asset.result() for asset in assets]
    return source_key, links, extra_text


def page_section(number, page, unit_openings):
    if page and page['lesson_no']:
        return 'lesson', '课文与课堂活动'
    if number in unit_openings:
        return 'unit_opening', '单元导入'
    if 8 <= number < 80:
        if number in (16, 26, 36, 52, 62, 72):
            return 'project', '单元项目'
        if number == 43:
            return 'learning_tips', '学习建议与自评'
        if number == 79:
            return 'culture', '文化角与自评'
        return 'phonics', '字母与发音'
    if 80 <= number <= 84:
        return 'songs', '英语歌曲'
    if 85 <= number <= 87:
        return 'glossary', '分课词表'
    if number in (88, 89):
        return 'word_index', '字母索引'
    if number == 90:
        return 'credits', '后记'
    return 'front_matter', '封面、版权与目录'


def source_binding(conn, checksum, volume):
    row = conn.execute('''SELECT s.id,s.metadata_json,e.manifest_json FROM deci_content_source s
                          JOIN deci_course_edition e ON e.id=s.edition_id
                          WHERE s.edition_id=? AND s.file_sha256=?''', (volume.id, volume.source_sha)).fetchone()
    if not row:
        if volume.pilot:
            raise ValueError('Import the existing first-lesson package for this PDF before extending the route.')
        if conn.execute('SELECT id FROM deci_course_edition WHERE id=?', (volume.id,)).fetchone():
            raise ValueError('A different PDF already occupies this textbook edition.')
        return None, {}, None
    meta = json.loads(row['metadata_json'])
    prior = meta.get('full_import_sha256')
    if prior and prior != checksum:
        raise ValueError('This edition already has a different complete capture.')
    return row, meta, prior


def store_book(raw, book, checksum, assets, volume):
    from .phonics_store import sync_edition
    from .course_route import build_round, catalog
    from .store import Failure

    source, source_meta, prior = source_binding(raw, checksum, volume)
    if prior:
        sync_edition(raw, volume.id)
        return book_counts(raw, volume)
    source_key, links, extra_text = assets
    conn = CaptureWrites(raw)
    edition = volume.id
    route = {**beijing_route(volume.volume), 'optional': ['phrase', 'sentence'],
             'cover_url': media_url(volume.key('book-cover'))}
    source_id = source['id'] if source else volume.key('book')
    manifest = json.loads(source['manifest_json']) if source else dict(
        publisher='北京出版社', edition_month=volume.edition_month, isbn=volume.isbn)
    manifest['route'] = route
    source_meta.update(oss_key=source_key, page_count=PDF_PAGES, cover_asset_id=volume.key('book-cover'),
                       full_import_sha256=checksum, file_format='pdf', file_size_bytes=volume.pdf_size)
    if not source:
        add(conn, 'course_edition', id=edition, title=route['title'], isbn=volume.isbn,
            package_sha256=checksum, manifest_json=encoded(manifest))
        add(conn, 'content_source', id=source_id, edition_id=edition, file_sha256=volume.source_sha,
            metadata_json=encoded(source_meta))

    def insert(table, ident, **fields):
        add(conn, table, id=volume.key(ident), **fields)
        return volume.key(ident)

    def evidence(ident, number, printed=None, **locator):
        return insert('content_evidence', ident, source_id=source_id, file_page=number,
                      printed_label=str(printed) if printed is not None else None, locator_json=encoded(locator))

    units = {unit['no']: volume.key(f"u{unit['no']:02}") for unit in book['units']}
    lessons = {lesson['no']: volume.key(f"u{lesson['unit_no']:02}-l{lesson['no']:02}") for lesson in book['lessons']}
    unit_openings = {unit['printed_page'] + 7 for unit in book['units']}
    independent = 1 if volume.pilot else 0
    for unit in book['units'][independent:]:
        number = unit['no']
        ref = evidence(f'unit-{number:02}-toc', unit['toc_file_page'], title=unit['title'], target=unit['printed_page'])
        insert('course_unit', f'u{number:02}', edition_id=edition, unit_no=number, title=unit['title'], evidence_id=ref)
    for lesson in book['lessons'][independent:]:
        number, printed = lesson['no'], lesson['printed_page']
        ref = evidence(f'lesson-{number:02}-ref', printed + 7, printed, title=lesson['title'])
        add(conn, 'course_lesson', id=lessons[number], unit_id=units[lesson['unit_no']],
            lesson_no=number, title=lesson['title'], evidence_id=ref)

    for link in links:
        add(conn, 'content_asset', **link)
    pages = {page['file_page']: page for page in book['pages']}
    text_by_lesson = defaultdict(list)
    for number in range(1, PDF_PAGES + 1):
        page = pages.get(number)
        section, title = page_section(number, page, unit_openings)
        lesson = page['lesson_no'] if page else None
        unit = units[page['unit_no']] if page and section != 'songs' else None
        printed = number - 7 if 8 <= number < 90 else None
        ident = f'book-page-{number:03}'
        ref = evidence(f'{ident}-ref', number, printed, label=title, lesson_no=lesson, image=ident)
        body = page['text'] if page else extra_text[number]
        if lesson:
            text_by_lesson[lesson].append(body)
        add(conn, 'course_source_page', evidence_id=ref, edition_id=edition, unit_id=unit, section=section,
            text_layer=body, review_state='layout_review_pending' if body.strip() else 'image_only')

    # Reuse the pilot's six verified glossary identities, audio and gameplay rows.
    first_words = {row['display_text']: dict(row) for row in conn.execute('''
        SELECT t.id AS target_id,t.evidence_id AS ref,lt.sense_id,t.display_text,s.meaning_zh, f.surface AS head
        FROM deci_lesson_target lt JOIN deci_learning_target t ON t.id=lt.target_id
        JOIN deci_target_sense s ON s.id=lt.sense_id JOIN deci_target_form f ON f.target_id=t.id
        WHERE lt.lesson_id=? AND lt.role='core' AND t.kind='vocabulary' AND f.kind='head' ''', (lessons[1],))} if volume.pilot else {}
    glossary = defaultdict(list)
    for word in book['words']:
        number = word['lesson_no']
        if volume.pilot and number == 1:
            existing = first_words[word['term']]
            if existing['meaning_zh'] != word['zh']:
                raise ValueError('The pilot glossary is inconsistent with the reconciled source.')
            glossary[1].append(existing)
            continue
        position = len(glossary[number]) + 1
        stem = f'gloss-l{number:02}-w{position:02}'
        ref = evidence(f'{stem}-ref', word['glossary_page'], word['glossary_page'] - 7,
                       column=word['column'], index_file_page=word['index_page'], indexed_lesson=number)
        head = word['forms'][0]
        target = insert('learning_target', stem, edition_id=edition, kind='phrase' if ' ' in head else 'vocabulary',
                        display_text=word['term'], evidence_id=ref)
        for index, surface in enumerate(word['forms']):
            insert('target_form', f'{stem}-form-{index}', target_id=target, surface=surface, kind='head' if index == 0 else 'variant')
        sense = insert('target_sense', f'{stem}-sense', target_id=target, order_no=1, meaning_zh=word['zh'], evidence_id=ref)
        glossary[number].append(dict(target_id=target, sense_id=sense, head=head, variants=word['forms'][1:],
                                     meaning_zh=word['zh'], ref=ref))

    if volume.pilot:
        first_spells = conn.execute("SELECT ordinal,answer_json FROM deci_course_activity WHERE lesson_id=? AND mode='spell'",
                                    (lessons[1],)).fetchall()
        accepted = {word for row in first_spells for word in json.loads(row['answer_json']).get('accepted', [])}
        first_ordinal = max((row['ordinal'] for row in first_spells), default=0)
        for offset, word in enumerate(glossary[1], 1):
            if word['head'].lower() not in accepted:
                add_spelling(conn, lessons[1], volume.key(f'book-l01-w{offset:02}'), first_ordinal + offset, word)

    for number in range(1 + independent, 29):
        core = glossary[number]
        # Revisions have no independent glossary. Rehearse previously taught words that occur in their pages.
        previous = REVIEW_RANGES.get(number)
        if previous:
            text = ' '.join(' '.join(text_by_lesson[number]).casefold().split())
            review = [word for earlier in range(previous[0], previous[1] + 1) for word in glossary[earlier]
                      if any(re.search(r'(?<![a-z-])' + re.escape(form.casefold()) + r'(?![a-z-])', text)
                             for form in (word['head'], *word.get('variants', ())))]
        else:
            review = []
        add_checkpoint(conn, lessons[number], number, core, review, volume)

    if source:
        conn.execute('UPDATE deci_course_edition SET manifest_json=? WHERE id=?', (encoded(manifest), edition))
        conn.execute('UPDATE deci_content_source SET metadata_json=? WHERE id=?', (encoded(source_meta), source_id))

    checkpoints = catalog(conn, edition)
    for lesson in checkpoints:
        try:
            build_round(conn, lesson, policy=route)
        except Failure as error:
            raise ValueError(f"Lesson {lesson['lesson_no']} does not have a playable checkpoint.") from error
    sync_edition(conn, edition)
    return book_counts(conn, volume)


def add_checkpoint(conn, lesson, number, core, review, volume):
    targets = {word['target_id']: (word, 'core') for word in core}
    targets.update({word['target_id']: (word, 'review') for word in review if word['target_id'] not in targets})
    cards = {}
    release = volume.key(f'r01-lesson-{number:02}-local-1')
    add(conn, 'material_release', id=release, lesson_id=lesson, state='local_preview', game_code='R01', created_at=0)
    prompts = Counter(word['meaning_zh'] for word, _ in targets.values())
    for ordinal, (word, role) in enumerate(targets.values(), 1):
        stem = volume.key(f'checkpoint-l{number:02}-w{ordinal:02}')
        link = f'{stem}-target'
        add(conn, 'lesson_target', id=link, lesson_id=lesson, target_id=word['target_id'], sense_id=word['sense_id'],
            role=role, order_no=ordinal)
        head, meaning = word['head'], word['meaning_zh']
        item = ready_item(head, meaning)
        validate_form(item)
        card = f'{stem}-match'
        cards[card] = item
        add(conn, 'game_item', id=card, lesson_target_id=link, expression_id=None, game_code='R01',
            variant=item['variant_key'], difficulty=item['difficulty'], training_category='recognize',
            face_json=encoded(item['face']), metadata_json=encoded(dict(source='textbook_glossary', role=role)))
        add(conn, 'game_item_solution', item_id=card, scoring_version='deci-1-rules',
            answer_json=encoded(item['answer']), feedback=item['feedback'])
        if prompts[meaning] == 1:
            add_spelling(conn, lesson, stem, ordinal, word)
    for card in board_pool(cards):
        add(conn, 'material_release_item', release_id=release, item_id=card)


def add_spelling(conn, lesson, stem, ordinal, word):
    spelling = word['head'].lower()
    competing = any(re.fullmatch('[a-z]+', form.lower()) and len(form) == len(spelling)
                    for form in word.get('variants', ()))
    if re.fullmatch('[a-z]{2,24}', spelling) and not competing:
        exercise(conn, f'{stem}-spell', lesson, word['ref'], 'spell', ordinal,
                 dict(clue=word['meaning_zh']), dict(accepted=[spelling]))


def book_counts(conn, volume):
    def count(query):
        return conn.execute(query, (volume.id,)).fetchone()[0]

    units = count('SELECT count(*) FROM deci_course_unit WHERE edition_id=?')
    lessons = count('''SELECT count(*) FROM deci_course_lesson l JOIN deci_course_unit u ON u.id=l.unit_id
                        WHERE u.edition_id=?''')
    pages = count('SELECT count(*) FROM deci_course_source_page WHERE edition_id=?')
    glossary = count('''SELECT count(DISTINCT t.id) FROM deci_learning_target t
        JOIN deci_lesson_target lt ON lt.target_id=t.id JOIN deci_course_lesson l ON l.id=lt.lesson_id
        WHERE t.edition_id=? AND lt.role='core'
          AND ((l.lesson_no=1 AND t.kind='vocabulary') OR t.id LIKE '%/gloss-l%')''')
    if (units, lessons, pages, glossary) != (8, 28, PDF_PAGES, volume.glossary_count):
        raise ValueError('The complete course is missing units, lessons, source pages or glossary entries.')
    return dict(edition=volume.id, units=units, lessons=lessons, glossary=glossary, pages=pages)


@click.command('course-mysql-import-beijing')
@click.option('--capture', type=click.File('rb'), required=True)
@click.option('--pdf', type=click.Path(exists=True, dir_okay=False, path_type=Path), required=True)
@click.option('--oss-config', type=click.Path(exists=True, dir_okay=False, path_type=Path),
              default=oss_config_path, envvar='DECI_COURSE_OSS_CONFIG')
@with_appcontext
def import_beijing(capture, pdf, oss_config):
    """Import the complete verified Beijing Grade 3A course and its OSS assets."""
    from ext import db

    if db.engine.dialect.name != 'mysql':
        raise click.ClickException('This command requires the application MySQL database.')
    try:
        book = json.load(capture)
        volume = VOLUMES.get(book.get('edition_key')) if isinstance(book, dict) else None
        if volume is None:
            raise ValueError('A verified Beijing Grade 3 edition is required.')
        validate_capture(book, volume)
        original = read_original(pdf, volume)
        checksum = digest(encoded(book).encode('utf-8'))
        with mysql_course_database(db.engine) as conn:
            _, _, prior = source_binding(conn, checksum, volume)
            if prior:
                click.echo(encoded(book_counts(conn, volume)))
                return
        click.echo('Publishing the original PDF, cover and page previews to private OSS.', err=True)
        assets = verified_assets(original, CourseOSS(oss_config), volume)
        with mysql_course_database(db.engine, write=True) as conn:
            stats = store_book(conn, book, checksum, assets, volume)
    except CourseSchemaMissing as error:
        raise click.ClickException('Install the MySQL course schema first.') from error
    except (KeyError, TypeError, ValueError, OSError) as error:
        raise click.ClickException(str(error)) from error
    click.echo(encoded(stats))
