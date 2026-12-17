"""Transactional importer for edition-specific, source-traced textbook captures."""

from collections import defaultdict
from hashlib import sha256
import json
from pathlib import Path
import re

import click
from flask.cli import with_appcontext

from .course_lab import add, conn_for, encoded, lab_file
from .course_practice import normal
from .phonics_store import sync_edition

SOURCE_SCHEMA=Path(__file__).with_name('course_source_page_schema.sql')
PRACTICE_SCHEMA=SOURCE_SCHEMA.with_name('course_practice_schema.sql')


class CaptureWrites:
    """Batch inserts in first-use order, which follows the foreign-key parents."""

    def __init__(self, connection):
        self.connection=connection
        self.pending=defaultdict(list)

    def execute(self, statement, parameters=()):
        if statement.startswith('INSERT INTO `deci_'):
            self.pending[statement].append(tuple(parameters))
            return None
        for insert, records in self.pending.items():
            self.connection.insert_many(insert,records)
        self.pending.clear()
        return self.connection.execute(statement,parameters)

def check_new_pdf(conn, file_sha):
    """Check under the import lock before writing a different edition ID."""
    source = conn.execute('SELECT edition_id FROM deci_content_source WHERE file_sha256=?',
                          (file_sha,)).fetchone()
    if source:
        raise ValueError(f'PDF already registered in {source[0]}. Review the existing source.')


def phrase(row):
    value=row['term']
    return bool(re.fullmatch(r"[a-z][A-Za-z'’ -]+ [A-Za-z'’ -]+",value) and not re.search(r'\b(?:sb|sth)\b',value))


def import_captured_book(db_file,book,data,route,checkpoints,*,sentence_section,page_offset):
    """Import a checked, edition-specific capture into the shared local course tables."""
    path=lab_file(db_file)
    if not path.is_file():
        raise ValueError('Use the existing isolated textbook database.')
    conn=conn_for(path)
    try:
        conn.executescript(SOURCE_SCHEMA.read_text(encoding='utf-8'))
        conn.executescript(PRACTICE_SCHEMA.read_text(encoding='utf-8'))
        conn.execute('BEGIN IMMEDIATE')
        stats=store_captured_book(conn,book,data,route,checkpoints,sentence_section=sentence_section,
                                  page_offset=page_offset,local_only=True)
        if conn.execute('PRAGMA foreign_key_check').fetchone():
            raise ValueError('A textbook source relationship is broken.')
        conn.commit()
        return stats
    finally:
        conn.close()


