from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sqlite3

from app import create_app
from deci.course_lab import EDITION

ROOT=Path(__file__).resolve().parents[1]
API='/deci/v1/course-preview/practice/rounds'
START=dict(lesson_no=6,mode='phrase',game='action-blocks',start_key='action-blocks-fixture-start')
CASES=[
    (6,'坐下','sit down','sit','sit','down','right'),
    (15,'弹钢琴','play the piano','piano','play','the piano','right'),
    (16,'跳绳','jump rope','rope','jump','rope','right'),
    (17,'扫地','sweep the floor','sweep','the floor','sweep','left'),
    (20,'把红色和黄色混合','mix red and yellow','mix','mix','red and yellow','right'),
]


def fixture(tmp_path,missing=0):
    db=tmp_path/'deci-course-lab.sqlite3'
    with sqlite3.connect(db) as conn:
        for schema in ('course_lab_schema.sql','course_practice_schema.sql'):
            conn.executescript((ROOT/'deci'/schema).read_text(encoding='utf-8'))
        conn.execute('INSERT INTO deci_course_edition VALUES (?,?,?,?,?)',(EDITION,'Book','test-isbn','hash','{}'))
        conn.execute('INSERT INTO deci_content_source VALUES (?,?,?,?)',('source',EDITION,'hash','{}'))
        conn.execute('INSERT INTO deci_content_evidence VALUES (?,?,?,?,?)',('ref','source',9,'1','{}'))
        for i,(no,clue,phrase,*_) in enumerate(CASES,1):
            conn.execute('INSERT INTO deci_course_unit VALUES (?,?,?,?,?)',(f'u{i}',EDITION,i,f'Unit {i}','ref'))
            conn.execute('INSERT INTO deci_course_lesson VALUES (?,?,?,?,?)',(f'l{no}',f'u{i}',no,f'Lesson {no}','ref'))
            if no==missing:
                continue
            face=dict(clue=clue,options=[dict(id='o0',label=phrase),dict(id='o1',label='other phrase')])
            conn.execute('INSERT INTO deci_course_activity VALUES (?,?,?,?,?,?,?,?,?)',
                         (f'{EDITION}/phrase-{no}',f'l{no}','ref','phrase',1,json.dumps(face),
                          json.dumps(dict(choice='o0',expected=phrase)),None,'local_preview'))
    return create_app(dict(TESTING=True,SECRET_KEY='local-action-blocks-fixture-0001',DECI_COURSE_LAB_DB=str(db),
                           SQLALCHEMY_DATABASE_URI=f"sqlite:///{(tmp_path/'untouched.sqlite3').as_posix()}"))


def snap(run,label,suffix,verb='snap'):
    return dict(item_id=run['item']['id'],action=verb,
                value=next(o['id'] for o in run['item']['options'] if o['label']==label),
                request_key=f'blocks-action-{suffix}')


def test_only_meaning_match_plays_its_specific_scene(tmp_path):
    client=fixture(tmp_path).test_client()
    assert client.post(API,json={**START,'mode':'spell'}).status_code==422
    assert client.post(API,json={**START,'lesson_no':1}).status_code==404
    run=client.post(API,json=START).json
    assert run['total']==5 and run['program']==[]
    assert client.post(API,json=START).json==run
    uri=f"{API}/{run['id']}"
    for i,(no,clue,phrase,scene,anchor,answer,side) in enumerate(CASES):
        item=run['item']
        assert (item['lesson_no'],item['clue'],item['anchor'],item['side'])==(no,clue,anchor,side)
        assert {'phrase','answer','scene'}.isdisjoint(item)
        assert len(item['options'])==3
        other=next(o['label'] for o in item['options'] if o['label']!=answer)
        wrong=snap(run,other,f'wrong-{i}')
        missed=client.post(uri+'/actions',json=wrong).json
        assert missed['last']['verdict']=='miss' and missed['done']==i and missed['item']==item
        assert 'act' not in missed['last']
        assert client.post(uri+'/actions',json=wrong).json==missed
        assert client.get(uri).json==missed
        right=snap(missed,answer,f'right-{i}')
        run=client.post(uri+'/actions',json=right).json
        assert run['done']==i+1 and run['last']=={'verdict':'acted','act':dict(scene=scene,phrase=phrase,clue=clue,lesson_no=no)}
        assert client.post(uri+'/actions',json=right).json==run
    assert run['complete'] and run['correct']==5 and run['item'] is None
    assert [p['scene'] for p in run['program']]==[row[3] for row in CASES]
    assert not (tmp_path/'untouched.sqlite3').exists()


def test_only_released_material_is_included_and_two_snaps_are_one_move(tmp_path):
    app=fixture(tmp_path,missing=15)
    client=app.test_client()
    first=client.post(API,json=START).json
    assert first['total']==4
    path=f"{API}/{first['id']}/actions"
    def send(i):
        with app.test_client() as browser:
            return browser.post(path,json=snap(first,'down',f'race-{i}')).status_code
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(send,(0,1)))==[200,409]
    saved=client.get(path.removesuffix('/actions')).json
    assert saved['done']==1 and saved['item']['lesson_no']==16
