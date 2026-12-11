from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sqlite3

from app import create_app
from deci.course_lab import EDITION

ROOT=Path(__file__).resolve().parents[1]
API='/deci/v1/course-preview/practice/rounds'
START=dict(lesson_no=1,mode='speak',game='conversation-relay',start_key='relay-test-start-main')
OPENERS=['What’s your name?','He’s from Canada.','Good afternoon, Mr Li.','Hello, my friend!']


def fixture(tmp_path, missing=0):
    db=tmp_path/'deci-course-lab.sqlite3'
    with sqlite3.connect(db) as conn:
        for schema in ('course_lab_schema.sql','course_practice_schema.sql'):
            conn.executescript((ROOT/'deci'/schema).read_text(encoding='utf-8'))
        conn.execute('INSERT INTO deci_course_edition VALUES (?,?,?,?,?)',(EDITION,'Book','test-isbn','hash','{}'))
        conn.execute('INSERT INTO deci_content_source VALUES (?,?,?,?)',('source',EDITION,'hash','{}'))
        conn.execute('INSERT INTO deci_content_evidence VALUES (?,?,?,?,?)',('ref','source',9,'1','{}'))
        conn.execute('INSERT INTO deci_course_unit VALUES (?,?,?,?,?)',('u1',EDITION,1,'Unit 1','ref'))
        for no,text in enumerate(OPENERS,1):
            conn.execute('INSERT INTO deci_course_lesson VALUES (?,?,?,?,?)',(f'l{no}','u1',no,f'Lesson {no}','ref'))
            audio=None
            if no!=missing:
                audio=f'{EDITION}/relay-test-{no}'
                conn.execute('INSERT INTO deci_content_asset(id,edition_id,kind,mime,sha256,oss_key,byte_length,metadata_json) VALUES(?,?,?,?,?,?,?,?)',
                             (audio,EDITION,'audio','audio/wav','hash',f'relay-audio-{no}',64,'{}'))
            conn.execute('INSERT INTO deci_course_activity VALUES (?,?,?,?,?,?,?,?,?)',
                         (f'{EDITION}/speak-{no}',f'l{no}','ref','speak',1,json.dumps({'text':text}),'{}',audio,'local_preview'))
    return create_app(dict(TESTING=True,SECRET_KEY='local-conversation-relay-fixture-0001',DECI_COURSE_LAB_DB=str(db),
                           SQLALCHEMY_DATABASE_URI=f"sqlite:///{(tmp_path/'untouched.sqlite3').as_posix()}"))


def command(run,verb,token,value=None):
    return dict(item_id=run['item']['id'],action=verb,value=value,request_key=f'relay-action-{token}')


def test_relay_self_review_unlocks_partner_reply_and_never_scores(tmp_path):
    client=fixture(tmp_path).test_client()
    assert client.post(API,json={**START,'mode':'listen'}).status_code==422
    assert client.post(API,json={**START,'lesson_no':2}).status_code==404
    first=client.post(API,json=START).json
    path=f"{API}/{first['id']}"
    assert first['total']==3 and first['correct'] is None
    assert first['item']['opener']==OPENERS[0] and first['item']['audio_origin']=='synthetic_demo'
    assert 'response' not in first['item'] and 'response_zh' not in first['item']
    assert client.post(API,json=START).json==first
    clip=dict(clip_id='first-take-000000001',duration_ms=1250)
    assert client.post(path+'/actions',json=command(first,'checked','unheard',clip)).json['code']=='AUDIO_NOT_PLAYED'
    heard=client.post(path+'/actions',json=command(first,'heard','heard')).json
    assert heard['heard'] and client.get(path).json==heard
    assert client.post(path+'/actions',json=command(heard,'checked','not-reviewed',clip)).json['code']=='CLIP_NOT_REVIEWED'
    packet={**clip,'tempFilePath':'temp://dont-send'}
    assert client.post(path+'/actions',json=command(heard,'audition','reject-local-path',packet)).status_code==422
    assert client.post(path+'/actions',json=command(heard,'audition','ok-audition',clip)).json['done']==0
    assert client.post(path+'/actions',json=command(heard,'checked','wrong-length',{**clip,'duration_ms':1249})).json['code']=='CLIP_NOT_REVIEWED'
    submitted=command(heard,'checked','first-pass',clip)
    turned=client.post(path+'/actions',json=submitted).json
    assert turned['done']==1 and turned['correct'] is None and turned['heard'] is False
    assert turned['last']['response']=='Nice to meet you!' and turned['last']['verdict']=='relayed'
    assert turned['item']['opener']==OPENERS[1] and turned['topics']==['认识新伙伴']
    assert client.post(path+'/actions',json=submitted).json==turned
    assert client.get(path).json==turned
    for index,line in enumerate((OPENERS[1],OPENERS[3]),1):
        assert turned['item']['opener']==line
        heard=client.post(path+'/actions',json=command(turned,'heard',f'listen-{index}')).json
        assert client.post(path+'/actions',json=command(heard,'checked',f'old-audition-{index}',clip)).json['code']=='CLIP_NOT_REVIEWED'
        clip=dict(clip_id=f'relay-take-number-{index}',duration_ms=1250+index)
        client.post(path+'/actions',json=command(heard,'audition',f'audition-{index}',clip))
        turned=client.post(path+'/actions',json=command(heard,'checked',f'pass-{index}',clip)).json
    assert turned['complete'] and turned['correct'] is None and turned['done']==3 and turned['item'] is None
    assert len(turned['topics'])==3
    assert not (tmp_path/'untouched.sqlite3').exists()


def test_relay_uses_only_scenes_with_audio_and_two_confirms_count_once(tmp_path):
    app=fixture(tmp_path,missing=2)
    client=app.test_client()
    first=client.post(API,json=START).json
    assert first['total']==2
    route=f"{API}/{first['id']}/actions"
    clip=dict(clip_id='concurrent-take-0001',duration_ms=1200)
    client.post(route,json=command(first,'heard','heard-one'))
    client.post(route,json=command(first,'audition','review-one',clip))
    def confirm(i):
        with app.test_client() as browser:
            return browser.post(route,json=command(first,'checked',f'race-{i}',clip)).status_code
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(confirm,(0,1)))==[200,409]
    current=client.get(route.removesuffix('/actions')).json
    assert current['done']==1 and current['item']['opener']==OPENERS[3]
