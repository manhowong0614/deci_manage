"""End-to-end checks for a third school stage on the shared route."""
import os
from pathlib import Path
import sqlite3
import subprocess
from threading import Thread

import pytest
from werkzeug.serving import make_server

from deci.course_pep_high1 import EDITION_ID, import_high1
from test_course_grade9 import CAPTURE as JUNIOR_CAPTURE, import_grade9, private
from test_course_route import BOOK_DB, Device, answer, route_app


APP_DIR=Path(__file__).resolve().parents[2]/'deci_app'
CAPTURE=Path(os.getenv('DECI_PEP_HIGH1_CAPTURE',APP_DIR/'.tmp/pdfs/pep-high1/capture.json'))
BASE=f'/deci/v1/course-route/{EDITION_ID}'


@pytest.fixture(scope='module')
def high_catalog(tmp_path_factory):
    if not (BOOK_DB.is_file() and CAPTURE.is_file() and JUNIOR_CAPTURE.is_file()):
        pytest.skip('Seed Beijing Grade 3 and capture both supplied PEP PDFs into the local directory.')
    path=tmp_path_factory.mktemp('three-stages')/'deci-course-lab.sqlite3'
    with sqlite3.connect(BOOK_DB.as_uri()+'?mode=ro',uri=True) as original, sqlite3.connect(path) as copy:
        original.backup(copy)
    import_grade9(path,JUNIOR_CAPTURE)
    stats=import_high1(path,CAPTURE)
    assert stats==import_high1(path,CAPTURE)
    return path,stats


def test_capture_stores_exact_unit_counts_and_preserves_course_tables(high_catalog):
    path,stats=high_catalog
    assert stats==dict(edition=EDITION_ID,pages=138,units=6,checkpoints=26,glossary=362,ipa=307,
                       activities=dict(phrase=52,sentence=6,spell=289))
    with sqlite3.connect(path) as conn:
        assert not conn.execute('PRAGMA foreign_key_check').fetchall()
        prefix=EDITION_ID+'/%'
        counts=conn.execute('''SELECT u.unit_no,count(*) FROM deci_course_unit u
                               JOIN deci_course_lesson l ON l.unit_id=u.id
                               JOIN deci_lesson_target lt ON lt.lesson_id=l.id
                               WHERE u.edition_id=? GROUP BY u.unit_no ORDER BY u.unit_no''',(EDITION_ID,)).fetchall()
        assert [n for _,n in counts]==[54,55,69,59,74,51]
        assert conn.execute("SELECT count(*) FROM deci_course_source_page WHERE edition_id=? AND section='workbook'",
                            (EDITION_ID,)).fetchone()[0]==30
        assert conn.execute('SELECT count(*) FROM deci_content_asset WHERE edition_id=?',(EDITION_ID,)).fetchone()[0]==0
        senses=conn.execute('''SELECT z.meaning_zh,e.file_page FROM deci_learning_target t
                              JOIN deci_target_sense z ON z.target_id=t.id
                              JOIN deci_content_evidence e ON e.id=z.evidence_id
                              WHERE t.edition_id=? AND t.display_text='exchange' ORDER BY z.order_no''',(EDITION_ID,)).fetchall()
        assert senses==[('交换；交流',119),('交换；交流；交易；兑换',119)]
        assert conn.execute('SELECT ipa FROM deci_form_phonetic WHERE form_id LIKE ? ORDER BY form_id LIMIT 1',
                            (prefix,)).fetchone()[0]=='ɪksˈtʃeɪndʒ'


def test_all_high_checkpoints_unlock_in_printed_order(high_catalog,tmp_path):
    path,stats=high_catalog
    device=Device(route_app(tmp_path,path))
    plan=device.call(BASE)
    assert list(plan['book']['unit_labels'].values())==['Welcome Unit',*(f'Unit {n}' for n in range(1,6))]
    sizes=set(); transitions=[]; formats=set()
    for _ in range(stats['checkpoints']):
        start=device.call(BASE+'/rounds',{'lesson_id':plan['next']['id']})['round']
        sizes.add(start['total'])
        assert 6<=start['total']<=8 and start['needed']==(80*start['total']+99)//100
        while True:
            run=private(device,EDITION_ID)
            q=next(q for q in run['questions'] if not q['done'])
            formats.add(q['kind'])
            round=device.call(f"{BASE}/rounds/{run['id']}/actions",answer(q,run))['round']
            if round['item'] is None:
                break
        assert round['result']['passed'] and round['result']['coins']==5
        if round['result']['unit_complete'] and round['result']['next']:
            transitions.append(round['result']['next']['unit_no'])
        plan=device.call(BASE)
    assert formats=={'match','spell','phrase','sentence'} and sizes.issubset({6,7,8})
    assert transitions==list(range(2,7))
    assert plan['done']==26 and plan['round']['result']['book_complete']
    assert [u['star_count'] for u in plan['units']]==[2]*6


def test_mini_program_switches_among_three_real_books(high_catalog,tmp_path):
    path,_=high_catalog
    app=route_app(tmp_path,path)
    guest=app.test_client().get('/deci/v1/course-preview/course-map',query_string={'book':EDITION_ID})
    assert guest.status_code==200
    assert {b['stage'] for b in guest.json['books']} >= {'小学','初中','高中'}
    assert guest.json['course']['total']==26 and guest.json['course']['round'] is None
    backend=make_server('127.0.0.1',0,app,threaded=True)
    worker=Thread(target=backend.serve_forever,daemon=True);worker.start()
    try:
        env={**os.environ,'DECI_TEST_BASE':f'http://127.0.0.1:{backend.server_port}/deci/v1',
             'DECI_ROUTE_TEST_TOKEN':Device(app).token}
        result=subprocess.run(['node','--test','tests/course-high1.cjs'],cwd=APP_DIR,env=env,text=True,
                              encoding='utf-8',capture_output=True,timeout=35)
        assert result.returncode==0 and 'pass 1' in result.stdout,result.stdout+result.stderr
    finally:
        backend.shutdown();worker.join(3);backend.server_close()
