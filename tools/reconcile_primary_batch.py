"""Append newly recovered source rows and correct glosses without replacing existing IDs."""

from collections import defaultdict
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re

from capture_primary_batch import ROOT,OCR_RANGES,extract
from check_primary_captures import check
from import_primary_batch import engine_for
from deci.course_mysql import mysql_course_database
from deci.course_book_import import CaptureWrites,exercise
from deci.course_lab import add,encoded
from deci.course_route import build_round,catalog


def location(row):return row['file_page'],row['column'],row['y']


def prepare(ident):
    folder=ROOT/ident;file=folder/'capture-checked.json';backup=folder/'capture-before-reconciliation.json'
    if not backup.exists():backup.write_bytes(file.read_bytes())
    old=json.loads(backup.read_bytes())
    current=file.read_bytes()
    if json.loads(current).get('page_mapping'):
        return old,json.loads(current),current
    extract(ident,*OCR_RANGES[ident],ocr=True);check(folder)
    new=json.loads(file.read_bytes());by_location={location(row):row for row in new['entries']}
    preserved=[]
    for row in old['entries']:
        replacement=by_location.pop(location(row))
        if row['term']!=replacement['term']:raise ValueError(f'Unexpected form change: {row["term"]} -> {replacement["term"]}')
        preserved.append(replacement)
    extra=[row for row in new['entries'] if location(row) in by_location]
    new['entries']=preserved+extra
    data=json.dumps(new,ensure_ascii=False,indent=2).encode('utf-8');file.write_bytes(data)
    return old,new,data


