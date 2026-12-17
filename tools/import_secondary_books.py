"""Validate and import the source-traced secondary textbook batch into MySQL."""

import argparse
from collections import Counter, defaultdict
from hashlib import file_digest
import json
from math import ceil
from pathlib import Path
import re

from capture_secondary_books import CAPTURE_ROOT,CJK,JUNIOR_B,ROOT,clean,read,word_key
from import_primary_batch import batch_files, engine_for
from deci.course_book_import import CaptureWrites,store_captured_book
from deci.course_lab import add,encoded


def squashed(text):
    return ''.join(c for c in clean(text).casefold() if c.isalnum())


def source_position(english,page,ocr):
    if ocr:return squashed(english) in squashed(page)
    return clean(english).casefold() in clean(page).casefold()


def prepare(folder):
    book=read(folder/'capture-draft.json')
    source=Path(book['source']['source'])
    with source.open('rb') as stream:
        if file_digest(stream,'sha256').hexdigest()!=book['source_sha256']:
            raise ValueError(f'Source hash changed: {source.name}')
    pages={p['file_page']:p for p in book['pages']}
    if list(pages)!=list(range(1,book['source']['pages']+1)):
        raise ValueError('Pages must be complete and ordered.')
    ocr=folder.name==JUNIOR_B
    for line in (ROOT/'tools/secondary_sentence_samples.tsv').read_text(encoding='utf-8').splitlines():
        if line.startswith('#') or not line.strip():continue
        ident,number,page,en,zh=line.split('|')
        if ident!=folder.name:continue
        number,page=int(number),int(page)
        if not source_position(en,pages[page]['text'],ocr):
            raise ValueError(f'Sentence has no matching source on page {page}: {en}')
        book['samples'].append(dict(unit=number,file_page=page,printed_page=pages[page]['printed_page'] or page-book['page_offset'],
                                    en=en,source_en=en,zh=zh,adapted=False))
    units={r['no'] for r in book['units']}
    for r in book['samples']:
        p = pages.get(r['file_page'])
        if not p or r['unit'] not in units or p.get('unit_no') not in (None,r['unit']):
            raise ValueError('Sentence outside its source unit.')
    seen=set()
    for row in book['entries']:
        if (row['unit'] not in units or row['file_page'] not in pages or not CJK.search(row['zh'])
                or not re.fullmatch(r"[A-Za-z0-9À-ž()\-][A-Za-z0-9À-ž ’'.,!()&\-/?:…]*",row['term'])
                or re.search(r'[\u0000-\u001f\ue000-\uf8ff]',row['phonetic']+row['term']+row['zh'])
                or not row.get('senses') or not all(CJK.search(sense['zh']) for sense in row['senses'])):
            raise ValueError(f'Malformed vocabulary or evidence: {row}')
        evidence=(row['file_page'],row.get('column'),row.get('y'),row['term'])
        if evidence in seen:raise ValueError(f'Duplicate source row: {row}')
        seen.add(evidence)
        if row['term']=='quit' and 'quitted' in row['phonetic']:
            row['phonetic']=row['phonetic'].split(' / ')[0]
    if set(r['unit'] for r in book['entries'])!=units:
        raise ValueError('Every unit must have source vocabulary.')
    book['review_state']='ocr_source_checked' if ocr else 'source_checked'
    book['isbn']=book['isbn'] or ''
    file=folder/'capture-checked.json'
    data=json.dumps(book,ensure_ascii=False,indent=2).encode('utf-8')
    file.write_bytes(data)
    return book,data


