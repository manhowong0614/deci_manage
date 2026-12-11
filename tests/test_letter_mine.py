import json
from pathlib import Path
import sqlite3

from app import create_app
from deci.course_lab import EDITION
from deci.course_practice import MINE, MINE_RECALL, MINE_WORDS


ROOT=Path(__file__).resolve().parents[1]
API='/deci/v1/course-preview/practice/rounds'


def short_course(tmp_path):
    db=tmp_path/'deci-course-lab.sqlite3'
    with sqlite3.connect(db) as conn:
        conn.executescript((ROOT/'deci/course_lab_schema.sql').read_text(encoding='utf-8'))
        conn.executescript((ROOT/'deci/course_practice_schema.sql').read_text(encoding='utf-8'))
        conn.execute('INSERT INTO deci_course_edition VALUES (?,?,?,?,?)',(EDITION,'Book','fixture-isbn','fixture-hash','{}'))
        conn.execute('INSERT INTO deci_content_source VALUES (?,?,?,?)',('source',EDITION,'hash','{}'))
        conn.execute('INSERT INTO deci_content_evidence VALUES (?,?,?,?,?)',('ref','source',8,'1','{}'))
        conn.execute('INSERT INTO deci_course_unit VALUES (?,?,?,?,?)',('u1',EDITION,1,'Unit 1','ref'))
        conn.execute('INSERT INTO deci_course_lesson VALUES (?,?,?,?,?)',('l1','u1',1,'Test lesson','ref'))
        for i,word in enumerate(('hello',*MINE_WORDS),1):
            face={'prompt':'根据中文拼单词','clue':f'词条 {i}'}
            answer={'accepted':['hello','hi'] if word=='hello' else [word]}
            conn.execute('INSERT INTO deci_course_activity VALUES (?,?,?,?,?,?,?,?,?)',
                         (f'{EDITION}/spell-{i}','l1','ref','spell',i,json.dumps(face),json.dumps(answer),None,'local_preview'))
    app=create_app(dict(TESTING=True,SECRET_KEY='local-letter-mine-test-contract-key',DECI_COURSE_LAB_DB=str(db),
                        SQLALCHEMY_DATABASE_URI=f"sqlite:///{(tmp_path/'untouched.sqlite3').as_posix()}"))
    return app.test_client()


def test_mine_keeps_confirmed_slots_and_does_not_advance_on_wrong(tmp_path):
    client=short_course(tmp_path)
    start={'lesson_no':1,'mode':'spell','game':MINE,'start_key':'mine-example-start-001'}
    assert client.post(API,json={**start,'mode':'listen'}).status_code==422
    assert client.post(API,json={**start,'lesson_no':2}).status_code==404
    run=client.post(API,json=start).json
    assert run['game']==MINE and run['total']==5 and run['item']['id']=='spell-2'
    assert run['baked_words']==[]
    assert run['item']['slots']==4 and not any(k in run['item'] for k in ('answer','accepted','word'))
    assert {t['letter'] for t in run['item']['tiles']}==set('nameos')

    def tiles(value):
        options=list(run['item']['tiles']); output=[]
        for letter in value:
            tile=next(t for t in options if t['letter']==letter)
            options.remove(tile);output.append(tile['id'])
        return output

    path=f"{API}/{run['id']}/actions"
    def lay(ids,seq,action='lay'):
        return client.post(path,json=dict(request_key=f'mine-repair-example-{seq:03}',item_id=run['item']['id'],action=action,value=ids))

    ids=tiles('naoe')
    assert lay([ids[0],ids[0],ids[2],ids[3]],1).status_code==422
    assert lay('name',2,'answer').status_code==422
    wrong=lay(ids,3).json
    assert wrong['done']==0 and wrong['last']=={'verdict':'incorrect'} and wrong['repairs']==1
    assert wrong['baked_words']==[]
    assert wrong['item']['confirmed']==[ids[0],ids[1],None,ids[3]]
    assert lay(ids,3).json==wrong
    assert client.get(f"{API}/{run['id']}").json==wrong
    assert lay(tiles('anme'),4).json['code']=='STALE_CARDS'
    correct=lay(tiles('name'),5).json
    assert correct['done']==1 and correct['first_try']==0 and correct['repairs']==1
    assert correct['baked_words']==['name']
    assert correct['item']['confirmed']==[None]*4


def test_independent_recall_does_not_show_tiles_or_change_regular_spelling(tmp_path):
    client=short_course(tmp_path)
    example={'lesson_no':1,'mode':'spell','start_key':'mine-example-start-002'}
    run=client.post(API,json={**example,'game':MINE_RECALL}).json
    assert run['total']==5 and run['game']==MINE_RECALL
    assert {'tiles','slots','confirmed','answer'}.isdisjoint(run['item'])
    path=f"{API}/{run['id']}/actions"
    phrase=dict(item_id=run['item']['id'],action='recall',request_key='mine-recall-missed-0001',value='naem')
    wrong=client.post(path,json=phrase).json
    assert wrong['done']==0 and wrong['last']=={'verdict':'incorrect'}
    correct=client.post(path,json={**phrase,'request_key':'mine-recall-right-0002','value':'NAME'}).json
    assert correct['done']==1 and correct['correct']==1 and correct['repairs']==1
    assert correct['baked_words']==['name']
    normal=client.post(API,json={**example,'start_key':'standard-spell-round-0001'}).json
    assert normal['total']==6 and normal['item']['id']=='spell-1'
    result=client.post(f"{API}/{normal['id']}/actions",json={**phrase,'request_key':'standard-spell-answer-01',
                         'item_id':normal['item']['id'],'action':'answer','value':'hi'}).json
    assert result['done']==1 and result['last']['verdict']=='correct'
    assert not (tmp_path/'untouched.sqlite3').exists()
