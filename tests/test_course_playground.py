from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import sqlite3

import pytest

from deci.course_lab import EDITION
from test_sound_fireworks import fixture as listening_fixture

API='/deci/v1/course-preview/practice/rounds'


@pytest.fixture
def app(tmp_path):
    client,_=listening_fixture(tmp_path)
    app=client.application
    with sqlite3.connect(tmp_path/'deci-course-lab.sqlite3') as conn:
        conn.execute('INSERT INTO deci_course_unit VALUES (?,?,?,?,?)',('u-more',EDITION,2,'Unit 2','ref'))
        for no in (5,6,7,8,10,13,19,22):
            conn.execute('INSERT INTO deci_course_lesson VALUES (?,?,?,?,?)',(f'l{no}','u-more',no,f'Lesson {no}','ref'))

        def add(no,mode,face,answer,asset=None,ordinal=1,state='local_preview'):
            conn.execute('INSERT INTO deci_course_activity VALUES (?,?,?,?,?,?,?,?,?)',
                         (f'{EDITION}/{mode}-{no}-{ordinal}',f'l{no}','ref',mode,ordinal,json.dumps(face),json.dumps(answer),asset,state))

        for i,(word,clue) in enumerate([('name','名字'),('your','你的'),('meet','见到'),('nice','愉快')],1):
            add(1,'spell',{'clue':clue},{'accepted':[word]},ordinal=i)
        add(1,'spell',{'clue':'你好'},{'accepted':['hello','hi']},ordinal=5)
        for no,line,meaning in [(5,'I have six classes today.','我今天有六节课。'),(6,'Sit down, please.','请坐。'),
                                (7,'There are twelve basketballs.','有十二个篮球。'),(8,'There are fifteen pandas in my family.','我家有十五只熊猫。'),
                                (10,'It’s a big cat.','它是一只大猫。'),(13,'It’s an old rabbit.','它是一只老兔子。'),
                                (22,'I see a rainbow.','我看见一道彩虹。')]:
            add(no,'sentence',{'clue':meaning},{'expected':line})
        for no,phrase,meaning in [(6,'sit down','坐下'),(10,'a big cat','一只大猫'),(22,'a rainbow','一道彩虹')]:
            add(no,'phrase',{'clue':meaning},{'expected':phrase})
        for no,line in [(10,'It’s a big cat.'),(19,'I see a bee.'),(22,'I see a rainbow.')]:
            add(no,'speak',{'text':line},{},f'{EDITION}/sound-{no % 6 + 1}')
        for idx in range(1,7):
            oss=f'test-oss-audio-{idx}'
            wav=b'RIFF'+oss.encode()
            conn.execute('UPDATE deci_content_asset SET sha256=?,byte_length=? WHERE oss_key=?',(sha256(wav).hexdigest(),len(wav),oss))
    app.config['DECI_COURSE_OSS_READER']=lambda oss,n: b'RIFF'+oss.encode()
    yield app
    assert not (tmp_path/'untouched.sqlite3').exists()


def start(client,game,mode):
    request=dict(game=game,mode=mode,lesson_no=1,start_key=f'playground-test-{game}')
    result=client.post(API,json=request)
    assert result.status_code==200,result.json
    assert client.post(API,json=request).json==result.json
    return result.json


def packet(board,action,value,label):
    return dict(item_id=board['item']['id'],action=action,value=value,request_key=f'playground-action-{label}')


def send(client,board,action,value,label):
    return client.post(f"{API}/{board['id']}/actions",json=packet(board,action,value,label))


def test_scout_aliases_only_current_audio_and_requires_all_three(app):
    c=app.test_client()
    b=start(c,'sound-scout','listen')
    assert b['total']==3 and b['item']['audio_origin']=='synthetic_demo'
    first=b
    while not b['complete']:
        i=b['done']
        paths=b['item']['clips']
        assert len(set(paths))==3 and 'odd' not in b['item']
        resp=[c.get(path) for path in paths]
        assert all(r.status_code==200 and r.mimetype=='audio/wav' for r in resp)
        wavs=[r.data for r in resp]
        odd=next(j for j,wav in enumerate(wavs) if wavs.count(wav)==1)
        assert send(c,b,'scout',odd,f'early-{i}').json['code']=='AUDIO_NOT_PLAYED'
        for index in (0,0,2,1):
            b=send(c,b,'heard',index,f'{i}-played-{index}').json
        assert b['item']['played']==[0,1,2]
        wrong=send(c,b,'scout',(odd+1)%3,f'wrong-{i}').json
        assert wrong['done']==i and wrong['last']=={'verdict':'miss'}
        b=send(c,b,'scout',odd,f'right-{i}').json
        assert b['done']==i+1 and c.get(paths[0]).status_code==404
    assert c.get(f"{API}/{first['id']}").json==b and len(b['review'])==3


