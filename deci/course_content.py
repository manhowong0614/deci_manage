"""Read the imported textbook independently of a learner's checkpoint progress."""

import json
import re

from flask import jsonify, request

from .course_lab import database, media_url, preview, require
from .course_route_books import public, bookshelf

SECTION_LABELS = {
    'unit': '单元课文', 'front_matter': '封面、版权与目录', 'songs': '英语歌曲',
    'glossary': '分课词表', 'word_index': '字母索引', 'credits': '后记',
    'listening_scripts': '听力原文', 'grammar': '语法附录', 'alphabetical_index': '字母索引',
    'pronunciation': '语音附录', 'vocabulary': '词表', 'appendix': '附录',
    'unit_glossary': '单元词汇表', 'workbook': '练习册', 'notes': '课文注释',
    'irregular_verbs': '不规则动词表', 'back_matter': '后记及版权资料',
}


def source_pages(conn, book, unit_id=None):
    if hasattr(conn, 'has_table'):
        available = conn.has_table('deci_course_source_page')
    else:
        available = conn.execute("SELECT 1 FROM sqlite_master WHERE name='deci_course_source_page'").fetchone()
    if not available:
        return []
    scope = 'p.unit_id=?' if unit_id else 'p.unit_id IS NULL'
    rows = conn.execute(f'''SELECT p.text_layer,p.section,e.file_page,e.printed_label,e.locator_json
                            FROM deci_course_source_page p JOIN deci_content_evidence e ON e.id=p.evidence_id
                            WHERE p.edition_id=? AND {scope} ORDER BY e.file_page''',
                        (book, unit_id) if unit_id else (book,))
    pages = []
    for row in rows:
        locator = json.loads(row['locator_json'])
        image = media_url(f"{book}/{locator['image']}") if locator.get('image') else None
        pages.append(dict(number=row['file_page'], printed_label=row['printed_label'], section=row['section'],
                          title=locator.get('label') or SECTION_LABELS.get(row['section'], '教材资料'),
                          lesson_no=locator.get('lesson_no'), image_url=image,
                          text='' if image else row['text_layer']))
    return pages


def unit_outline(conn, book):
    return [dict(row) for row in conn.execute('''SELECT u.id,u.unit_no AS number,u.title,count(l.id) AS lesson_count
        FROM deci_course_unit u LEFT JOIN deci_course_lesson l ON l.unit_id=u.id
        WHERE u.edition_id=? GROUP BY u.id,u.unit_no,u.title ORDER BY u.unit_no''', (book,))]


def lesson_list(conn, unit):
    return [dict(row) for row in conn.execute('''SELECT id,lesson_no AS number,title FROM deci_course_lesson
        WHERE unit_id=? ORDER BY lesson_no,id''', (unit,))]


def lesson_material(conn, lesson_id):
    from .course_approval import approved
    index = approved(conn, lesson_id.split('/')[0])
    words = [dict(row) for row in conn.execute('''SELECT lt.id,t.id AS target_id,t.display_text AS en,s.meaning_zh AS zh,lt.role
        FROM deci_lesson_target lt JOIN deci_learning_target t ON t.id=lt.target_id
        JOIN deci_target_sense s ON s.id=lt.sense_id
        WHERE lt.lesson_id=? AND t.kind IN ('vocabulary','phrase') AND lt.role IN ('core','review')
        ORDER BY lt.order_no,lt.id''', (lesson_id,))]
    visible = []
    for row in words:
        key = row.pop('target_id')
        if index is not None:
            item = index.get(key)
            if not item or item.get('display')!=row['en'] or item['zh']!=row['zh']:
                continue
            row.update(senses=item['senses'],source_page=item['page'])
        visible.append(row)
    expressions = [dict(row) for row in conn.execute('''SELECT x.id,x.text_en AS en,x.text_zh AS zh
        FROM deci_expression x JOIN deci_lesson_target lt ON lt.id=x.lesson_target_id
        WHERE lt.lesson_id=? ORDER BY lt.order_no, x.id''', (lesson_id,))]
    return dict(words=visible, expressions=expressions)


def textbook_content(conn, book, unit_no=None, lesson_no=None, section=None):
    ident = book['id']
    units = unit_outline(conn, ident)
    result = dict(book=public(book))
    if section:
        pages = [page for page in source_pages(conn, ident) if page['section'] == section]
        require(pages, 'NOT_FOUND', '这部分教材资料暂未导入。', 404)
        return dict(result, section=dict(id=section, title=pages[0]['title']), pages=pages)
    if unit_no is None:
        sections = {}
        for page in source_pages(conn, ident):
            entry = sections.setdefault(page['section'], dict(id=page['section'], title=page['title'], page_count=0))
            entry['page_count'] += 1
        return dict(result, units=units, sections=list(sections.values()))

    unit = next((item for item in units if item['number'] == unit_no), None)
    require(unit, 'NOT_FOUND', '这册教材中没有这个单元。', 404)
    lessons = lesson_list(conn, unit['id'])
    pages = source_pages(conn, ident, unit['id'])
    if lesson_no is None:
        return dict(result, unit=unit, lessons=lessons, pages=[page for page in pages if page['lesson_no'] is None])

    lesson = next((item for item in lessons if item['number'] == lesson_no), None)
    require(lesson, 'NOT_FOUND', '这个单元中没有这课。', 404)
    return dict(result, unit=unit, lesson=lesson, pages=[page for page in pages if page['lesson_no'] == lesson_no],
                **lesson_material(conn, lesson['id']))


def content_view(conn, ident, args):
    book = next((item for item in bookshelf(conn) if item['id'] == ident), None)
    require(book, 'NOT_FOUND', '这册教材暂未导入。', 404)
    unit, lesson, section = (args.get(col) for col in ('unit', 'lesson', 'section'))
    require((unit is None or re.fullmatch('[0-9]{1,3}', unit))
            and (lesson is None or (unit and re.fullmatch('[0-9]{1,3}', lesson)))
            and (section is None or (unit is None and re.fullmatch('[a-z_]{1,64}', section))),
            'INVALID_REQUEST', '请选择有效的单元、课次或附录。', 400)
    return textbook_content(conn, book, int(unit) if unit else None, int(lesson) if lesson else None, section)


@preview.get('/book-content')
def book_content():
    with database() as conn:
        return jsonify(content_view(conn, request.args.get('book'), request.args))
