"""Representative rows for testing the existing textbook database contract."""
import json

from sqlalchemy import text

from ext import db


BOOK = 'fixture-2026-hs-1'
BOOK_URL = f'/learn/vocabulary/books/{BOOK}'
LESSON_URL = BOOK_URL + '/units/u1/lessons/l1'


def textbook_fixture():
    for sql in (
        'CREATE TABLE deyan_vocab_edition (edition_code VARCHAR(64) PRIMARY KEY, edition_name TEXT, edition_label TEXT)',
        'CREATE TABLE deyan_vocab_book (book_id VARCHAR(80) PRIMARY KEY, edition_code VARCHAR(64), title_zh TEXT, course_type TEXT, volume_no INTEGER)',
        'CREATE TABLE deyan_vocab_unit (book_id VARCHAR(80), unit_id TEXT, unit_no INTEGER, display_title TEXT, title_en TEXT, title_zh TEXT)',
        'CREATE TABLE deyan_vocab_lesson (book_id VARCHAR(80), unit_id TEXT, lesson_id TEXT, lesson_no INTEGER, title TEXT)',
        'CREATE TABLE deyan_vocab_entry (entry_id VARCHAR(160) PRIMARY KEY, book_id VARCHAR(80), unit_id TEXT, lesson_id TEXT, entry_no INTEGER, lesson_entry_no INTEGER, headword TEXT, gloss_zh TEXT, pos TEXT, is_active INTEGER, allow_spelling INTEGER, accepted_spellings JSON, card JSON)',
        "INSERT INTO deyan_vocab_edition VALUES ('pep-fixture', '人教', '测试版')",
        "INSERT INTO deyan_vocab_book VALUES (:book, 'pep-fixture', '练习第一册', 'compulsory', 1)",
        "INSERT INTO deyan_vocab_unit VALUES (:book, 'u1', 1, 'Unit 1 · School', 'School', '学校')",
        "INSERT INTO deyan_vocab_lesson VALUES (:book, 'u1', 'l1', 1, 'School (1)')",
    ):
        db.session.execute(text(sql), {'book':BOOK} if ':book' in sql else {})
    for i, (word,gloss,active,spelling,accepted) in enumerate((
        ('colour','颜色',1,1,['colour','color']), ('a few','一些',1,0,[]), ('unlisted','不展示',0,1,[])),1):
        card = dict(pronunciations=[dict(ipa='/ˈkʌlə/')],examples=[dict(en='Choose a colour.',zh='选择一种颜色。')]) if i==1 else {}
        db.session.execute(text("""
            INSERT INTO deyan_vocab_entry VALUES (:id,:book,'u1','l1',:order,:order,:word,:gloss,'',
                                                 :active,:spelling,:accepted,:card)
        """), dict(id=f'fixture-entry-{i}',book=BOOK,order=i,word=word,gloss=gloss,active=active,
                  spelling=spelling,accepted=json.dumps(accepted),card=json.dumps(card)))
    db.session.commit()