def checkpoint_plan(book):
    groups=defaultdict(list)
    for i,row in enumerate(book['entries'],1):groups[row['unit']].append((i,row))
    result=[]
    for unit,rows in sorted(groups.items()):
        n=ceil(len(rows)/15)
        for i in range(n):result.append((unit,'vocab',i+1,n,rows[i*len(rows)//n:(i+1)*len(rows)//n]))
    return result


def practice_text(conn,book,checkpoints):
    edition=book['edition'];offset=book['page_offset'];numbers={}
    for number,(unit,section,index,_,rows) in enumerate(checkpoints,1):
        for i,_ in rows:numbers[i]=number
    by_unit=defaultdict(list)
    for i,r in enumerate(book['entries'],1):
        words=r['term'].split()
        if r.get('proper') or not 2<=len(words)<=9 or not re.fullmatch(r"[a-z][A-Za-z' -]+",r['term']):continue
        if r.get('source_type')=='alphabetical_index':continue
        by_unit[r['unit']].append((i,r))
    first_checkpoints={}
    for seq,(unit,*_) in enumerate(checkpoints,1):first_checkpoints.setdefault(unit,seq)
    rows=[]
    for unit,items in sorted(by_unit.items()):
        unique={}
        for i,r in items:unique.setdefault(word_key(r['term']),(i,r))
        for i,r in unique.values():
            rows.append((f'phrase-{i:04}',r['file_page'],unit,numbers[i],'phrase',r['term'],r['zh']))
    from tools.course_quality import checked_translation, sentence_corrections, translation_corrections
    fixes = sentence_corrections()
    translations = translation_corrections()
    for i,r in enumerate(book['samples'],1):
        if r.get('adapted') or r.get('source_en',r['en']) != r['en']:
            continue
        line = r['en']
        fix = fixes.get(f'{edition}/practice-sentence-{i:03}')
        if fix:
            sha,page,old,new = fix
            if (sha,page)!=(book['source_sha256'],r['file_page']) or line not in (old,new):
                raise ValueError(f'Recheck source sentence {i} of {edition}')
            line = new
        zh = checked_translation(translations, f'{edition}/practice-sentence-{i:03}',
                                 book['source_sha256'],r['file_page'],line,r['zh'])
        rows.append((f'sentence-{i:03}',r['file_page'],r['unit'],first_checkpoints[r['unit']],'sentence',line,zh))
    source=edition+'/book'
    for key,page,unit,lesson,kind,en,zh in rows:
        evidence=edition+'/practice-'+key+'-ref'
        add(conn,'content_evidence',id=evidence,source_id=source,file_page=page,printed_label=str(page-offset),
            locator_json=encoded(dict(unit_no=unit,lesson_no=lesson,section='reviewed_'+kind,source_text=en)))
        add(conn,'course_practice_text',id=edition+'/practice-'+key,edition_id=edition,evidence_id=evidence,
            kind=kind,text_en=en,text_zh=zh,asset_id=None)
    return dict(Counter(r[4] for r in rows))


def store_book(conn,book,data):
    from tools.course_quality import secondary_entries
    book = dict(book,entries=list(secondary_entries(book)))
    edition=book['edition'];checkpoints=checkpoint_plan(book)
    stock=3 if book['stage']=='高中' else 2
    route=dict(title=book['title'],stage=book['stage'],grade=book['grade'],edition=book['publisher'],volume=book['volume'],label='关',
               counts=dict(match=stock,spell=stock,phrase=1,sentence=1),optional=['phrase','sentence'],pass_percent=80,
               unit_labels={str(u['no']):u['label'] for u in book['units']})
    exists=bool(conn.execute('SELECT 1 FROM deci_course_edition WHERE id=?',(edition,)).fetchone())
    buffered=CaptureWrites(conn)
    result=store_captured_book(buffered,book,data,route,checkpoints,sentence_section='vocab',page_offset=book['page_offset'],local_only=False)
    if not exists:
        result['practice_text']=practice_text(buffered,book,checkpoints)
        buffered.execute('SELECT 1')
    return dict(result,existing=exists)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',type=Path,default=CAPTURE_ROOT)
    parser.add_argument('--mysql-config',type=Path,required=True)
    parser.add_argument('--prepare',action='store_true')
    parser.add_argument('--apply',action='store_true')
    args=parser.parse_args()
    engine=engine_for(args.mysql_config)
    results=[]
    try:
        for file in batch_files(args.root,draft=args.prepare):
            folder=file.parent
            try:
                if args.prepare:book,data=prepare(folder)
                else:
                    data=(folder/'capture-checked.json').read_bytes();book=json.loads(data)
                with engine.connect() as db:
                    transaction=db.begin()
                    from deci.course_mysql import MySQLCourseConnection
                    conn=MySQLCourseConnection(db)
                    conn.execute('SELECT id FROM deci_course_write_lock WHERE id=1 FOR UPDATE')
                    result=store_book(conn,book,data)
                    if not result['existing']:
                        from tools.review_textbooks import stage_capture
                        result['review']=stage_capture(conn,folder/'capture-checked.json',book['edition'])
                    if args.apply:transaction.commit()
                    else:transaction.rollback()
                result['committed']=args.apply
            except Exception as error:
                result=dict(source=folder.name,error=str(error),committed=False)
            results.append(result);print(json.dumps(result,ensure_ascii=False),flush=True)
    finally:engine.dispose()
    output=args.root/('import-results.json' if args.apply else 'preflight-results.json')
    output.write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding='utf-8')
    if not results or any('error' in r for r in results):raise SystemExit(1)


if __name__=='__main__':main()