def store_captured_book(conn,book,data,route,checkpoints,*,sentence_section,page_offset,local_only):
    """Write and validate a verified capture within the caller's transaction."""
    edition_id,file_sha=book['edition'],book['source_sha256']
    package=sha256(data).hexdigest()
    prior=conn.execute('SELECT package_sha256 FROM deci_course_edition WHERE id=?',(edition_id,)).fetchone()
    if prior:
        if prior[0]!=package:
            raise ValueError('This edition already has a different source capture. Do not overwrite student progress.')
        sync_edition(conn,edition_id)
        return statistics(conn,edition_id)

    check_new_pdf(conn,file_sha)

    def key(val):
        return f'{edition_id}/{val}'

    def insert(table,name,**fields):
        ident=key(name)
        add(conn,table,id=ident,**fields)
        return ident

    source=key('book')

    def evidence(name,page,printed,**loc):
        return insert('content_evidence',name,source_id=source,file_page=page,
                      printed_label=str(printed) if printed is not None else None,locator_json=encoded(loc))

    meta=dict(publisher=book['publisher'],stage=book['stage'],grade=book['grade'],volume=book['volume'],
              isbn_state='printed' if book['isbn'] else 'not_printed_in_supplied_copy',route=route,local_only=local_only,
              coverage=dict(main_vocabulary=len(book['entries']),primary_vocabulary=len(book['primary'])),source_review='user_pdf_verified')
    add(conn,'course_edition',id=edition_id,title=book['title'],isbn=book['isbn'] or '',package_sha256=package,manifest_json=encoded(meta))
    add(conn,'content_source',id=source,edition_id=edition_id,file_sha256=file_sha,
        metadata_json=encoded(dict(filename=book['source_filename'],usage='local_only' if local_only else 'course_source',publisher=book['publisher'])))
    units={}
    for unit in book['units']:
        n=unit['no'];ref=evidence(f'unit-{n}-ref',unit['file_page'],unit['file_page']-page_offset,
                                 title=unit['title'],**({'unit_label':unit['label']} if 'label' in unit else {}))
        units[n]=insert('course_unit',f'u{n:02}',edition_id=edition_id,unit_no=n,title=unit['title'],evidence_id=ref)
    for page in book['pages']:
        no=page['file_page']
        ref=evidence(f'page-{no:03}',no,page['printed_page'],section=page['section'])
        add(conn,'course_source_page',evidence_id=ref,edition_id=edition_id,unit_id=units.get(page['unit_no']),
            section=page['section'],text_layer=page['text'],review_state='layout_review_pending' if page['text'].strip() else 'image_only')

    by_unit=defaultdict(list)
    for row in book['entries']:
        if phrase(row) and row['term'] not in [r['term'] for r in by_unit[row['unit']]]:
            by_unit[row['unit']].append(row)
    samples=defaultdict(list)
    for row in book['samples']:
        if not row.get('adapted') and row['en']==row['source_en']:
            samples[row['unit']].append(row)
    for step,(unit,section,index,size,rows) in enumerate(checkpoints,1):
        sample=samples[unit] if section==sentence_section and index==size else []
        mark=f'u{unit:02}-{section.lower()}{index:02}'
        anchor=rows[0][1].get('reference_page')
        file_page=anchor+page_offset if anchor is not None else rows[0][1]['file_page']
        first=evidence(mark+'-ref',file_page,file_page-page_offset,section=section,group=index)
        title=(f'Section {section} · ' if section in ('A','B') else '')+f'词汇 {index}'+('与句型' if sample else '')
        lesson=insert('course_lesson',mark,unit_id=units[unit],lesson_no=step,title=title,evidence_id=first)
        release=insert('material_release',mark+'-match',lesson_id=lesson,game_code='R01',created_at=0,state='local_preview')
        n_spell=n_phrase=0
        seen_spell=set()
        for order,(i,row) in enumerate(rows,1):
            term=row['term']
            stem=f'vocab-{i:03}'
            loc={k:row[k] for k in ('column','reference_page','source_type','raw','pos','y','curriculum','proper','section') if k in row}
            sense_rows=row.get('senses') or [dict(zh=row['zh'])]
            zh=sense_rows[0]['zh']
            if len(sense_rows)>1 or 'senses' in row:
                loc['sense_pos']=[sense.get('pos','') for sense in sense_rows]
            ref=evidence(stem+'-ref',row['file_page'],row['file_page']-page_offset,**loc)
            target=insert('learning_target',stem,edition_id=edition_id,kind='phrase' if ' ' in term else 'vocabulary',display_text=term,evidence_id=ref)
            sense_ids=[insert('target_sense',stem+'-zh'+(f'-{k}' if k>1 else ''),target_id=target,order_no=k,
                              meaning_zh=value['zh'],evidence_id=ref) for k,value in enumerate(sense_rows,1)]
            sense=sense_ids[0]
            link=insert('lesson_target',stem+'-target',lesson_id=lesson,target_id=target,sense_id=sense,order_no=order,
                        role='review' if row['source_type']=='primary_glossary' else 'core')
            for j,spelling in enumerate(dict.fromkeys([term,*row['variants']])):
                form=insert('target_form',stem+f'-form-{j}',target_id=target,kind='variant' if j else 'head',surface=spelling)
                if not j and row['phonetic']:
                    add(conn,'form_phonetic',form_id=form,locale='en',notation='IPA',variant='textbook',ipa=row['phonetic'],
                        source_url=f'course-source://{edition_id}/page/{row["file_page"]}')
            item=insert('game_item',stem+'-match',lesson_target_id=link,expression_id=None,game_code='R01',variant='glossary-source-v1',
                        difficulty='normal',training_category='recognize',
                        face_json=encoded(dict(cards=[dict(id='en',label=term),dict(id='zh',label=zh)])),
                        metadata_json=encoded(dict(source='unit_glossary',stage=book['stage'],local_only=local_only)))
            add(conn,'game_item_solution',item_id=item,scoring_version='deci-1-rules',answer_json=encoded(dict(pair=['en','zh'])),feedback=f'{term} · {zh}')
            add(conn,'material_release_item',release_id=release,item_id=item)
            spelling=normal(term)
            if re.fullmatch('[a-z]{2,24}',spelling) and not row['variants'] and spelling not in seen_spell:
                seen_spell.add(spelling);n_spell+=1
                exercise(conn,key(stem+'-spell'),lesson,ref,'spell',n_spell,dict(clue=zh),dict(accepted=[spelling]))
            if phrase(row):
                foils=list(dict.fromkeys(r['term'] for r in by_unit[unit] if r['term']!=term and r['zh']!=zh))[:3]
                if foils:
                    n_phrase+=1
                    exercise(conn,key(stem+'-phrase'),lesson,ref,'phrase',n_phrase,
                             dict(clue=zh,options=[dict(id=f'o{j}',label=o) for j,o in enumerate([term,*foils])]),
                             dict(choice='o0',expected=term))
        if n_spell<route['counts']['spell']:
            raise ValueError(f'{mark} has too few independently spelled words: {n_spell}.')
        for position,line in enumerate(sample,1):
            stem=mark+'-sentence'+('' if position==1 else f'-{position}')
            ref=evidence(stem+'-ref',line['file_page'],line['printed_page'],source_text=line['source_en'],
                         adapted=False,translation='lesson_authoring_zh')
            seq=chunks(line['en'])
            exercise(conn,key(stem),lesson,ref,'sentence',position,
                     dict(clue=line['zh'],options=[dict(id=f't{j}',label=o) for j,o in enumerate(seq)],slots=len(seq)),
                     dict(expected=line['en'],sequence=seq))

    from .course_route import build_round, catalog
    for lesson in catalog(conn,edition_id):
        build_round(conn,lesson,policy=route)  # Never activate a checkpoint that cannot open.
    sync_edition(conn,edition_id)
    return statistics(conn,edition_id)


