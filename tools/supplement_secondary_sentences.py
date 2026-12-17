"""Collect all source-backed translations. Formal release requires review_textbooks."""

import argparse
from collections import Counter,defaultdict
from hashlib import sha256
import json
from pathlib import Path
import re

from capture_secondary_books import CAPTURE_ROOT,CJK,JUNIOR_A,JUNIOR_B,ROOT,clean,read
from import_primary_batch import engine_for
from import_secondary_books import checkpoint_plan,source_position
from deci.course_book_import import CaptureWrites
from deci.course_lab import add,encoded
from deci.course_mysql import mysql_course_database
from deci.writing_games import full_sentence


BILINGUAL = re.compile(r"(?:\d+\s+)?([A-Z][A-Za-z ,\-']+[.!?])\s*([\u3400-\u9fff].*[\u3002.!?])$")


def gather(folder):
    book=read(folder/'capture-checked.json');ident=folder.name
    pages={p['file_page']:p for p in book['pages']}
    grouped=defaultdict(list);seen=set();extra=[];maximum=15 if book['grade']==7 else 20
    def include(unit,page,en,zh,manual=False,base=False):
        signature=en.casefold().rstrip('.!?')
        if signature in seen or not full_sentence(en,maximum) or not CJK.search(zh):return
        if not source_position(en,pages[page]['text'],ident==JUNIOR_B):
            if manual:raise ValueError(f'No source match at {ident}/{page}: {en}')
            return
        row=dict(unit=unit,file_page=page,en=en,zh=zh)
        grouped[unit].append(row);seen.add(signature)
        if not base:extra.append(row)
    for row in book['samples']:include(row['unit'],row['file_page'],row['en'],row['zh'],base=True)
    for line in (ROOT/'tools/secondary_sentence_supplements.tsv').read_text(encoding='utf-8').splitlines():
        if not line.strip() or line.startswith('#'):continue
        key,unit,page,en,zh=line.split('|')
        if key==ident:include(int(unit),int(page),en,zh,manual=True)
    unit=None
    for page in book['pages']:
        no=page['file_page']
        if page['section']!='notes' and not (ident==JUNIOR_A and 141<=no<=144):continue
        for line in page['text'].splitlines():
            text=clean(line)
            marker=re.fullmatch(r'Unit\s+(\d+)',text,re.I)
            if marker:
                unit=int(marker[1])+int(ident in (JUNIOR_A,'cd1b44e52f16fdca'))
                continue
            if not unit:continue
            match=BILINGUAL.fullmatch(text)
            if match and match[1] not in ('There is clear divide between the two countries on that issue.',):
                include(unit,no,*match.groups())
    coverage={u['no']:len(grouped[u['no']]) for u in book['units']}
    return book,extra,coverage


def append(engine,book,rows):
    from tools.course_quality import checked_translation, sentence_corrections, translation_corrections
    sentences, translations = sentence_corrections(), translation_corrections()
    edition=book['edition'];first={}
    for number,(unit,*_) in enumerate(checkpoint_plan(book),1):first.setdefault(unit,number)
    with mysql_course_database(engine,write=True) as raw:
        existing={r[0] for r in raw.execute('SELECT text_en FROM deci_course_practice_text WHERE edition_id=? AND kind=?',(edition,'sentence'))}
        conn=CaptureWrites(raw)
        for row in rows:
            if row['en'] in existing:continue
            token=sha256(row['en'].encode()).hexdigest()[:20]
            prefix=edition+'/supplement-sentence-'+token;page=row['file_page'];unit=row['unit']
            line = row['en']
            if prefix in sentences:
                sha, source_page, original, revised = sentences[prefix]
                if (sha, source_page, original) != (book['source_sha256'], page, line):
                    raise ValueError(f'Changed supplemental source {prefix}')
                line = revised
            if line in existing:
                continue
            zh = checked_translation(translations, prefix, book['source_sha256'], page, line, row['zh'])
            existing.add(line)
            add(conn,'content_evidence',id=prefix+'-ref',source_id=edition+'/book',file_page=page,
                printed_label=str(page-book['page_offset']),locator_json=encoded(dict(unit_no=unit,lesson_no=first[unit],
                                                                                    section='reviewed_sentence',source_text=line)))
            add(conn,'course_practice_text',id=prefix,edition_id=edition,evidence_id=prefix+'-ref',kind='sentence',
                text_en=line,text_zh=zh,asset_id=None)
        conn.execute('SELECT 1')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',type=Path,default=CAPTURE_ROOT)
    parser.add_argument('--mysql-config',type=Path)
    args=parser.parse_args();results=[]
    for file in sorted(args.root.glob('*/capture-checked.json')):
        try:
            book,rows,coverage=gather(file.parent)
            print(book['edition'],dict(Counter(coverage.values())),len(rows))
            (file.parent/'sentence-supplement.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2),encoding='utf-8')
            results.append((book,rows))
        except ValueError as error:print(str(error))
    if not results:raise SystemExit(1)
    if args.mysql_config:
        engine=engine_for(args.mysql_config)
        try:
            for book,rows in results:append(engine,book,rows)
        finally:engine.dispose()