def test_vault_hints_wrong_input_concurrent_replay_and_no_ambiguous_clue(app):
    c=app.test_client()
    b=start(c,'word-vault','spell')
    assert b['total']==4 and b['item']['slots']==4 and 'word' not in b['item']
    hint=send(c,b,'initial',None,'hint').json
    assert hint['item']['initial']=='n' and hint['done']==0
    miss=send(c,b,'unlock','nape','wrong').json
    assert miss['done']==0 and miss['item']['initial']=='n'
    uri=f"{API}/{b['id']}"
    assert c.get(uri).json==miss
    assert send(c,b,'unlock','n4me','invalid').status_code==422
    def same(_):
        with app.test_client() as other:
            return send(other,b,'unlock','NAME','unlock-same').json
    with ThreadPoolExecutor(max_workers=2) as pool:
        first,repeat=list(pool.map(same,range(2)))
    assert first==repeat and first['done']==1 and first['correct']==1
    assert 'initial' not in first['item']
    assert send(c,b,'unlock','name','stale').json['code']=='STALE_CARDS'
    assert send(c,b,'unlock','your','unlock-same').json['code']=='KEY_REUSED'


def test_report_disallows_audio_bytes_and_checks_each_take_in_order(app):
    c=app.test_client()
    b=start(c,'picture-reporter','speak')
    clip=dict(clip_id='report-take-test-a',duration_ms=950)
    other=dict(clip_id='report-take-test-b',duration_ms=951)
    uri=f"{API}/{b['id']}"
    assert b['total']==3 and 'audio_url' not in b['item'] and 'line' not in b['item'] and b['correct'] is None
    assert send(c,b,'seal',clip,'seal-early').json['code']=='CLIP_NOT_REVIEWED'
    assert send(c,b,'draft',{**clip,'audio':'base64'},'forbid-audio').status_code==422
    drafted=send(c,b,'draft',clip,'record').json
    assert c.get(uri).json==drafted
    assert c.get(drafted['item']['audio_url']).status_code==200
    assert send(c,b,'compare',clip,'compare-early').json['code']=='AUDIO_NOT_PLAYED'
    assert send(c,b,'heard',clip,'heard').json['item']['model_heard']
    assert send(c,b,'seal',clip,'before-own').json['code']=='CLIP_NOT_REVIEWED'
    assert send(c,b,'compare',clip,'self').json['item']['compared']
    assert not send(c,b,'draft',other,'rerecord').json['item']['compared']
    assert send(c,b,'seal',clip,'old-take').json['code']=='CLIP_NOT_REVIEWED'
    send(c,b,'heard',other,'new-heard')
    send(c,b,'compare',other,'new-self')
    result=send(c,b,'seal',other,'seal-after').json
    assert result['done']==1 and result['correct'] is None and 'take' not in result['item']


def test_game_rejects_wrong_mode_and_unavailable_material(app):
    c=app.test_client()
    request=dict(game='picture-reporter',mode='listen',lesson_no=1,start_key='playground-missing-content')
    assert c.post(API,json=request).status_code==422
    with sqlite3.connect(app.config['DECI_COURSE_LAB_DB']) as conn:
        conn.execute("DELETE FROM deci_course_activity WHERE mode='speak' AND lesson_id='l10'")
    response=c.post(API,json={**request,'mode':'speak'})
    assert response.status_code==404 and response.json['code']=='COURSE_NOT_OPEN'


@pytest.mark.parametrize(('game','mode','verb','wrong','right','secret'),[
    ('phrase-spotlight','phrase','spot',[0,2],[0,1],'span'),
    ('sentence-canvas','sentence','paint',['class','4'],['class','6'],'target'),
])
def test_phrases_and_sentences_retry_without_losing_the_card(app,game,mode,verb,wrong,right,secret):
    c=app.test_client()
    b=start(c,game,mode)
    assert b['total']>=3 and secret not in b['item']
    res=send(c,b,verb,wrong,'not-the-answer').json
    assert res['last']=={'verdict':'miss'} and b['item']==res['item'] and res['done']==0
    right=send(c,b,verb,right,'resolved').json
    assert right['done']==1 and right['last']['verdict']=='done' and len(right['review'])==1
    assert right['review'][0]['lesson_no'] in (5,6)
