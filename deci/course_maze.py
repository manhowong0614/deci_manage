"""Local Unit 1 recognition maze, using the course's published match pairs."""

import json
from random import Random
import re
from secrets import token_urlsafe
import time

from flask import jsonify

from .course_lab import (MAX_AGE, RUN_WITH_LESSON, add, body_fields, database, digest,
                         encoded, lesson_row, load_run, preview, require, string_key)
from .course_recognition import published_pairs

MAZE='word-maze'
FORKS=5
START=1
ADJACENT=((0,1),(0,2),(1,2))


def maze_bank(conn, anchor):
    release,bank=published_pairs(conn,anchor)
    require(release and bank,'COURSE_NOT_OPEN','这个 Unit 暂时没有认词路牌。',404)
    return release,bank


def terms(text):
    return set(re.findall(r'[a-z]+',text.casefold()))


def glosses(text):
    without_notes=re.sub(r'（[^）]*）|\([^)]*\)','',text)
    return {s.strip() for s in re.split(r'[，,、；;/。]',without_notes) if s.strip()}


def unambiguous(left,right):
    return (not terms(left['en']) & terms(right['en'])
            and not glosses(left['zh']) & glosses(right['zh']))


def make_trail(run_id, bank):
    rng=Random('maze/'+run_id)
    ranked=list(bank)
    rng.shuffle(ranked)
    # Start with a beginner-friendly word from the first lesson, then mix Unit 1.
    opener=next((w for w in bank if w['lesson_no']==1 and terms(w['en']) & {'hello','hi'}),None)
    if opener:
        ranked.remove(opener)
        ranked.insert(0,opener)
    col, stops=START,[]
    for word in ranked:
        if any(not unambiguous(word,stop['word']) for stop in stops):
            continue
        decoys=[other for other in bank if unambiguous(word,other)]
        if not decoys:
            continue
        target=rng.choice(ADJACENT[col])
        if stops and col==target==stops[-1]['from_col']:
            target=next(lane for lane in ADJACENT[col] if lane!=col)
        foil=rng.choice(decoys)
        stop_no=len(stops)
        signs=[]
        for lane in ADJACENT[col]:
            token=digest(f'{run_id}/maze/{stop_no}/{lane}'.encode())[:20]
            signs.append(dict(id=token,col=lane,label=(word if lane==target else foil)['en']))
        stops.append(dict(word=word,from_col=col,to_col=target,roads=signs))
        col=target
        if len(stops)==FORKS:
            break
    require(stops,'COURSE_NOT_OPEN','词组释义太相近，暂时没有可用的岔路。',404)
    return stops


def maze_state(row):
    state=json.loads(row['state_json'])
    require(state.get('game')==MAZE,'ROUND_NOT_FOUND','找不到这局词义迷宫。',404)
    return state


def maze_view(row,state):
    stops,done=state['stops'],state['done']
    complete=done==len(stops)
    fork=None if complete else dict(clue=stops[done]['word']['zh'],roads=stops[done]['roads'],hint=state['hint'])
    visited=[dict(col=stage['to_col'],**stage['word']) for stage in stops[:done]]
    return dict(id=row['id'],game=MAZE,unit_no=1,total=len(stops),done=done,complete=complete,
                path=[START]+[step['col'] for step in visited],visited=visited,fork=fork,misses=state['misses'],
                last=state['last'])


@preview.post('/maze/rounds')
def start_maze():
    data=body_fields(('start_key',))
    require(string_key(data['start_key']))
    with database(write=True) as conn:
        now=int(time.time())
        conn.execute('DELETE FROM deci_course_match_run WHERE created_at<=?',(now-MAX_AGE,))
        old=conn.execute(RUN_WITH_LESSON+' WHERE m.start_key=?',(data['start_key'],)).fetchone()
        if old:
            state=json.loads(old['state_json'])
            require(state.get('game')==MAZE,'KEY_REUSED','开局编号已用于其他练习。',409)
            return jsonify(maze_view(old,state))
        release,bank=maze_bank(conn,lesson_row(conn,1)['id'])
        identifier=token_urlsafe(24)
        state=dict(game=MAZE,stops=make_trail(identifier,bank),done=0,hint=None,last=None,misses=0)
        row=dict(id=identifier,release_id=release,start_key=data['start_key'],created_at=now,
                 completed_at=None,state_json=encoded(state))
        add(conn,'course_match_run',**row)
        return jsonify(maze_view(row,state))


@preview.get('/maze/rounds/<identifier>')
def resume_maze(identifier):
    with database() as conn:
        row=load_run(conn,identifier)
        return jsonify(maze_view(row,maze_state(row)))


@preview.post('/maze/rounds/<identifier>/actions')
def maze_action(identifier):
    data=body_fields(('request_key','kind','step','road'))
    kind,step,road=data['kind'],data['step'],data['road']
    require(string_key(data['request_key']) and type(step) is int
            and ((kind=='hint' and road is None) or (kind=='step' and string_key(road))))
    fingerprint=digest(encoded([kind,step,road]).encode())
    with database(write=True) as conn:
        row=dict(load_run(conn,identifier))
        state=maze_state(row)
        old=conn.execute('SELECT payload_sha256,outcome_json FROM deci_course_match_attempt WHERE run_id=? AND request_key=?',
                         (identifier,data['request_key'])).fetchone()
        if old:
            require(old[0]==fingerprint,'KEY_REUSED','操作编号已使用，请刷新本局。',409)
            return jsonify(json.loads(old[1]))
        require(row['completed_at'] is None,'ROUND_COMPLETE','这局迷宫已经走完。',409)
        require(step==state['done'],'STALE_CARDS','当前岔路已变化，请刷新。',409)
        require(conn.execute('SELECT count(*) FROM deci_course_match_attempt WHERE run_id=?',(identifier,)).fetchone()[0]<120,
                'ROUND_LIMIT','这局已达到操作上限，可再走一轮。',409)
        stop=state['stops'][step]
        if kind=='hint':
            state['hint']=next(s['id'] for s in stop['roads'] if s['col']==stop['to_col'])
            state['last']=dict(verdict='hint')
        else:
            sign=next((s for s in stop['roads'] if s['id']==road),None)
            require(sign)
            if sign['col']==stop['to_col']:
                state['done']+=1
                state['hint']=None
                state['last']=dict(verdict='correct')
                if state['done']==len(state['stops']):
                    row['completed_at']=int(time.time())
            else:
                state['misses']+=1
                state['last']=dict(verdict='miss',road=road)
        response=maze_view(row,state)
        conn.execute('UPDATE deci_course_match_run SET state_json=?,completed_at=? WHERE id=?',
                     (encoded(state),row['completed_at'],identifier))
        add(conn,'course_match_attempt', run_id=identifier,request_key=data['request_key'],
            payload_sha256=fingerprint,outcome_json=encoded(response))
        return jsonify(response)
