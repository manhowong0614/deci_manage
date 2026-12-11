from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sqlite3
from threading import Barrier

from app import create_app
from deci.course_lab import EDITION

ROOT=Path(__file__).resolve().parents[1]
API='/deci/v1/course-preview/practice/rounds'
START=dict(lesson_no=1,mode='phrase',game='phrase-claw',start_key='phrase-claw-sample-start')
WORDS=[('your name','你的名字'),('from Canada','来自加拿大'),('good afternoon','下午好'),('my friend','我的朋友')]


def claw_app(tmp_path, size=4):
    db=tmp_path/'deci-course-lab.sqlite3'
    with sqlite3.connect(db) as conn:
        for schema in ('course_lab_schema.sql','course_practice_schema.sql'):
            conn.executescript((ROOT/'deci'/schema).read_text(encoding='utf-8'))
        conn.execute('INSERT INTO deci_course_edition VALUES (?,?,?,?,?)',(EDITION,'Book','test-isbn','hash','{}'))
        conn.execute('INSERT INTO deci_content_source VALUES (?,?,?,?)',('source',EDITION,'hash','{}'))
        conn.execute('INSERT INTO deci_content_evidence VALUES (?,?,?,?,?)',('ref','source',9,'1','{}'))
        for unit in (1,2):
            conn.execute('INSERT INTO deci_course_unit VALUES (?,?,?,?,?)',(f'u{unit}',EDITION,unit,f'Unit {unit}','ref'))
        for no,(phrase,clue) in enumerate(WORDS[:size]+[('another unit','范围之外')],1):
            unit='u2' if no>size else 'u1'
            conn.execute('INSERT INTO deci_course_lesson VALUES (?,?,?,?,?)',(f'l{no}',unit,no,f'Lesson {no}','ref'))
            face={'clue':clue,'options':[{'id':'o0','label':phrase},{'id':'o1','label':'our school'}]}
            answer={'choice':'o0','expected':phrase}
            conn.execute('INSERT INTO deci_course_activity VALUES (?,?,?,?,?,?,?,?,?)',
                         (f'{EDITION}/phrase-{no}',f'l{no}','ref','phrase',1,json.dumps(face),json.dumps(answer),None,'local_preview'))
    return create_app(dict(TESTING=True,SECRET_KEY='local-phrase-claw-test-contract-key',DECI_COURSE_LAB_DB=str(db),
                           SQLALCHEMY_DATABASE_URI=f"sqlite:///{(tmp_path/'untouched.sqlite3').as_posix()}"))


def action(run, label, suffix, verb='grab'):
    value=next(choice['id'] for choice in run['item']['options'] if choice['label']==label)
    return dict(item_id=run['item']['id'],action=verb,value=value,request_key=f'claw-action-{suffix}')


def test_claw_miss_retry_collect_resume_and_finish(tmp_path):
    client=claw_app(tmp_path).test_client()
    assert client.post(API,json={**START,'mode':'listen'}).status_code==422
    assert client.post(API,json={**START,'lesson_no':2}).status_code==404
    assert client.post(API,json={**START,'game':'phrase-theatre'}).status_code==422
    run=client.post(API,json=START).json
    round_path=f"{API}/{run['id']}"
    path=round_path+'/actions'
    assert run['total']==5 and run['done']==0 and run['stash']==[]
    assert run['item']['clue']=='你的名字'
    assert client.post(API,json=START).json==run
    assert not {'word','correct','accepted'} & set(run['item'])
    wrong=action(run,'my name','first-miss')
    assert client.post(path,json={**wrong,'value':'my name'}).status_code==422
    missed=client.post(path,json=wrong).json
    assert missed['last']['verdict']=='miss' and missed['last']['clue']=='我的名字'
    assert missed['misses']==1 and missed['done']==0 and missed['item']==run['item']
    assert client.post(path,json=wrong).json==missed
    assert client.get(round_path).json==missed
    order=[WORDS[0],('my name','我的名字'),*WORDS[1:]]
    for index,(word,clue) in enumerate(order):
        assert run['item']['clue']==clue and len(run['item']['options'])==3
        previous=run
        body=action(run,word,f'caught-{index}')
        run=client.post(path,json=body).json
        assert run['last']['verdict']=='caught' and run['last']['word']==word
        assert run['done']==run['correct']==index+1 and len(run['stash'])==index+1
        assert client.post(path,json=body).json==run
        if run['item']:
            assert client.post(path,json=action(previous,word,f'late-{index}')).json['code']=='STALE_CARDS'
    assert run['complete'] and run['misses']==1 and run['item'] is None
    assert [(prize['word'],prize['clue']) for prize in run['stash']]==order
    assert client.get(round_path).json==run
    assert not (tmp_path/'untouched.sqlite3').exists()


def test_concurrent_grabs_do_not_award_a_second_sticker(tmp_path):
    app=claw_app(tmp_path)
    for duplicate in (True,False):
        run=app.test_client().post(API,json={**START,'start_key':f'claw-concurrent-{duplicate}'}).json
        path=f"{API}/{run['id']}/actions"
        ready=Barrier(2)
        def send(i):
            with app.test_client() as client:
                ready.wait(timeout=5)
                reply=client.post(path,json=action(run,'your name',f'caught-{0 if duplicate else i}'))
                return reply.status_code,reply.json
        with ThreadPoolExecutor(max_workers=2) as pool:
            attempts=list(pool.map(send,range(2)))
        assert sorted(status for status,_ in attempts)==([200,200] if duplicate else [200,409])
        current=app.test_client().get(path.removesuffix('/actions')).json
        assert current['done']==current['correct']==len(current['stash'])==1
        assert all(result==current for status,result in attempts if status==200)


def test_small_bank_does_not_borrow_from_other_units(tmp_path):
    client=claw_app(tmp_path,1).test_client()
    assert client.post(API,json=START).status_code==404
    regular=client.post(API,json={k:v for k,v in START.items() if k!='game'}).json
    assert 'game' not in regular and regular['total']==1
    result=client.post(f"{API}/{regular['id']}/actions",json=action(regular,'your name','generic','answer')).json
    assert result['complete'] and result['correct']==1