def apply(engine,old,book,data):
    edition=book['edition'];key=lambda x:edition+'/'+x
    with mysql_course_database(engine,write=True) as raw:
        manifest=json.loads(raw.execute('SELECT manifest_json FROM deci_course_edition WHERE id=?',(edition,)).fetchone()[0])
        count=raw.execute('SELECT count(*) FROM deci_learning_target WHERE edition_id=?',(edition,)).fetchone()[0]
        if count==len(book['entries']) and raw.execute('SELECT package_sha256 FROM deci_course_edition WHERE id=?',(edition,)).fetchone()[0]==sha256(data).hexdigest():return
        if count!=len(old['entries']):raise ValueError('Unexpected pre-existing vocabulary count.')
        conn=CaptureWrites(raw)
        def insert(table,ident,**fields):add(conn,table,id=key(ident),**fields);return key(ident)
        for i,(before,after) in enumerate(zip(old['entries'],book['entries']),1):
            target=key(f'vocab-{i:04}')
            if before['zh']==after['zh']:continue
            raw.execute('UPDATE deci_target_sense SET meaning_zh=? WHERE target_id=?',(after['zh'],target))
            for item in raw.execute('SELECT i.id,i.face_json FROM deci_game_item i JOIN deci_lesson_target lt ON lt.id=i.lesson_target_id WHERE lt.target_id=?',(target,)).fetchall():
                face=json.loads(item['face_json'])
                for card in face['cards']:
                    if card['id']=='zh':card['label']=after['zh']
                raw.execute('UPDATE deci_game_item SET face_json=? WHERE id=?',(encoded(face),item['id']))
                raw.execute('UPDATE deci_game_item_solution SET feedback=? WHERE item_id=?',(after['term']+' · '+after['zh'],item['id']))
            for item in raw.execute('SELECT a.id,a.face_json FROM deci_course_activity a JOIN deci_learning_target t ON t.evidence_id=a.evidence_id WHERE t.id=?',(target,)).fetchall():
                face=json.loads(item['face_json']);face['clue']=after['zh']
                raw.execute('UPDATE deci_course_activity SET face_json=? WHERE id=?',(encoded(face),item['id']))
        groups=defaultdict(list)
        existing_units={r[0] for r in raw.execute('SELECT unit_no FROM deci_course_unit WHERE edition_id=?',(edition,))}
        for unit in book['units']:
            if unit['no'] not in existing_units:
                ref=insert('content_evidence',f'unit-{unit["no"]}-ref',source_id=key('book'),file_page=unit['file_page'],printed_label=None,locator_json=encoded(dict(title=unit['title'])))
                insert('course_unit',f'u{unit["no"]:02}',edition_id=edition,unit_no=unit['no'],title=unit['title'],evidence_id=ref)
        for i,row in enumerate(book['entries'][count:],count+1):
            stem=f'vocab-{i:04}';term=row['term'];zh=row['zh']
            ref=insert('content_evidence',stem+'-ref',source_id=key('book'),file_page=row['file_page'],printed_label=None,
                       locator_json=encoded(dict(raw=row['raw'],column=row['column'],y=row['y'],unit=row['unit'],transcription_correction=row.get('correction'))))
            target=insert('learning_target',stem,edition_id=edition,kind='phrase' if ' ' in term else 'vocabulary',display_text=term,evidence_id=ref)
            sense=insert('target_sense',stem+'-sense',target_id=target,order_no=1,meaning_zh=zh,evidence_id=ref)
            for j,surface in enumerate([term,*row.get('variants',[])]):insert('target_form',stem+f'-form-{j}',target_id=target,surface=surface,kind='head' if not j else 'variant')
            groups[row['unit']].append((i,row,target,sense,ref,'core'))
        number=conn.execute('SELECT MAX(l.lesson_no) FROM deci_course_lesson l JOIN deci_course_unit u ON u.id=l.unit_id WHERE u.edition_id=?',(edition,)).fetchone()[0]
        for unit,entries in groups.items():
            cards=list(entries);seen={r[1]['term'].lower() for r in cards}
            for i,row in enumerate(book['entries'][:count],1):
                if row['unit']>unit or row['term'].lower() in seen or not re.fullmatch('[a-z]{2,24}',row['term'].lower()):continue
                target=key(f'vocab-{i:04}')
                cards.append((i,row,target,target+'-sense',target+'-ref','review'));seen.add(row['term'].lower())
                if len(seen)>=10:break
            number+=1;mark=f'u{unit:02}-supplement-01'
            lesson=insert('course_lesson',mark,unit_id=key(f'u{unit:02}'),lesson_no=number,title='词汇补充与复习',evidence_id=entries[0][4])
            release=insert('material_release',mark+'-match',lesson_id=lesson,game_code='R01',created_at=0,state='local_preview')
            spell=0
            for order,(_,row,target,sense,ref,role) in enumerate(cards,1):
                term=row['term'];zh=row['zh'];stem=mark+f'-item-{order:03}'
                link=insert('lesson_target',stem,lesson_id=lesson,target_id=target,sense_id=sense,order_no=order,role=role)
                item=insert('game_item',stem+'-match',lesson_target_id=link,expression_id=None,game_code='R01',variant='primary-glossary-v1',difficulty='normal',training_category='recognize',
                            face_json=encoded(dict(cards=[dict(id='en',label=term),dict(id='zh',label=zh)])),metadata_json=encoded(dict(source='unit_glossary',role=role)))
                add(conn,'game_item_solution',item_id=item,scoring_version='deci-1-rules',answer_json=encoded(dict(pair=['en','zh'])),feedback=term+' · '+zh)
                add(conn,'material_release_item',release_id=release,item_id=item)
                if re.fullmatch('[a-z]{2,24}',term.lower()):
                    spell+=1;exercise(conn,key(stem+'-spell'),lesson,ref,'spell',spell,dict(clue=zh),dict(accepted=[term.lower()]))
        manifest['coverage']['main_vocabulary']=len(book['entries'])
        conn.execute('UPDATE deci_course_edition SET package_sha256=?,manifest_json=? WHERE id=?',(sha256(data).hexdigest(),encoded(manifest),edition))
        for lesson in catalog(conn,edition):build_round(conn,lesson,policy=manifest['route'])
        from deci.phonics_store import sync_edition
        sync_edition(conn,edition)
    print(edition+': recovered '+str(len(book['entries'])-count)+' original vocabulary rows',flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mysql-config',type=Path,required=True)
    args=parser.parse_args();engine=engine_for(args.mysql_config)
    try:
        for ident in OCR_RANGES:
            old,book,data=prepare(ident);apply(engine,old,book,data)
    finally:engine.dispose()
