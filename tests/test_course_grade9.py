"""Validate the supplied Grade 9A book and book-scoped route on isolated data."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Thread
import json
import os
import sqlite3
import subprocess

from flask import g
import pytest
from werkzeug.serving import make_server

from deci import store as s
from deci.course_pep_grade9 import EDITION_ID, import_grade9
from deci.course_route import RECORD
from test_course_route import API as PRIMARY, BOOK_DB, Device, answer, route_app, seed_legacy_round

BASE=f'/deci/v1/course-route/{EDITION_ID}'
CATALOG='/deci/v1/course-route-books'
APP_DIR=Path(__file__).resolve().parents[2]/'deci_app'
CAPTURE=Path(os.getenv('DECI_PEP_GRADE9_CAPTURE',APP_DIR/'.tmp/pdfs/grade9a/pep-grade9a.json'))


@pytest.fixture(scope='module')
def catalog_db(tmp_path_factory):
    if not BOOK_DB.exists() or not CAPTURE.exists():
        pytest.skip('Capture the supplied Grade 9A PDF and seed the isolated Beijing course first.')
    path=tmp_path_factory.mktemp('multi-edition')/'deci-course-lab.sqlite3'
    with sqlite3.connect(BOOK_DB.as_uri()+'?mode=ro',uri=True) as original,sqlite3.connect(path) as copy:
        original.backup(copy)
    stats=import_grade9(path,CAPTURE)
    assert stats==import_grade9(path,CAPTURE)
    return path,stats


def private(user,book=EDITION_ID):
    with user.app.app_context():
        g.owner=user.owner
        return s.get(RECORD,book)['run']


def finish(user):
    while True:
        run=private(user)
        q=next(q for q in run['questions'] if not q['done'])
        snapshot=user.call(f"{BASE}/rounds/{run['id']}/actions",answer(q,run))['round']
        if not snapshot['item']:
            return snapshot


def test_source_import_has_exact_provenance_and_no_synthetic_media(catalog_db):
    path,stats=catalog_db
    assert stats['units']==8 and stats['pages']==142 and stats['glossary']==490 and stats['ipa']==424
    assert stats['activities']==dict(phrase=48,sentence=8,spell=379)
    assert stats['checkpoints']==38
    with sqlite3.connect(path) as conn:
        assert conn.execute('PRAGMA foreign_key_check').fetchall()==[]
        assert conn.execute('SELECT count(*) FROM deci_course_source_page WHERE edition_id=? AND section=?',
                            (EDITION_ID,'listening_scripts')).fetchone()[0]==10
        assert conn.execute('SELECT count(*) FROM deci_content_asset WHERE edition_id=?',(EDITION_ID,)).fetchone()[0]==0
        trace=conn.execute('''SELECT e.file_page,e.locator_json FROM deci_learning_target t JOIN deci_content_evidence e ON e.id=t.evidence_id
                              WHERE t.edition_id=? AND t.display_text=?''',(EDITION_ID,'digital')).fetchone()
        assert trace[0]==116 and 'reference_page' in trace[1]


def test_route_uses_edition_policies_and_switches_without_touching_other_progress(catalog_db,tmp_path):
    path,_=catalog_db
    app=route_app(tmp_path,path)
    a,b=Device(app),Device(app,2)
    books=a.call(CATALOG)
    assert books['selected']=='bjpress-en-grade3a-2024-ed1'
    assert {x['stage'] for x in books['items']} >= {'小学','初中'}
    assert [b['grade'] for b in books['items'] if b['stage'] in ('小学','初中')]==[3,9]
    assert all(b['edition'] and b['volume'] for b in books['items'])
    assert a.call(CATALOG+'/selection',{'book_id':'unknown'},status=404)['code']=='NOT_FOUND'
    first_primary=a.call(PRIMARY)
    assert a.call(PRIMARY+'/rounds',{'lesson_id':first_primary['next']['id']},status=409)['code']=='MISSION_REQUIRED'
    seed_legacy_round(a)
    prim=a.call(PRIMARY+'/rounds',{'lesson_id':first_primary['next']['id']})['round']
    assert (prim['total'],prim['needed'])==(6,5)
    assert a.call(CATALOG+'/selection',{'book_id':EDITION_ID})['selected']==EDITION_ID
    assert Device(app).call(CATALOG)['selected']==EDITION_ID
    assert b.call(CATALOG)['selected']==books['selected']
    first=a.call(BASE)
    assert first['book']['title']=='人教版英语九年级上册' and first['book']['label']=='关'
    assert first['rules']['variable'] and first['rules']['total']==8
    seed_legacy_round(Device(app,book=EDITION_ID))
    grade9=a.call(BASE+'/rounds',{'lesson_id':first['next']['id']})['round']
    assert grade9['id']!=prim['id']
    assert a.call(PRIMARY)['round']['id']==prim['id']
    hidden=private(a)
    assert a.call(f"{PRIMARY}/rounds/{grade9['id']}/actions",answer(hidden['questions'][0],hidden),status=404)['code']=='NOT_FOUND'
    assert a.call(f"{BASE}/review")['passed']==0
    settled=finish(a)
    assert settled['result']['passed'] and settled['result']['coins']==5
    assert a.call(BASE)['units'][0]['star_count']==1
    assert b.call(BASE)['units'][0]['star_count']==0
    assert a.call(f"{BASE}/review")['passed']==1
    assert a.call(f"{PRIMARY}/review")['passed']==0
    assert a.call(PRIMARY)['round']['id']==prim['id']


def test_guest_can_browse_both_maps_without_reading_or_creating_account_rounds(catalog_db,tmp_path):
    path,_=catalog_db
    app=route_app(tmp_path,path)
    device=Device(app)
    account=device.call(BASE)
    seed_legacy_round(Device(app,book=EDITION_ID))
    active=device.call(BASE+'/rounds',{'lesson_id':account['next']['id']})['round']
    with app.test_client() as guest:
        preview=guest.get('/deci/v1/course-preview/course-map')
        assert preview.status_code==200,preview.json
        assert [b['stage'] for b in preview.json['books'] if b['stage'] in ('小学','初中')]==['小学','初中']
        assert preview.json['course']['total']==28
        preview=guest.get('/deci/v1/course-preview/course-map',query_string={'book':EDITION_ID})
        assert preview.status_code==200,preview.json
        course=preview.json['course']
        assert course['book']['id']==EDITION_ID and course['round'] is None
        assert len(course['units'])==8 and course['total']==38
        assert guest.get(BASE).status_code==401
        assert guest.post(BASE+'/rounds',json={'lesson_id':course['next']['id']}).status_code==401
    assert device.call(BASE)['round']['id']==active['id']


def test_all_grade9_checkpoints_and_calculated_thresholds(catalog_db,tmp_path):
    path,stats=catalog_db
    p=Device(route_app(tmp_path,path),book=EDITION_ID)
    plan=p.call(BASE)
    assert [u['number'] for u in plan['units']]==list(range(1,9))
    formats=set();advance=[]
    for _ in range(stats['checkpoints']):
        seed_legacy_round(p)
        start=p.call(BASE+'/rounds',{'lesson_id':plan['next']['id']})['round']
        assert 6<=start['total']<=8 and start['needed']==(80*start['total']+99)//100
        formats.add(start['total'])
        result=finish(p)['result'];assert result['passed']
        if result['unit_complete'] and result['next']:
            advance.append(result['next']['unit_no'])
        plan=p.call(BASE)
        if result['unit_complete']:
            unit_no=start['lesson']['unit_no']
            assert plan['units'][unit_no-1]['star_count']==2
            if result['next']:
                assert plan['units'][unit_no]['status']=='current' and plan['units'][unit_no]['star_count']==0
    assert formats=={6,7,8}
    assert advance==list(range(2,9))
    assert plan['done']==38 and plan['next'] is None and plan['round']['result']['book_complete']


def test_miniprogram_book_switching_on_real_api(catalog_db,tmp_path):
    path,_=catalog_db
    check_book_switching(route_app(tmp_path,path), {EDITION_ID:38})


def check_book_switching(app, editions):
    device=Device(app)
    backend=make_server('127.0.0.1',0,app,threaded=True)
    worker=Thread(target=backend.serve_forever,daemon=True);worker.start()
    env={**os.environ,'DECI_TEST_BASE':f'http://127.0.0.1:{backend.server_port}/deci/v1',
         'DECI_ROUTE_TEST_TOKEN':device.token,'DECI_SWITCH_TEST_CASE':json.dumps({**editions,device.book:28})}
    try:
        result=subprocess.run(['node','--test','--test-reporter=tap','--test-name-pattern=切换教材同步地图',
                               'tests/course-acceptance.cjs'],cwd=APP_DIR,env=env,text=True,
                              encoding='utf-8',capture_output=True,timeout=35)
        assert result.returncode==0,result.stdout+result.stderr
        assert '# pass 1' in result.stdout
    finally:
        backend.shutdown();worker.join(3);backend.server_close()
