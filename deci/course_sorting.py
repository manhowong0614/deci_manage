"""Sort known textbook words by semantic category. No main learning-account writes."""

import json
from random import Random
from secrets import token_urlsafe
import time

from flask import jsonify

from .course_lab import (MAX_AGE, RUN_WITH_LESSON, add, body_fields, database, digest,
                         encoded, lesson_row, load_run, preview, require, string_key)
from .course_recognition import published_pairs

SORTING='word-sorting'
CATEGORIES={
    'animals': ('动物', 'cat', {'cat':'猫','duck':'鸭','bird':'鸟','panda':'熊猫','tiger':'虎','horse':'马'}),
    'colours': ('颜色', 'red', {'red':'红','yellow':'黄','blue':'蓝','green':'绿','pink':'粉','purple':'紫'}),
    'numbers': ('数字', 'two', {'two':'二','three':'三','four':'四','five':'五','six':'六','seven':'七','eight':'八'}),
}
PER_SHELF=3


def build_deck(conn,lesson_id,run_id):
    release,bank=published_pairs(conn,lesson_id,whole_edition=True)
    require(release,'COURSE_NOT_OPEN','分类屋暂时没有可用的教材。',404)
    available={entry['en'].casefold():entry for entry in bank}
    rng=Random('sorting/'+run_id)
    deck=[]
    for category,(title,starter,curated) in CATEGORIES.items():
        pool=[available[key] for key,meaning in curated.items() if key in available and meaning in available[key]['zh']]
        require(len(pool)>=PER_SHELF,'COURSE_NOT_OPEN',f'「{title}」还没有足够的可分类单词。',404)
        featured=next((word for word in pool if word['en'].casefold()==starter),None)
        rest=[word for word in pool if word!=featured]
        selected=([featured]+rng.sample(rest,PER_SHELF-1)) if featured else rng.sample(rest,PER_SHELF)
        for word in selected:
            ident=digest(f'{run_id}/sorting/{word["en"]}'.encode())[:20]
            deck.append(dict(**word,id=ident,category=category,stored=False))
    rng.shuffle(deck)
    return release,deck


def sorting_state(row):
    state=json.loads(row['state_json'])
    require(state.get('game')==SORTING,'ROUND_NOT_FOUND','找不到这局单词分类。',404)
    return state


def sorting_view(row,state):
    deck=state['deck']
    bins=[]
    for name,(label,_,_) in CATEGORIES.items():
        items=[{k:w[k] for k in ('id','en','zh','lesson_no')} for w in deck if w['category']==name and w['stored']]
        bins.append(dict(id=name,label=label,capacity=PER_SHELF,items=items))
    done=sum(len(shelf['items']) for shelf in bins)
    return dict(id=row['id'],game=SORTING,done=done,total=len(deck),complete=done==len(deck),shelves=bins,
                cards=[dict(id=w['id'],label=w['en']) for w in deck if not w['stored']],last=state['last'])


@preview.post('/sorting/rounds')
def start_sorting():
    data=body_fields(('start_key',))
    require(string_key(data['start_key']))
    with database(write=True) as conn:
        now=int(time.time())
        conn.execute('DELETE FROM deci_course_match_run WHERE created_at<=?',(now-MAX_AGE,))
        old=conn.execute(RUN_WITH_LESSON+' WHERE m.start_key=?',(data['start_key'],)).fetchone()
        if old:
            state=json.loads(old['state_json'])
            require(state.get('game')==SORTING,'KEY_REUSED','开局编号已用于其他练习。',409)
            return jsonify(sorting_view(old,state))
        run_id=token_urlsafe(24)
        release,deck=build_deck(conn,lesson_row(conn,1)['id'],run_id)
        state=dict(game=SORTING,deck=deck,last=None)
        row=dict(id=run_id,release_id=release,start_key=data['start_key'],created_at=now,
                 completed_at=None,state_json=encoded(state))
        add(conn,'course_match_run',**row)
        return jsonify(sorting_view(row,state))


@preview.get('/sorting/rounds/<identifier>')
def resume_sorting(identifier):
    with database() as conn:
        row=load_run(conn,identifier)
        return jsonify(sorting_view(row,sorting_state(row)))


@preview.post('/sorting/rounds/<identifier>/actions')
def sorting_action(identifier):
    data=body_fields(('request_key','card','shelf'))
    card,shelf=data['card'],data['shelf']
    require(string_key(data['request_key']) and string_key(card) and isinstance(shelf,str) and shelf in CATEGORIES)
    fingerprint=digest(encoded([card,shelf]).encode())
    with database(write=True) as conn:
        row=dict(load_run(conn,identifier))
        state=sorting_state(row)
        old=conn.execute('SELECT payload_sha256,outcome_json FROM deci_course_match_attempt WHERE run_id=? AND request_key=?',
                         (identifier,data['request_key'])).fetchone()
        if old:
            require(old[0]==fingerprint,'KEY_REUSED','操作编号已使用，请刷新本局。',409)
            return jsonify(json.loads(old[1]))
        require(row['completed_at'] is None,'ROUND_COMPLETE','这局已经整理好了。',409)
        require(conn.execute('SELECT count(*) FROM deci_course_match_attempt WHERE run_id=?',(identifier,)).fetchone()[0]<160,
                'ROUND_LIMIT','这局已达到操作上限，可以再开一轮。',409)
        word=next((w for w in state['deck'] if w['id']==card and not w['stored']),None)
        require(word,'STALE_CARDS','这张卡已不在桌上，请刷新。',409)
        state['last']=dict(verdict='stored' if word['category']==shelf else 'miss',
                           card=card,shelf=shelf,label=word['en'],zh=word['zh'])
        if word['category']==shelf:
            word['stored']=True
            if all(w['stored'] for w in state['deck']):
                row['completed_at']=int(time.time())
        response=sorting_view(row,state)
        conn.execute('UPDATE deci_course_match_run SET state_json=?,completed_at=? WHERE id=?',
                     (encoded(state),row['completed_at'],identifier))
        add(conn,'course_match_attempt',run_id=identifier,request_key=data['request_key'],
            payload_sha256=fingerprint,outcome_json=encoded(response))
        return jsonify(response)
