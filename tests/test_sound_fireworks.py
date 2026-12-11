import json
from pathlib import Path
import sqlite3

from app import create_app
from deci.course_lab import EDITION

ROOT=Path(__file__).resolve().parents[1]
API='/deci/v1/course-preview/practice/rounds'
START=dict(lesson_no=1,mode='listen',game='sound-fireworks',start_key='sound-fireworks-test-start')
WORDS=[('hello','你好'),('name','名字'),('Canada','加拿大'),('teacher','老师'),('friend','朋友'),('morning','早晨')]


def fixture(tmp_path, count=6):
    db=tmp_path/'deci-course-lab.sqlite3'
    with sqlite3.connect(db) as conn:
        for schema in ('course_lab_schema.sql','course_practice_schema.sql'):
            conn.executescript((ROOT/'deci'/schema).read_text(encoding='utf-8'))
        conn.execute('INSERT INTO deci_course_edition VALUES (?,?,?,?,?)',(EDITION,'Book','test-isbn','hash','{}'))
        conn.execute('INSERT INTO deci_content_source VALUES (?,?,?,?)',('source',EDITION,'hash','{}'))
        conn.execute('INSERT INTO deci_content_evidence VALUES (?,?,?,?,?)',('ref','source',9,'1','{}'))
        conn.execute('INSERT INTO deci_course_unit VALUES (?,?,?,?,?)',('u1',EDITION,1,'Unit 1','ref'))
        conn.execute('INSERT INTO deci_course_lesson VALUES (?,?,?,?,?)',('l1','u1',1,'Hello','ref'))
        clips={}
        for i,(en,zh) in enumerate(WORDS,1):
            asset=f'{EDITION}/sound-{i}' if i<=count else None
            if asset:
                conn.execute('INSERT INTO deci_content_asset(id,edition_id,kind,mime,sha256,oss_key,byte_length,metadata_json) VALUES(?,?,?,?,?,?,?,?)',
                             (asset,EDITION,'audio','audio/wav','hash',f'test-oss-audio-{i}',64,'{}'))
                clips[f'/deci/v1/course-preview/media/sound-{i}']=dict(en=en,zh=zh)
            face=dict(options=[dict(id='o0',label=zh),dict(id='o1',label='另一个')])
            conn.execute('INSERT INTO deci_course_activity VALUES (?,?,?,?,?,?,?,?,?)',
                         (f'{EDITION}/listen-{i}','l1','ref','listen',i,json.dumps(face),
                          json.dumps(dict(choice='o0',expected=f'{en} · {zh}')),asset,'local_preview'))
    app=create_app(dict(TESTING=True,SECRET_KEY='local-sound-fireworks-test-contract-key',DECI_COURSE_LAB_DB=str(db),
                        SQLALCHEMY_DATABASE_URI=f"sqlite:///{(tmp_path/'untouched.sqlite3').as_posix()}"))
    return app.test_client(),clips


def test_two_sound_order_partial_replay_and_idempotency(tmp_path):
    client,clips=fixture(tmp_path)
    assert client.post(API,json={**START,'mode':'spell'}).status_code==422
    assert client.post(API,json={**START,'lesson_no':2}).status_code==404
    run=client.post(API,json=START).json
    uri=f"{API}/{run['id']}"
    assert run['total']==3 and run['review']==[]
    assert client.post(API,json=START).json==run
    assert not {'answer','en','sequence'} & run['item'].keys()
    assert run['item']['audio_origin']=='synthetic_demo'

    def command(current, action, index, tag):
        value=None
        if index is not None:
            zh=clips[current['item']['audio_urls'][index]]['zh']
            value=next(o['id'] for o in current['item']['options'] if o['label']==zh)
        return dict(item_id=current['item']['id'],action=action,value=value,request_key=f'firework-action-{tag}')

    def apply(current,action,index,tag):
        return client.post(uri+'/actions',json=command(current,action,index,tag))

    assert apply(run,'ignite',0,'unheard').json['code']=='AUDIO_NOT_PLAYED'
    assert apply(run,'heard',0,'invalid-heard').status_code==422
    s=apply(run,'heard',None,'heard-pair').json
    wrong=command(s,'ignite',1,'reverse-order')
    missed=client.post(uri+'/actions',json=wrong).json
    assert missed['done']==0 and missed['item']['lit']==[] and missed['misses']==1
    assert client.post(uri+'/actions',json=wrong).json==missed
    first=apply(s,'ignite',0,'first-lit').json
    assert first['item']['id']!=s['item']['id'] and len(first['item']['lit'])==1
    assert client.get(uri).json==first
    assert apply(s,'ignite',1,'stale-slot').json['code']=='STALE_CARDS'
    assert apply(first,'ignite',0,'already-lit').status_code==422
    relisten=apply(first,'heard',None,'relisten').json
    assert relisten['item']['lit']==first['item']['lit']
    run=apply(first,'ignite',1,'second-lit').json
    assert run['done']==1 and not run['heard'] and run['item']['lit']==[]
    assert run['last']['verdict']=='burst' and run['review'][0]==[clips[url] for url in first['item']['audio_urls']]
    for i in (1,2):
        heard=apply(run,'heard',None,f'heard-{i}').json
        lit=apply(heard,'ignite',0,f'light-first-{i}').json
        run=apply(lit,'ignite',1,f'light-second-{i}').json
    assert run['complete'] and run['correct']==3 and run['item'] is None and len(run['review'])==3
    assert len({word['en'] for pair in run['review'] for word in pair})==6
    assert not (tmp_path/'untouched.sqlite3').exists()


def test_fireworks_excludes_words_without_enough_real_media(tmp_path):
    client,_=fixture(tmp_path,2)
    assert client.post(API,json=START).status_code==404
    generic=client.post(API,json={k:v for k,v in START.items() if k!='game'}).json
    assert generic['total']==6
