"""Import checked primary textbook captures transactionally into an explicit MySQL target."""

import argparse
from collections import defaultdict
import configparser
from hashlib import sha256
import json
from math import ceil
from pathlib import Path
import re
import sys

from sqlalchemy import create_engine, URL

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from config import application_database_url
from deci.course_book_import import CaptureWrites, check_new_pdf, exercise
from deci.course_lab import add, encoded
from deci.course_route import build_round, catalog


def engine_for(path):
    config=configparser.ConfigParser(interpolation=None)
    config.read(path,encoding='utf-8-sig')
    section=config['MYSQL']
    target = application_database_url(URL.create('mysql+pymysql',database=section.get('database')))
    if target.database!='deci':
        raise ValueError('Expected the dedicated deci database')
    url = target.set(username=section['user'], password=section['password'],
                     host=section['host'], port=section.getint('port',3306), database=section['database'],
                     query={'charset':'utf8mb4'})
    return create_engine(url, hide_parameters=True,
                         connect_args={'connect_timeout':8},pool_pre_ping=True)


def batch_files(root, *, draft=False, only=''):
    """Resolve the complete batch before the first import or audio write."""
    sources = {p.parent.name:p for p in root.glob('*/source.json')}
    filename = 'capture-draft.json' if draft else 'capture-checked.json'
    actual = {p.parent.name:p for p in root.glob('*/'+filename)}
    inventory = root/'inventory.json'
    if inventory.exists():
        rows = json.loads(inventory.read_bytes())['books']
        expected = {r['data_dir']:r['sha256'] for r in rows}
        if len(expected)!=len(rows) or len(set(expected.values()))!=len(rows):
            raise ValueError('Duplicate source PDF in inventory')
    else:
        expected = {name:json.loads(path.read_bytes())['sha256'] for name,path in sources.items()}
    if not expected or set(expected)!=sources.keys():
        raise ValueError('Source folders and inventory do not match')
    selected = set(only.split(',')) if only else set(expected)
    if not selected <= expected.keys() or (not only and actual.keys()!=selected):
        raise ValueError('Check the batch inventory and missing or extra captures')
    files, editions, hashes = [], set(), set()
    for name in sorted(selected):
        if name not in actual:
            raise ValueError(f'Missing {filename} for {name}')
        capture = json.loads(actual[name].read_bytes())
        sha = expected[name]
        if (not sha or sha!=json.loads(sources[name].read_bytes())['sha256']
                or sha!=capture['source_sha256'] or sha in hashes
                or not capture['edition'] or capture['edition'] in editions):
            raise ValueError(f'Check PDF hash and unique edition for {name}')
        hashes.add(sha)
        editions.add(capture['edition'])
        files.append(actual[name])
    return files


def primary_grade(book):
    grade = book.get('grade')
    if book.get('stage') != '小学' or type(grade) is not int or not 1 <= grade <= 6:
        raise ValueError('Check primary school grade and stage.')
    if grade == 3 and book['publisher'] == '北京版':
        raise ValueError('Excluded third-grade edition.')
    return grade


