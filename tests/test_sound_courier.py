"""Contract boundaries for the listening game, independent of the default drill."""

import json
from pathlib import Path
import sqlite3

from app import create_app
from deci.course_lab import EDITION
from deci.course_practice import COURIER


API='/deci/v1/course-preview/practice/rounds'


def test_courier_retries_parcel_without_revealing_or_skipping(tmp_path):
    course=tmp_path/'deci-course-lab.sqlite3'
    root=Path(__file__).resolve().parents[1]
    lesson=f'{EDITION}/lesson'
    with sqlite3.connect(course) as conn:
        conn.executescript((root/'deci/course_lab_schema.sql').read_text(encoding='utf-8'))
        conn.executescript((root/'deci/course_practice_schema.sql').read_text(encoding='utf-8'))
        conn.execute('INSERT INTO deci_course_edition VALUES (?,?,?,?,?)',(EDITION,'Book','fixture-isbn','fixture-hash','{}'))
        conn.execute('INSERT INTO deci_content_source VALUES (?,?,?,?)',('source',EDITION,'hash','{}'))
        conn.execute('INSERT INTO deci_content_evidence VALUES (?,?,?,?,?)',('ref','source',8,'1','{}'))
        conn.execute('INSERT INTO deci_course_unit VALUES (?,?,?,?,?)',('u1',EDITION,1,'Unit 1','ref'))
        conn.execute('INSERT INTO deci_course_lesson VALUES (?,?,?,?,?)',(lesson,'u1',1,'Test lesson','ref'))
        conn.execute('INSERT INTO deci_content_asset(id,edition_id,kind,mime,sha256,oss_key,byte_length,metadata_json) VALUES(?,?,?,?,?,?,?,?)',
                     (f'{EDITION}/rec-test',EDITION,'audio','audio/wav','hash','test-audio',64,'{}'))
        for i,labels in enumerate((('你好','再见'),('名字','早晨')),1):
            face={'prompt':'听音选词义','options':[{'id':'correct','label':labels[0]},{'id':'other','label':labels[1]}]}
            answer={'choice':'correct','expected':labels[0]}
            conn.execute('INSERT INTO deci_course_activity VALUES (?,?,?,?,?,?,?,?,?)',
                         (f'{EDITION}/listen-{i}',lesson,'ref','listen',i,json.dumps(face),json.dumps(answer),f'{EDITION}/rec-test','local_preview'))

    app=create_app(dict(TESTING=True,SECRET_KEY='local-courier-contract-fixture-32chars',DECI_COURSE_LAB_DB=str(course),
                        SQLALCHEMY_DATABASE_URI=f"sqlite:///{(tmp_path/'untouched.sqlite3').as_posix()}"))
    client=app.test_client()
    params=dict(lesson_no=1,mode='listen',start_key='courier-start-fixture-0001')
    assert client.post(API,json={**params,'mode':'spell','game':COURIER}).status_code==422
    started=client.post(API,json={**params,'game':COURIER})
    assert started.status_code==200
    first=started.json
    assert first['game']==COURIER and first['done']==0 and first['total']==2
    assert client.post(API,json=params).status_code==409
    path=f"{API}/{first['id']}/actions"

    def act(run,command,value,seq):
        return client.post(path,json=dict(item_id=run['item']['id'],action=command,value=value,request_key=f'courier-fixture-{seq:03}'))

    wrong=next(x['id'] for x in first['item']['options'] if x['label']=='再见')
    right=next(x['id'] for x in first['item']['options'] if x['label']=='你好')
    assert act(first,'deliver',wrong,1).json['code']=='AUDIO_NOT_PLAYED'
    assert act(first,'heard',None,2).json['heard']
    assert act(first,'answer',right,3).status_code==422
    missed=act(first,'deliver',wrong,4).json
    assert missed['done']==0 and missed['item']['id']==first['item']['id'] and missed['heard']
    assert missed['last']=={'verdict':'incorrect'} and missed['misdeliveries']==1
    assert act(first,'deliver',wrong,4).json==missed   # Network repeat cannot count twice.
    assert client.get(f"{API}/{first['id']}").json==missed
    next_round=act(first,'deliver',right,5).json
    assert next_round['done']==1 and not next_round['heard'] and next_round['first_try']==0
    assert act(first,'deliver',right,6).json['code']=='STALE_CARDS'
    assert act(next_round,'heard',None,7).json['heard']
    second=next(x['id'] for x in next_round['item']['options'] if x['label']=='名字')
    completed=act(next_round,'deliver',second,8).json
    assert completed['complete'] and completed['done']==2 and completed['first_try']==1 and completed['misdeliveries']==1
    assert completed['item'] is None

    ordinary=client.post(API,json={**params,'start_key':'listening-start-fixture-0002'}).json
    ordinary_path=f"{API}/{ordinary['id']}/actions"
    item=ordinary['item']['id']
    assert client.post(ordinary_path,json=dict(item_id=item,action='heard',value=None,request_key='ordinary-heard-fixture')).status_code==200
    normal_wrong=next(x['id'] for x in ordinary['item']['options'] if x['label']=='再见')
    assert client.post(ordinary_path,json=dict(item_id=item,action='deliver',value=normal_wrong,request_key='ordinary-bad-action')).status_code==422
    result=client.post(ordinary_path,json=dict(item_id=item,action='answer',value=normal_wrong,request_key='ordinary-answer-fixture')).json
    assert result['done']==1 and result['last']['expected']=='你好' and 'game' not in result
    assert not (tmp_path/'untouched.sqlite3').exists()
