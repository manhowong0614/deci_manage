"""Radio acknowledgement contract. Recordings are never sent to the API."""

import json
from pathlib import Path
import sqlite3

from app import create_app
from deci.course_lab import EDITION
from deci.course_practice import RADIO


ROOT=Path(__file__).resolve().parents[1]
API='/deci/v1/course-preview/practice/rounds'


def test_echo_radio_requires_listening_and_matching_review_but_gives_no_score(tmp_path):
    lab=tmp_path/'deci-course-lab.sqlite3'
    with sqlite3.connect(lab) as conn:
        conn.executescript((ROOT/'deci/course_lab_schema.sql').read_text(encoding='utf-8'))
        conn.executescript((ROOT/'deci/course_practice_schema.sql').read_text(encoding='utf-8'))
        conn.execute('INSERT INTO deci_course_edition VALUES (?,?,?,?,?)',(EDITION,'Book','fixture-isbn','hash','{}'))
        conn.execute('INSERT INTO deci_content_source VALUES (?,?,?,?)',('source',EDITION,'hash','{}'))
        conn.execute('INSERT INTO deci_content_evidence VALUES (?,?,?,?,?)',('ref','source',8,'1','{}'))
        conn.execute('INSERT INTO deci_course_unit VALUES (?,?,?,?,?)',('u1',EDITION,1,'Unit 1','ref'))
        conn.execute('INSERT INTO deci_course_lesson VALUES (?,?,?,?,?)',('l1','u1',1,'Demo','ref'))
        asset=f'{EDITION}/rec-fixture'
        conn.execute('INSERT INTO deci_content_asset(id,edition_id,kind,mime,sha256,oss_key,byte_length,metadata_json) VALUES(?,?,?,?,?,?,?,?)',
                     (asset,EDITION,'audio','audio/wav','hash','demo-audio',25,'{}'))
        face=json.dumps(dict(prompt='跟读',text='What’s your name?'),ensure_ascii=False)
        conn.execute('INSERT INTO deci_course_activity VALUES(?,?,?,?,?,?,?,?,?)',
                     (f'{EDITION}/speak-1','l1','ref','speak',1,face,'{}',asset,'local_preview'))
    app=create_app(dict(TESTING=True,SECRET_KEY='echo-radio-local-course-contract-key',DECI_COURSE_LAB_DB=str(lab),
                        SQLALCHEMY_DATABASE_URI=f"sqlite:///{(tmp_path/'unchanged.sqlite3').as_posix()}"))
    client=app.test_client()
    start=dict(lesson_no=1,mode='speak',start_key='echo-radio-example-start-01')
    assert client.post(API,json={**start,'game':RADIO,'mode':'listen'}).status_code==422
    run=client.post(API,json={**start,'game':RADIO}).json
    assert run['game']==RADIO and run['correct'] is None and run['reviewed_takes']==0
    assert run['item']['audio_origin']=='synthetic_demo'
    assert client.post(API,json=start).status_code==409
    take=dict(clip_id='test-echo-radio-recording-a',duration_ms=1700)
    def act(action,value,i):
        return client.post(f"{API}/{run['id']}/actions",json=dict(item_id=run['item']['id'],action=action,value=value,
                            request_key=f'radio-contract-fixture-{i:02}'))

    assert act('audition',take,1).json['code']=='AUDIO_NOT_PLAYED'
    assert act('heard',None,2).json['heard']
    assert act('checked',take,3).json['code']=='CLIP_NOT_REVIEWED'
    assert act('audition',{**take,'filePath':'a-file-path-is-not-accepted'},4).status_code==422
    reviewed=act('audition',take,5).json
    assert reviewed['done']==0 and reviewed['reviewed_takes']==1 and act('audition',take,5).json==reviewed
    assert act('checked',{**take,'duration_ms':1800},6).json['code']=='CLIP_NOT_REVIEWED'
    result=act('checked',take,7).json
    assert result['complete'] and result['done']==1 and result['correct'] is None
    assert result['last']=={'verdict':'completed','expected':None} and result['reviewed_takes']==0
    assert act('checked',take,7).json==result
    assert act('checked',take,8).json['code']=='ROUND_COMPLETE'
    assert client.get(f"{API}/{run['id']}").json==result

    ordinary=client.post(API,json={**start,'start_key':'standard-speaking-example-01'}).json
    path=f"{API}/{ordinary['id']}/actions"
    body=dict(item_id=ordinary['item']['id'],action='heard',value=None,request_key='standard-speak-first-heard')
    assert client.post(path,json=body).json['heard']
    assert client.post(path,json={**body,'action':'audition','request_key':'standard-speak-reject-audition','value':take}).status_code==422
    assert client.post(path,json={**body,'action':'checked','request_key':'standard-speak-checked','value':1700}).json['complete']
    assert not (tmp_path/'unchanged.sqlite3').exists()
