from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sqlite3
from threading import Barrier

from app import create_app
from deci.course_lab import EDITION

ROOT=Path(__file__).resolve().parents[1]
API='/deci/v1/course-preview/practice/rounds'
START=dict(lesson_no=1,mode='sentence',game='sentence-camera',start_key='sentence-camera-test-start')
SENTENCES=[
    ('name','What’s your name?','你叫什么名字？'),
    ('canada','He’s from Canada.','他来自加拿大。'),
    ('afternoon','Good afternoon, Mr Li.','李先生，下午好。'),
    ('friend','Hello, my friend!','你好，我的朋友！'),
    ('outside','I have six classes today.','我今天有六节课。'),
]


def camera_app(tmp_path):
    db=tmp_path/'deci-course-lab.sqlite3'
    with sqlite3.connect(db) as conn:
        for schema in ('course_lab_schema.sql','course_practice_schema.sql'):
            conn.executescript((ROOT/'deci'/schema).read_text(encoding='utf-8'))
        conn.execute('INSERT INTO deci_course_edition VALUES (?,?,?,?,?)',(EDITION,'Book','test-isbn','hash','{}'))
        conn.execute('INSERT INTO deci_content_source VALUES (?,?,?,?)',('source',EDITION,'hash','{}'))
        conn.execute('INSERT INTO deci_content_evidence VALUES (?,?,?,?,?)',('ref','source',9,'1','{}'))
        for unit in (1,2):
            conn.execute('INSERT INTO deci_course_unit VALUES (?,?,?,?,?)',(f'u{unit}',EDITION,unit,f'Unit {unit}','ref'))
        for no,(_,sentence,clue) in enumerate(SENTENCES,1):
            conn.execute('INSERT INTO deci_course_lesson VALUES (?,?,?,?,?)',(f'l{no}',f'u{1 if no<5 else 2}',no,f'Lesson {no}','ref'))
            chunks=sentence.split()
            face=dict(clue=clue,slots=len(chunks),options=[dict(id=f't{i}',label=part) for i,part in enumerate(chunks+['foil'])])
            conn.execute('INSERT INTO deci_course_activity VALUES (?,?,?,?,?,?,?,?,?)',
                         (f'{EDITION}/sentence-{no}',f'l{no}','ref','sentence',1,json.dumps(face),
                          json.dumps(dict(sequence=chunks,expected=sentence)),None,'local_preview'))
    return create_app(dict(TESTING=True,SECRET_KEY='local-sentence-camera-test-contract-key',DECI_COURSE_LAB_DB=str(db),
                           SQLALCHEMY_DATABASE_URI=f"sqlite:///{(tmp_path/'untouched.sqlite3').as_posix()}"))


def option(run,label):
    return next(t['id'] for t in run['item']['options'] if t['label']==label)


def action(run, suffix, label=None):
    return dict(item_id=run['item']['id'],request_key=f'camera-action-{suffix}',
                action='focus' if label is None else 'place',value=None if label is None else option(run,label))


def test_camera_persists_slots_hints_and_only_captures_complete_sentences(tmp_path):
    client=camera_app(tmp_path).test_client()
    assert client.post(API,json={**START,'mode':'phrase'}).status_code==422
    assert client.post(API,json={**START,'lesson_no':2}).status_code==404
    run=client.post(API,json=START).json
    uri=f"{API}/{run['id']}"
    path=uri+'/actions'
    assert client.post(API,json=START).json==run
    assert run['total']==4 and run['album']==[] and run['item']['clue']=='你叫什么名字？'
    assert not {'sentence','sequence','expected','photo'} & run['item'].keys()
    assert len(run['item']['options'])==3 and run['item']['placed']==[]
    saved=client.post(path,json=action(run,'first-word','What’s')).json
    assert saved['done']==0 and saved['item']['placed']==[{'id':option(run,'What’s'),'label':'What’s'}]
    assert client.get(uri).json==saved
    assert client.post(path,json=action(run,'stale-slot','your')).json['code']=='STALE_CARDS'
    assert client.post(path,json=action(saved,'already-used','What’s')).status_code==422
    wrong=client.post(path,json=action(saved,'wrong-word','name?')).json
    assert wrong['last']['verdict']=='miss' and wrong['item']['placed']==saved['item']['placed']
    focused=client.post(path,json=action(wrong,'focus')).json
    assert focused['item']['hint']==option(focused,'your')
    assert client.get(uri).json==focused
    saved=client.post(path,json=action(focused,'right-after-hint','your')).json
    assert saved['item']['hint'] is None
    payload=action(saved,'last-word','name?')
    run=client.post(path,json=payload).json
    assert run['last']=={'verdict':'captured','photo_id':'name'}
    assert client.post(path,json=payload).json==run
    assert run['done']==1 and run['item']['placed']==[]
    assert len(run['item']['options'])==4
    for i,(_,sentence,clue) in enumerate(SENTENCES[1:4],1):
        assert run['item']['clue']==clue
        for j,word in enumerate(sentence.split()):
            run=client.post(path,json=action(run,f'word-{i}-{j}',word)).json
    assert run['complete'] and run['done']==run['correct']==4 and run['item'] is None
    assert [(p['id'],p['sentence'],p['clue']) for p in run['album']]==SENTENCES[:4]
    assert not (tmp_path/'untouched.sqlite3').exists()


def test_camera_two_devices_cannot_place_twice_from_same_slot(tmp_path):
    app=camera_app(tmp_path)
    run=app.test_client().post(API,json=START).json
    path=f"{API}/{run['id']}/actions"
    sync=Barrier(2)
    def send(i):
        with app.test_client() as client:
            sync.wait(timeout=5)
            response=client.post(path,json=action(run,f'concurrent-{i}','What’s'))
            return response.status_code
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(send,(0,1)))==[200,409]
    current=app.test_client().get(path.removesuffix('/actions')).json
    assert current['done']==0 and len(current['item']['placed'])==1 and current['album']==[]
