from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sqlite3

from app import create_app
from deci.course_lab import EDITION

ROOT=Path(__file__).resolve().parents[1]
API='/deci/v1/course-preview/practice/rounds'
START=dict(lesson_no=1,mode='sentence',game='comic-dialogue',start_key='comic-test-start-0001')
PANELS=[
    ('gate','What’s your name?','你叫什么名字？','My name is Mia.'),
    ('map','He’s from Canada.','他来自加拿大。','Nice to meet you!'),
    ('hall','Good afternoon, Mr Li.','李先生，下午好。','Good afternoon!'),
    ('books','Hello, my friend!','你好，我的朋友！','Hi! Let’s read together.'),
]


def fixture(tmp_path,missing=()):
    db=tmp_path/'deci-course-lab.sqlite3'
    with sqlite3.connect(db) as conn:
        for schema in ('course_lab_schema.sql','course_practice_schema.sql'):
            conn.executescript((ROOT/'deci'/schema).read_text(encoding='utf-8'))
        conn.execute('INSERT INTO deci_course_edition VALUES (?,?,?,?,?)',(EDITION,'Book','test-isbn','hash','{}'))
        conn.execute('INSERT INTO deci_content_source VALUES (?,?,?,?)',('source',EDITION,'hash','{}'))
        conn.execute('INSERT INTO deci_content_evidence VALUES (?,?,?,?,?)',('ref','source',9,'1','{}'))
        conn.execute('INSERT INTO deci_course_unit VALUES (?,?,?,?,?)',('u1',EDITION,1,'Unit 1','ref'))
        for no,(_,sentence,zh,_) in enumerate(PANELS,1):
            conn.execute('INSERT INTO deci_course_lesson VALUES (?,?,?,?,?)',(f'l{no}','u1',no,f'Lesson {no}','ref'))
            if no in missing:
                continue
            chunks=sentence.split()
            face=dict(clue=zh,slots=len(chunks),options=[dict(id=f't{i}',label=word) for i,word in enumerate(chunks)])
            conn.execute('INSERT INTO deci_course_activity VALUES (?,?,?,?,?,?,?,?,?)',
                         (f'{EDITION}/sentence-{no}',f'l{no}','ref','sentence',1,json.dumps(face),
                          json.dumps(dict(expected=sentence,sequence=chunks)),None,'local_preview'))
    return create_app(dict(TESTING=True,SECRET_KEY='local-comic-dialogue-fixture-key-0001',DECI_COURSE_LAB_DB=str(db),
                           SQLALCHEMY_DATABASE_URI=f"sqlite:///{(tmp_path/'untouched.sqlite3').as_posix()}"))


def choose(run,label,suffix):
    return dict(item_id=run['item']['id'],action='caption',
                value=next(o['id'] for o in run['item']['options'] if o['label']==label),request_key=f'comic-action-{suffix}')


def test_matching_scene_reveals_only_its_reply_and_replays_idempotently(tmp_path):
    client=fixture(tmp_path).test_client()
    assert client.post(API,json={**START,'mode':'spell'}).status_code==422
    assert client.post(API,json={**START,'lesson_no':2}).status_code==404
    run=client.post(API,json=START).json
    uri=f"{API}/{run['id']}"
    assert client.post(API,json=START).json==run
    assert run['total']==4 and run['album']==[]
    initial=run['item']
    assert len(initial['options'])==3 and not any('zh' in o for o in initial['options'])
    assert {'sentence','response','zh'}.isdisjoint(initial)
    assert client.post(uri+'/actions',json={**choose(run,PANELS[0][1],'non-token'),'value':PANELS[0][1]}).status_code==422
    for i,(scene,sentence,_,reply) in enumerate(PANELS):
        assert run['item']['scene']==scene
        options=run['item']['options']
        wrong=next(o['label'] for o in options if o['label']!=sentence)
        missed=client.post(uri+'/actions',json=choose(run,wrong,f'wrong-{i}')).json
        assert missed['done']==i and missed['last']['verdict']=='miss'
        assert 'panel' not in missed['last'] and missed['last']['chosen_zh']
        hint=dict(item_id=run['item']['id'],action='subtitles',value=None,request_key=f'comic-panel-meanings-{i}')
        translated=client.post(uri+'/actions',json=hint).json
        assert all(o.get('zh') for o in translated['item']['options'])
        assert client.get(uri).json==translated
        act=choose(run,sentence,f'match-{i}')
        run=client.post(uri+'/actions',json=act).json
        assert run['last']['verdict']=='matched' and run['last']['panel']['response']==reply
        assert run['done']==i+1 and len(run['album'])==i+1
        assert client.post(uri+'/actions',json=act).json==run
        if run['item']:
            assert client.post(uri+'/actions',json={**act,'request_key':f'comic-old-frame-{i}'}).json['code']=='STALE_CARDS'
            assert run['item']['subtitles'] is False
    assert run['complete'] and run['item'] is None and [p['scene'] for p in run['album']]==[x[0] for x in PANELS]
    assert not (tmp_path/'untouched.sqlite3').exists()


def test_comic_filters_unavailable_panels_and_serializes_concurrent_answers(tmp_path):
    app=fixture(tmp_path,missing=(2,))
    client=app.test_client()
    run=client.post(API,json=START).json
    assert run['total']==3
    path=f"{API}/{run['id']}/actions"
    def answer(i):
        with app.test_client() as browser:
            return browser.post(path,json=choose(run,PANELS[0][1],f'race-{i}')).status_code
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(answer,(0,1)))==[200,409]
    saved=client.get(path.removesuffix('/actions')).json
    assert saved['done']==1 and saved['item']['scene']=='hall'
