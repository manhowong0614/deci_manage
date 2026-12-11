import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sqlite3

from app import create_app
from deci.course_lab import EDITION

ROOT=Path(__file__).resolve().parents[1]
API='/deci/v1/course-preview/practice/rounds'
START=dict(lesson_no=1,mode='spell',game='letter-detective',start_key='detective-test-start')
CASES=[('neme','name',1,1),('vhat','what',0,1),('fron','from',3,2),('mornung','morning',4,3),('freend','friend',2,4)]


def fixture(tmp_path, ambiguous=False):
    db=tmp_path/'deci-course-lab.sqlite3'
    with sqlite3.connect(db) as conn:
        for schema in ('course_lab_schema.sql','course_practice_schema.sql'):
            conn.executescript((ROOT/'deci'/schema).read_text(encoding='utf-8'))
        conn.execute('INSERT INTO deci_course_edition VALUES (?,?,?,?,?)',(EDITION,'Book','test-isbn','hash','{}'))
        conn.execute('INSERT INTO deci_content_source VALUES (?,?,?,?)',('source',EDITION,'hash','{}'))
        conn.execute('INSERT INTO deci_content_evidence VALUES (?,?,?,?,?)',('ref','source',9,'1','{}'))
        for unit in (1,2):
            conn.execute('INSERT INTO deci_course_unit VALUES (?,?,?,?,?)',(f'u{unit}',EDITION,unit,f'Unit {unit}','ref'))
        for i in range(1,6):
            conn.execute('INSERT INTO deci_course_lesson VALUES (?,?,?,?,?)',(f'l{i}','u1' if i<=4 else 'u2',i,f'Lesson {i}','ref'))
        inputs=[(word,no) for _,word,_,no in CASES]+[('from',5)]+([('neme',2)] if ambiguous else [])
        for i,(word,no) in enumerate(inputs,1):
            conn.execute('INSERT INTO deci_course_activity VALUES (?,?,?,?,?,?,?,?,?)',
                         (f'{EDITION}/spell-{i}',f'l{no}','ref','spell',i,json.dumps(dict(clue=f'释义 {i}')),
                          json.dumps(dict(accepted=[word])),None,'local_preview'))
    return create_app(dict(TESTING=True,SECRET_KEY='local-letter-detective-test-key-0001',DECI_COURSE_LAB_DB=str(db),
                           SQLALCHEMY_DATABASE_URI=f"sqlite:///{(tmp_path/'untouched.sqlite3').as_posix()}"))


def action(run,verb,value,tag):
    return dict(item_id=run['item']['id'],action=verb,value=value,request_key=f'detective-action-{tag}')


def test_find_wrong_letter_then_repair_with_resume_and_idempotency(tmp_path):
    client=fixture(tmp_path).test_client()
    assert client.post(API,json={**START,'mode':'listen'}).status_code==422
    assert client.post(API,json={**START,'lesson_no':2}).status_code==404
    run=client.post(API,json=START).json
    url=f"{API}/{run['id']}"

    def apply(current,verb,value,tag):
        return client.post(url+'/actions',json=action(current,verb,value,tag))

    assert run['total']==5 and run['casebook']==[]
    assert run['item']['letters']==list('neme')
    assert run['item']['marked'] is None and run['item']['hint'] is None and run['item']['options']==[]
    assert {'word','index','answer'}.isdisjoint(run['item'])
    assert client.post(API,json=START).json==run
    assert apply(run,'repair','a','early-repair').status_code==422
    assert apply(run,'inspect',True,'bad-index').status_code==422
    assert apply(run,'inspect',0,'wrong-letter').json['item']['marked'] is None
    traced=apply(run,'trace',None,'hint').json
    assert traced['item']['hint']==1 and traced['item']['options']==[]
    assert client.get(url).json==traced
    for i,(broken,word,idx,no) in enumerate(CASES):
        assert run['item']['letters']==list(broken)
        marked=apply(run,'inspect',idx,f'found-{i}').json
        assert marked['item']['marked']==idx and marked['item']['id']!=run['item']['id']
        assert apply(run,'inspect',idx,f'stale-{i}').json['code']=='STALE_CARDS'
        right=next(x['id'] for x in marked['item']['options'] if x['letter']==word[idx])
        wrong=next(x['id'] for x in marked['item']['options'] if x['id']!=right)
        failed=apply(marked,'repair',wrong,f'bad-swap-{i}').json
        assert failed['done']==i and failed['item']['marked']==idx
        assert client.get(url).json==failed
        run=apply(marked,'repair',right,f'good-swap-{i}').json
        assert apply(marked,'repair',right,f'good-swap-{i}').json==run
        assert run['last']['verdict']=='closed' and run['done']==i+1
        assert run['casebook'][-1]['word']==word and run['casebook'][-1]['lesson_no']==no
    assert run['complete'] and run['item'] is None and run['correct']==5
    assert not (tmp_path/'untouched.sqlite3').exists()


def test_detective_drops_ambiguous_typo_and_concurrent_inspection_is_single(tmp_path):
    app=fixture(tmp_path,ambiguous=True)
    client=app.test_client()
    run=client.post(API,json=START).json
    assert run['total']==4 and run['item']['letters']==list('vhat')
    url=f"{API}/{run['id']}/actions"
    def find(i):
        with app.test_client() as browser:
            return browser.post(url,json=action(run,'inspect',0,f'concurrent-{i}')).status_code
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(find,(0,1)))==[200,409]
    saved=client.get(url.removesuffix('/actions')).json
    assert saved['done']==0 and saved['item']['marked']==0
    ordinary=client.post(API,json=dict(mode='spell',lesson_no=1,start_key='generic-spelling-new')).json
    assert 'game' not in ordinary and ordinary['total']==2