def exercise(conn,ident,lesson,ref,mode,ordinal,face,answer):
    add(conn,'course_activity',id=ident,lesson_id=lesson,evidence_id=ref,mode=mode,ordinal=ordinal,
        face_json=encoded(face),answer_json=encoded(answer),asset_id=None,state='local_preview')


def chunks(line):
    words=line.split()
    return [' '.join(words[i:i+2]) for i in range(0,len(words),2)]


def statistics(conn,edition_id):
    prefix=edition_id+'/%'
    return dict(edition=edition_id,pages=conn.execute('SELECT count(*) FROM deci_course_source_page WHERE edition_id=?',(edition_id,)).fetchone()[0],
                units=conn.execute('SELECT count(*) FROM deci_course_unit WHERE edition_id=?',(edition_id,)).fetchone()[0],
                checkpoints=conn.execute('SELECT count(*) FROM deci_course_lesson WHERE id LIKE ?',(prefix,)).fetchone()[0],
                glossary=conn.execute('SELECT count(*) FROM deci_learning_target WHERE edition_id=?',(edition_id,)).fetchone()[0],
                ipa=conn.execute('SELECT count(*) FROM deci_form_phonetic WHERE form_id LIKE ?',(prefix,)).fetchone()[0],
                activities=dict(conn.execute('SELECT mode,count(*) FROM deci_course_activity WHERE id LIKE ? GROUP BY mode',(prefix,))))


@click.command('course-mysql-import-textbook')
@click.option('--capture',type=click.File('rb'),required=True,help='Verified PDF capture or - to read from stdin.')
@with_appcontext
def import_mysql_textbook(capture):
    """Import verified PEP Grade 9A or Senior High course content into application MySQL."""
    from ext import db
    from .course_mysql import CourseSchemaMissing, mysql_course_database
    from . import course_pep_grade9 as junior, course_pep_high1 as senior
    from .course_route_books import COURSE_PLANS

    if db.engine.dialect.name!='mysql':
        raise click.ClickException('This command requires the application MySQL database.')
    try:
        book=json.load(capture)
        if not isinstance(book,dict):
            raise ValueError('Expected a textbook capture object.')
        edition=book.get('edition')
        if edition==junior.EDITION_ID:
            junior.verify_capture(book)
            route,checkpoints=junior.BOOK_ROUTE,junior.sections(book)
            sentence_section,page_offset='B',9
        elif edition==senior.EDITION_ID:
            senior.verify_capture(book)
            route={**senior.BOOK_ROUTE,'unit_labels':{str(unit['no']):unit['label'] for unit in book['units']}}
            checkpoints=senior.checkpoints(book)
            sentence_section,page_offset='vocab',7
        else:
            raise ValueError('This edition needs its own verified capture before it can be imported.')
        canonical={key:value for key,value in book.items() if key!='source_filename'}
        data=encoded(canonical).encode('utf-8')
        with mysql_course_database(db.engine,write=True) as conn:
            stats=store_captured_book(CaptureWrites(conn),book,data,route,checkpoints,
                                      sentence_section=sentence_section,page_offset=page_offset,local_only=False)
            if stats['checkpoints']!=COURSE_PLANS[edition][0]:
                raise ValueError('The generated route does not match the planned checkpoint count.')
    except CourseSchemaMissing as error:
        raise click.ClickException('Install the MySQL course schema first.') from error
    except (KeyError,TypeError,ValueError) as error:
        raise click.ClickException(f'Invalid course capture: {error}') from error
    click.echo(encoded(stats))

