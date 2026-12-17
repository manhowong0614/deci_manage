"""Bind original lesson pages using reviewed printed TOCs and file/printed offsets."""

import argparse
from hashlib import sha256
import json
from pathlib import Path

from capture_primary_batch import ROOT
from import_primary_batch import engine_for
from deci.course_mysql import mysql_course_database

# Physical offset, printed unit openings, first non-unit appendix/review page.
# Offsets were reconciled against page footers; openings are from each supplied TOC.
MAPS={
 '011bc241cc8cd9dd':(7,[1,9,17,25,37,45,53,61],69),
 '0229690fb2403ec0':(5,[2,16,30,44,58,72],86),
 '0840d2e815f2652a':(9,[1,9,17,25,33,41,49,57,65],71),
 '0974cd2b004cd89e':(5,[2,5,17,29,41,53,65],77),
 '0ce11014c48a2f72':(7,[3,10,17,29,36,43,55,62,69],80),
 '161d691f9ccbe9ee':(7,[1,19,36,51,65],82),
 '1c51a6592412c8ef':(5,[2,14,26,42,54,66],78),
 '1e67055e1e0b2f6f':(6,[1,14,32,52,71],92),
 '1ff52c56c22d1f5b':(5,[2,14,26,38,50,62],74),
 '3641977a92d1152d':(5,[2,10,20,32,42,54,64],74),
 '39a5adbf520ce199':(5,[2,14,26,38,50,62],74),
 '3c77dd3658e567a7':(7,[1,13,25,37,49,61],75),
 '404abbfba891ccae':(9,[1,8,15,22,29,36,43,50,57,64,71,75],83),
 '415c773bd3ae9ef0':(7,[1,13,25,37,49],61),
 '44b53fbc6ff1a9ab':(4,[2,18,38,58],78),
 '4b0e1cb02a99eed7':(7,[1,15,35,49],63),
 '4cca4b185c53a04d':(7,[4,9,14,27,32,37,50,55,60],73),
 '4df3652b94ad6b12':(7,[1,6,11,21,26,31,41,46,51,56],66),
 '4e497cf02333fa88':(5,[2,10,20,32,42,54,64],74),
 '5aca94fdfcc680e7':(8,[1,14,27,40,53,66],79),
 '690602d82ea87952':(1,[8,16,24,32,42,50,58,66],74),
 '6bec61fedb2168aa':(8,[1,14,27,40,53,66],79),
 '73654052b90d7936':(5,[2,10,18,26,34,42],51),
 '75186f78e1160827':(7,[1,6,11,21,26,31,41,46,51,56],66),
 '806f344d0a022de2':(7,[1,13,25,37,49,61],75),
 '81a0dd6611bcda8c':(5,[2,6,14,22,30,38,46],55),
 '84a1d11722d89279':(7,[1,9,17,25,37,45,53,61],69),
 'a5f798dec06b396e':(5,[2,16,30,44,58,72],86),
 'b1733de1cbb71859':(9,[1,9,17,25,33,41,49,57,65],71),
 'b78d852cd37e194a':(6,[2,6,18,30,42,54,66],79),
 'bab0d025267da3c6':(5,[2,14,26,42,54,66],78),
 'bbf1974e572c8706':(7,[3,10,17,29,36,43,55,62,69],80),
 'c82b0b372f4b619f':(7,[1,15,35,49],63),
 'd8906c9d92e77170':(1,[8,16,24,32,42,50,58,66],74),
 'e0c14456b3f4bd64':(6,[1,13,25,37,49],61),
 'e1b54332e2041565':(7,[1,11,21,31,41,51,61,71],81),
 'e56aebb0036a7e01':(5,[5,15,25,35,45,55,65,75],85),
 'e73564e4e6de6973':(5,[2,14,26,38,50,62],75),
 'f42e354e215db979':(7,[2,13,25,37,49,61],73),
 'f7f30e06bd1161a1':(7,[4,9,14,26,31,36,50,55,60],71),
 'fae67ef7d9bf6360':(4,[2,18,38,58],78),
 'fd9271b7d6a2b391':(9,[1,8,15,22,29,37,44,51,58,65,72],76),
}


def map_book(engine,file,offset,openings,end):
    book=json.loads(file.read_text(encoding='utf-8'));edition=book['edition']
    glossary_start=min(r['file_page'] for r in book['entries']);glossary_end=max(r['file_page'] for r in book['entries'])
    intervals=[(number+1,start+offset,finish+offset) for number,(start,finish) in enumerate(zip(openings,openings[1:]+[end]))]
    for page in book['pages']:
        no=page['file_page'];unit=next((u for u,start,finish in intervals if start<=no<finish),None)
        page['unit_no']=unit
        page['section']='unit' if unit else 'front_matter' if no<intervals[0][1] else 'glossary' if glossary_start<=no<=glossary_end else 'appendix'
        page['printed_page']=no-offset if intervals[0][1]<=no<=glossary_end else None
    book['page_mapping']=dict(offset=offset,printed_openings=openings,appendix_start=end,source='printed_toc_and_page_footers')
    data=json.dumps(book,ensure_ascii=False,indent=2).encode('utf-8')
    with mysql_course_database(engine,write=True) as conn:
        count=conn.execute('SELECT count(*) FROM deci_course_source_page WHERE edition_id=?',(edition,)).fetchone()[0]
        if count!=len(book['pages']):raise ValueError('Original page count changed.')
        parts=[];values=[]
        for unit,start,finish in intervals:
            parts.append('WHEN e.file_page>=? AND e.file_page<? THEN ?');values.extend((start,finish,f'{edition}/u{unit:02}'))
        conn.execute('''UPDATE deci_course_source_page p JOIN deci_content_evidence e ON e.id=p.evidence_id
            SET p.unit_id=CASE '''+' '.join(parts)+''' ELSE NULL END,
            p.section=CASE WHEN e.file_page>=? AND e.file_page<? THEN 'unit'
              WHEN e.file_page<? THEN 'front_matter'
              WHEN e.file_page>=? AND e.file_page<=? THEN 'glossary' ELSE 'appendix' END WHERE p.edition_id=?''',
            (*values,intervals[0][1],end+offset,intervals[0][1],glossary_start,glossary_end,edition))
        conn.execute('''UPDATE deci_content_evidence e JOIN deci_course_source_page p ON p.evidence_id=e.id
            SET e.printed_label=CASE WHEN e.file_page>=? AND e.file_page<=? THEN CAST(e.file_page-? AS CHAR)
              ELSE NULL END WHERE p.edition_id=?''',(intervals[0][1],glossary_end,offset,edition))
        conn.execute('UPDATE deci_course_edition SET package_sha256=? WHERE id=?',(sha256(data).hexdigest(),edition))
    file.write_bytes(data)
    print(edition+': source pages bound to '+str(len(openings))+' original units',flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mysql-config',type=Path,required=True)
    args=parser.parse_args();engine=engine_for(args.mysql_config)
    try:
        for ident,(offset,openings,end) in MAPS.items():map_book(engine,ROOT/ident/'capture-checked.json',offset,openings,end)
    finally:engine.dispose()