def import_book(conn,book,data):
    from deci.phonics_store import sync_edition
    edition=book['edition'];checksum=sha256(data).hexdigest()
    prior=conn.execute('SELECT package_sha256 FROM deci_course_edition WHERE id=?',(edition,)).fetchone()
    if prior:
        if prior[0]!=checksum:raise ValueError('Existing edition has a different capture; refusing to overwrite it.')
        sync_edition(conn,edition)
        return dict(edition=edition,existing=True)
    if book.get('review_state') not in ('source_checked','ocr_source_checked'):
        raise ValueError('Capture has not passed source checks.')
    grade = primary_grade(book)
    check_new_pdf(conn,book['source_sha256'])
    route=dict(title=book['title'],stage='小学',grade=grade,edition=book['publisher'],volume=book['volume'],label='关',
               counts=dict(match=2,spell=2,phrase=1,sentence=0),optional=['phrase'],pass_percent=80)
    from tools.course_quality import checked_entries
    entries=list(checked_entries(book))
    manifest=dict(publisher=book['publisher'],stage='小学',grade=grade,volume=book['volume'],route=route,local_only=False,
                  source_review=book['review_state'],coverage=dict(main_vocabulary=len(entries)),
                  checkpoint_rule='按原书单元均衡拆分词汇关；词汇较少的单元补充已学词复习。')
    key=lambda value:f'{edition}/{value}'
    def insert(table,ident,**fields):
        add(conn,table,id=key(ident),**fields)
        return key(ident)
    def evidence(ident,page,**locator):
        return insert('content_evidence',ident,source_id=key('book'),file_page=page,printed_label=None,locator_json=encoded(locator))
    add(conn,'course_edition',id=edition,title=book['title'],isbn=book.get('isbn',''),package_sha256=checksum,manifest_json=encoded(manifest))
    insert('content_source','book',edition_id=edition,file_sha256=book['source_sha256'],
           metadata_json=encoded(dict(filename=book['source_filename'],usage='course_source',publisher=book['publisher'])))
    units={}
    for unit in book['units']:
        no=unit['no'];ref=evidence(f'unit-{no}-ref',unit['file_page'],title=unit['title'],section='glossary')
        units[no]=insert('course_unit',f'u{no:02}',edition_id=edition,unit_no=no,title=unit['title'],evidence_id=ref)
    for page in book['pages']:
        no=page['file_page'];ref=evidence(f'page-{no:03}-ref',no,section=page['section'])
        add(conn,'course_source_page',evidence_id=ref,edition_id=edition,unit_id=units.get(page.get('unit_no')),
            section=page['section'],text_layer=page['text'],review_state='layout_review_pending' if page['text'].strip() else 'image_only')
    by_unit=defaultdict(list);all_rows=[]
    for i,row in enumerate(entries,1):
        stem=f'vocab-{i:04}';ref=evidence(stem+'-ref',row['file_page'],column=row['column'],y=row['y'],
                                       raw=row['raw'],unit=row['unit'],reference_page=row.get('reference_page'),source_type='unit_glossary',
                                       transcription_correction=row.get('correction'))
        term=row['term'];target=insert('learning_target',stem,edition_id=edition,kind='phrase' if ' ' in term else 'vocabulary',display_text=term,evidence_id=ref)
        sense=insert('target_sense',stem+'-sense',target_id=target,order_no=1,meaning_zh=row['zh'],evidence_id=ref)
        for j,surface in enumerate(dict.fromkeys([term,*row.get('variants',[])])):
            form=insert('target_form',stem+f'-form-{j}',target_id=target,surface=surface,kind='head' if not j else 'variant')
            if not j and row.get('phonetic'):
                add(conn,'form_phonetic',form_id=form,locale='en',notation='IPA',variant='textbook',ipa=row['phonetic'],
                    source_url=f'course-source://{edition}/page/{row["file_page"]}')
        item=dict(row,index=i,target=target,sense=sense,ref=ref)
        by_unit[row['unit']].append(item);all_rows.append(item)
    previous=[];steps=0;review_links=0
    for unit in sorted(units):
        core=by_unit[unit]
        if not core:raise ValueError(f'Unit {unit} has no vocabulary.')
        groups=ceil(len(core)/15)
        for index in range(groups):
            steps+=1;group=core[index*len(core)//groups:(index+1)*len(core)//groups]
            cards=[(row,'core') for row in group]
            def spellable(items):
                return {row['term'].lower() for row in items if re.fullmatch('[a-z]{2,24}',row['term'].lower())}
            if len({row['term'].casefold() for row in group})<6 or len(spellable(group))<4:
                seen={row['term'].casefold() for row in group}
                for row in reversed(previous):
                    if row['term'].casefold() not in seen and re.fullmatch('[a-z]{2,24}',row['term'].lower()):
                        cards.append((row,'review'));seen.add(row['term'].casefold());review_links+=1
                        if len(seen)>=8 and len(spellable([row for row,_ in cards]))>=4:break
            mark=f'u{unit:02}-words-{index+1:02}'
            lesson=insert('course_lesson',mark,unit_id=units[unit],lesson_no=steps,title=f'词汇 {index+1}',evidence_id=group[0]['ref'])
            release=insert('material_release',mark+'-match',lesson_id=lesson,game_code='R01',created_at=0,state='local_preview')
            spells=set();spell_no=phrase_no=0
            for order,(row,role) in enumerate(cards,1):
                stem=mark+f'-item-{order:03}';term=row['term'];zh=row['zh']
                link=insert('lesson_target',stem,lesson_id=lesson,target_id=row['target'],sense_id=row['sense'],order_no=order,role=role)
                item=insert('game_item',stem+'-match',lesson_target_id=link,expression_id=None,game_code='R01',variant='primary-glossary-v1',
                            difficulty='normal',training_category='recognize',face_json=encoded(dict(cards=[dict(id='en',label=term),dict(id='zh',label=zh)])),
                            metadata_json=encoded(dict(source='unit_glossary',role=role,local_only=False)))
                add(conn,'game_item_solution',item_id=item,scoring_version='deci-1-rules',answer_json=encoded(dict(pair=['en','zh'])),feedback=f'{term} · {zh}')
                add(conn,'material_release_item',release_id=release,item_id=item)
                word=term.lower()
                if re.fullmatch('[a-z]{2,24}',word) and word not in spells:
                    spells.add(word);spell_no+=1
                    exercise(conn,key(stem+'-spell'),lesson,row['ref'],'spell',spell_no,dict(clue=zh),dict(accepted=[word]))
                if re.fullmatch(r"[A-Za-z][A-Za-z' -]+ [A-Za-z' -]+",term):
                    foils=list(dict.fromkeys(r['term'] for r in core if r['term']!=term and r['zh']!=zh))[:3]
                    if foils:
                        phrase_no+=1
                        exercise(conn,key(stem+'-phrase'),lesson,row['ref'],'phrase',phrase_no,
                                 dict(clue=zh,options=[dict(id=f'o{j}',label=value) for j,value in enumerate([term,*foils])]),
                                 dict(choice='o0',expected=term))
        previous.extend(core)
    # This flushes batched parent/child writes before the application validates every checkpoint.
    lessons=catalog(conn,edition)
    for lesson in lessons:
        try:build_round(conn,lesson,policy=route)
        except Exception as error:raise ValueError(f'{edition}, unit {lesson["unit_no"]}, lesson {lesson["lesson_no"]} cannot open: {error}') from error
    sync_edition(conn,edition)
    return dict(edition=edition,units=len(units),words=len(all_rows),checkpoints=steps,pages=len(book['pages']),review_links=review_links)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',type=Path,required=True)
    parser.add_argument('--mysql-config',type=Path,required=True)
    parser.add_argument('--apply',action='store_true',help='Commit checked captures; otherwise validate and roll back.')
    parser.add_argument('--only',default='')
    args=parser.parse_args();engine=engine_for(args.mysql_config);results=[]
    try:
        for file in batch_files(args.root,only=args.only):
            data=file.read_bytes();book=json.loads(data)
            try:
                with engine.connect() as connection:
                    transaction=connection.begin()
                    from deci.course_mysql import MySQLCourseConnection
                    conn=MySQLCourseConnection(connection)
                    conn.execute('SELECT id FROM deci_course_write_lock WHERE id=1 FOR UPDATE')
                    result=import_book(CaptureWrites(conn),book,data)
                    if not result.get('existing'):
                        from tools.review_textbooks import stage_capture
                        result['review']=stage_capture(conn,file,book['edition'])
                    if args.apply:transaction.commit()
                    else:transaction.rollback()
                result['committed']=args.apply
            except Exception as error:
                result=dict(edition=book['edition'],error=str(error),committed=False)
            results.append(result);print(json.dumps(result,ensure_ascii=False),flush=True)
            (args.root/('import-results.json' if args.apply else 'preflight-results.json')).write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding='utf-8')
    finally:engine.dispose()
    if not results or any('error' in r for r in results):
        raise SystemExit(1)


if __name__=='__main__':main()
