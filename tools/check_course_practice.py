"""Exercise every local course mode on a disposable copy of the curriculum DB."""

import argparse
from collections import Counter
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from app import create_app
from deci.course_practice import public_id

BASE='/deci/v1/course-preview'
ALL={'recognize':182,'listen':182,'spell':182,'speak':28,'phrase':28,'sentence':28}


def check(db):
    scratch=(ROOT/'.tools').resolve()
    scratch.mkdir(exist_ok=True)
    with TemporaryDirectory(prefix='course-practice-verification-',dir=scratch) as tmp:
        path=Path(tmp).resolve()
        assert path.parent==scratch
        testdb=path/'deci-course-lab.sqlite3'
        with closing(sqlite3.connect(db.resolve().as_uri()+'?mode=ro',uri=True)) as original, closing(sqlite3.connect(testdb)) as clone:
            original.backup(clone)
        app=create_app(dict(TESTING=True,SECRET_KEY='course-practice-local-verification-only',DECI_COURSE_LAB_DB=str(testdb),
                            SQLALCHEMY_DATABASE_URI=f"sqlite:///{(path/'unused-legacy.sqlite3').as_posix()}"))
        client=app.test_client()
        conn=sqlite3.connect(testdb)
        try:
            catalog=client.get(BASE+'/lessons').json['lessons']
            assert len(catalog)==28 and sum(row['word_count'] for row in catalog)==160
            total=Counter()
            for lesson in catalog:
                n=lesson['lesson_no']
                assert not lesson['listening_open'] and not lesson['speaking_open'] and lesson['original_audio']=='not_supplied'
                if n in (13,14,27,28):
                    detail=client.get(BASE+f'/lesson?lesson={n}').json
                    assert lesson['word_count']==0 and len(detail['words'])==lesson['match_pairs'],(n,detail)
                assert set(lesson['preview_modes'])==set(ALL),(n,lesson)
                for mode,count in lesson['preview_modes'].items():
                    assert count>0
                    total[mode]+=count
                    route=BASE+('/rounds' if mode=='recognize' else '/practice/rounds')
                    params=dict(lesson_no=n,start_key=f'book-verifier-start-{n:02}-{mode}')
                    if mode!='recognize':params['mode']=mode
                    started=client.post(route,json=params)
                    assert started.status_code==200,(n,mode,started.json)
                    r=started.json
                    token=r['id']
                    assert r['lesson_no']==n and r['total']==count
                    if mode=='recognize':
                        board=json.loads(conn.execute('SELECT state_json FROM deci_course_match_run WHERE id=?',(token,)).fetchone()[0])
                        for i,pair in enumerate(board['pairs']):
                            reply=client.post(f'{route}/{token}/actions',json=dict(request_key=f'book-match-{i:04}-card',kind='match',ids=pair['ids']))
                            assert reply.status_code==200 and reply.json['verdict']=='correct',(n,reply.json)
                        assert reply.json['round']['complete']
                        continue
                    for i in range(count):
                        item=r['item']
                        assert not any(k in item for k in ('answer','expected','accepted','sequence'))
                        cid,face,answer=conn.execute('SELECT id,face_json,answer_json FROM deci_course_activity WHERE id LIKE ?',
                                                      ('%/'+item['id'],)).fetchone()
                        face,answer=map(json.loads,(face,answer))
                        if mode in ('listen','speak'):
                            assert item['audio_url'] and item['audio_origin']=='synthetic_demo'
                            asset=conn.execute('SELECT oss_key FROM deci_content_asset WHERE id LIKE ?',('%/'+item['audio_url'].rsplit('/',1)[-1],)).fetchone()
                            assert asset and asset[0].startswith('deci/course-materials/')
                            heard=dict(request_key=f'book-first-heard-{i:04}',item_id=item['id'],action='heard',value=None)
                            reply=client.post(f'{route}/{token}/actions',json=heard)
                            assert reply.status_code==200 and reply.json['heard']
                        if mode in ('listen','phrase'):
                            value=public_id(token,cid,answer['choice'])
                        elif mode=='sentence':
                            options=list(face['options'])
                            value=[]
                            for label in answer['sequence']:
                                choice=next(x for x in options if x['label']==label)
                                options.remove(choice)
                                value.append(public_id(token,cid,choice['id']))
                        elif mode=='spell':
                            value=answer['accepted'][0]
                        else:
                            value=1800
                        payload=dict(request_key=f'book-first-answer-{i:04}',item_id=item['id'],action='checked' if mode=='speak' else 'answer',value=value)
                        reply=client.post(f'{route}/{token}/actions',json=payload)
                        assert reply.status_code==200,(n,mode,i,reply.json)
                        r=reply.json
                        assert r['done']==i+1 and r['last']['verdict']==('completed' if mode=='speak' else 'correct')
                        if i==0:
                            retry=client.post(f'{route}/{token}/actions',json=payload)
                            assert retry.json==r
                    assert r['complete'] and r['correct']==(None if mode=='speak' else count),(n,mode,r)
            assert total==ALL,total
            assert not (path/'unused-legacy.sqlite3').exists()
        finally:
            conn.close()
    print('28 lessons / 168 completed rounds / 630 activities / all modes and review lessons verified')


if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--db-file',type=Path,default=ROOT/'instance/deci-course-lab.sqlite3')
    check(cli.parse_args().db_file)
