"""Practice rounds for the local, classroom-review curriculum. No old-game writes."""

from hashlib import sha256
import json
from random import Random
from secrets import token_urlsafe
import time
import unicodedata

from flask import jsonify

from .course_lab import (MAX_AGE, add, body_fields, database, digest, encoded, lesson_number,
                         lesson_row, media, media_url, preview, require, string_key)
from . import course_fireworks as fireworks
from . import course_detective as detective
from . import course_relay as relay
from . import course_action_blocks as action_blocks
from . import course_comic as comic
from . import course_playground as playground

MODES=('spell','listen','speak','phrase','sentence')
COURIER='sound-courier'
MINE='letter-mine'
MINE_RECALL='letter-mine-recall'
MINE_WORDS={'name':'os','what':'ep','your':'an','nice':'ks','meet':'ai'}
RADIO='echo-radio'
CLAW='phrase-claw'
CAMERA='sentence-camera'
CAMERA_SCENES={
    (1,'What’s your name?'):'name',
    (2,'He’s from Canada.'):'canada',
    (3,'Good afternoon, Mr Li.'):'afternoon',
    (4,'Hello, my friend!'):'friend',
}


def mode_counts(conn):
    from .course_mysql import MySQLCourseConnection

    exists = (conn.has_table("deci_course_activity") if isinstance(conn, MySQLCourseConnection)
              else conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='deci_course_activity'").fetchone())
    if not exists:
        return {}
    rows=conn.execute("SELECT lesson_id,mode,count(*) FROM deci_course_activity WHERE state='local_preview' GROUP BY lesson_id,mode")
    counts={}
    for lid,mode,n in rows:
        counts.setdefault(lid,{})[mode]=n
    return counts


def load_round(conn, run_id):
    row=conn.execute('''SELECT r.*,l.lesson_no FROM deci_course_activity_run r JOIN deci_course_lesson l ON l.id=r.lesson_id
                        WHERE r.id=?''',(run_id,)).fetchone()
    require(row and row['created_at']+MAX_AGE>time.time(),'ROUND_NOT_FOUND','这局已过期，可以重新开始。',404)
    return row


def get_card(conn, state):
    return conn.execute('SELECT * FROM deci_course_activity WHERE id=?',(state['cards'][state['cursor']],)).fetchone()


def public_id(run_id,card,option):
    return sha256(f'{run_id}/{card}/{option}'.encode()).hexdigest()[:20]


def claw_bank(conn, lesson_id):
    rows=conn.execute("""SELECT a.id,l.lesson_no,a.face_json,a.answer_json
                         FROM deci_course_activity a JOIN deci_course_lesson l ON l.id=a.lesson_id
                         WHERE l.unit_id=(SELECT unit_id FROM deci_course_lesson WHERE id=?)
                           AND a.mode='phrase' AND a.state='local_preview'
                         ORDER BY l.lesson_no,a.ordinal,a.id""",(lesson_id,))
    cards,prizes,seen=[],[],set()
    def add_prize(source, no, word, clue):
        if not word or not clue or word in seen or len(prizes)>=8:
            return
        seen.add(word)
        cards.append(source)
        prizes.append(dict(word=word,clue=clue,lesson_no=no))
    for source,no,face,answer in rows:
        word=json.loads(answer).get('expected')
        add_prize(source,no,word,json.loads(face).get('clue'))
        if no==1 and word=='your name':
            # "My name" occurs in the name-introduction dialogue in Lesson 1.
            add_prize(source,no,'my name','我的名字')
    require(len(prizes)>=3,'COURSE_NOT_OPEN','当前 Unit 的词组暂时不够 3 个。',404)
    return cards,prizes


def claw_options(run_id, state):
    turn=state['cursor']
    prizes=state['prizes']
    indexes=[(turn+offset)%len(prizes) for offset in range(3)]
    if turn==1 and prizes[0]['word']=='your name' and prizes[1]['word']=='my name':
        indexes[-1]=0
    item_id=f'capsule-{turn+1}'
    Random(f'claw/{run_id}/{item_id}').shuffle(indexes)
    return {public_id(run_id,item_id,str(index)):index for index in indexes}


def claw_public(run_id, state):
    turn=state['cursor']
    prizes=state['prizes']
    result=dict(game=CLAW,misses=state['misses'],stash=prizes[:turn],item=None)
    if turn<len(prizes):
        prize=prizes[turn]
        result['item']=dict(id=f'capsule-{turn+1}',clue=prize['clue'],lesson_no=prize['lesson_no'],
                            options=[dict(id=token,label=prizes[index]['word'])
                                     for token,index in claw_options(run_id,state).items()])
    return result


def camera_bank(conn, lesson_id):
    rows=conn.execute("""SELECT a.id,l.lesson_no,a.face_json,a.answer_json
                         FROM deci_course_activity a JOIN deci_course_lesson l ON l.id=a.lesson_id
                         WHERE l.unit_id=(SELECT unit_id FROM deci_course_lesson WHERE id=?)
                           AND a.mode='sentence' AND a.state='local_preview'
                         ORDER BY l.lesson_no,a.ordinal,a.id""",(lesson_id,))
    cards,shots,seen=[],[],set()
    for source,no,face_json,answer_json in rows:
        face,answer=json.loads(face_json),json.loads(answer_json)
        sentence=answer.get('expected')
        scene=CAMERA_SCENES.get((no,sentence))
        chunks=answer.get('sequence')
        if not scene or scene in seen or not face.get('clue') or not chunks or ' '.join(chunks)!=sentence:
            continue
        foil=next((o['label'] for o in face.get('options',[]) if o['label'] not in chunks),None)
        seen.add(scene)
        cards.append(source)
        shots.append(dict(photo=dict(id=scene,lesson_no=no,clue=face['clue'],sentence=sentence),
                          chunks=chunks,tiles=[*chunks,*([foil] if foil and no!=1 else [])]))
    require(cards,'COURSE_NOT_OPEN','暂时没有可拍的教材句子。',404)
    return cards,shots


def camera_item_id(state):
    return f"shot-{state['cursor']+1}-{len(state['placed'])+1}"


def camera_tiles(run_id,state):
    turn=state['cursor']
    labels=state['shots'][turn]['tiles']
    indices=list(range(len(labels)))
    Random(f'camera/{run_id}/{turn}').shuffle(indices)
    if indices==list(range(len(labels))) and len(labels)>1:
        indices=indices[1:]+indices[:1]
    return {public_id(run_id,f'shot-{turn+1}',str(i)):labels[i] for i in indices}


def camera_public(run_id,state):
    shots,turn=state['shots'],state['cursor']
    result=dict(game=CAMERA,album=[entry['photo'] for entry in shots[:turn]],item=None)
    if turn<len(shots):
        shot=shots[turn]
        tiles=camera_tiles(run_id,state)
        result['item']=dict(id=camera_item_id(state),clue=shot['photo']['clue'],lesson_no=shot['photo']['lesson_no'],
                            slots=len(shot['chunks']),placed=state['placed'],hint=state['hint'],
                            options=[dict(id=token,label=label) for token,label in tiles.items()])
    return result


def public_round(conn, row, state):
    require(state.get('game')!='phrase-theatre','ROUND_NOT_FOUND','旧版练习已下线。',404)
    total=len(state['cards'])
    complete=state['cursor']>=total
    result=dict(id=row['id'],mode=row['mode'],lesson_no=row['lesson_no'],total=total,done=state['cursor'],complete=complete,
                correct=state['correct'] if row['mode']!='speak' else None,last=state['last'],heard=state['heard'])
    if state.get('game')==CLAW:
        return {**result,**claw_public(row['id'],state)}
    if state.get('game')==CAMERA:
        return {**result,**camera_public(row['id'],state)}
    if state.get('game')==fireworks.FIREWORKS:
        return {**result,**fireworks.public(row['id'],state)}
    if state.get('game')==detective.DETECTIVE:
        return {**result,**detective.public(row['id'],state)}
    if state.get('game')==relay.RELAY:
        return {**result,**relay.public(state)}
    if state.get('game')==action_blocks.BLOCKS:
        return {**result,**action_blocks.public(row['id'],state)}
    if state.get('game')==comic.COMIC:
        return {**result,**comic.public(row['id'],state)}
    if state.get('game') in playground.MODES:
        return {**result,**playground.public(row['id'],state)}
    if state.get('game')==COURIER:
        result.update(game=COURIER,misdeliveries=state['misdeliveries'],first_try=state['first_try'])
    elif state.get('game')==RADIO:
        result.update(game=RADIO,reviewed_takes=len(state['auditions']))
    if state.get('game') in (MINE,MINE_RECALL):
        baked=state['cards'][:state['cursor']]
        words={}
        if baked:
            marks=','.join('?' for _ in baked)
            words={card['id']:json.loads(card['answer_json'])['accepted'][0] for card in conn.execute(
                f'SELECT id,answer_json FROM deci_course_activity WHERE id IN ({marks})', baked)}
        result.update(game=state['game'],repairs=state['repairs'],first_try=state['first_try'],baked_words=[words[card] for card in baked])
    if not complete:
        card=get_card(conn,state)
        face=json.loads(card['face_json'])
        if 'options' in face:
            for opt in face['options']:
                opt['id']=public_id(row['id'],card['id'],opt['id'])
            Random(row['id']+card['id']).shuffle(face['options'])
        result['item']=dict(id=card['id'].rsplit('/',1)[-1],**face,audio_url=media_url(card['asset_id']),
                            audio_origin='synthetic_demo' if card['asset_id'] else None)
        if state.get('game')==MINE_RECALL:
            result['item']['answer_length']=len(json.loads(card['answer_json'])['accepted'][0])
        if state.get('game')==MINE:
            word,tiles=mine_tiles(row['id'],card)
            result['item'].update(slots=len(word),tiles=tiles,confirmed=state['confirmed'] or [None]*len(word))
    else:
        result['item']=None
    return result


@preview.post('/practice/rounds')
def open_activity():
    data=body_fields(('lesson_no','mode','start_key'),('game',))
    mode=data['mode']
    require(mode in MODES and string_key(data['start_key']))
    game=data.get('game')
    require(game is None or isinstance(game,str))
    require(game is None or playground.MODES.get(game)==mode or (game in (COURIER,fireworks.FIREWORKS) and mode=='listen') or (game in (MINE,MINE_RECALL,detective.DETECTIVE) and mode=='spell')
            or (game in (RADIO,relay.RELAY) and mode=='speak') or (game in (CLAW,action_blocks.BLOCKS) and mode=='phrase')
            or (game in (CAMERA,comic.COMIC) and mode=='sentence'))
    no=lesson_number(data['lesson_no'])
    if game in playground.MODES:
        require(no==1,'COURSE_NOT_OPEN','请从学习工具内的游戏入口开始。',404)
    if game in (MINE,MINE_RECALL):
        require(no==1,'COURSE_NOT_OPEN','单词饼干屋目前只开放 Unit 1 第 1 课。',404)
    if game==CLAW:
        require(no==1,'COURSE_NOT_OPEN','词组抓抓乐目前只开放 Unit 1。',404)
    if game==CAMERA:
        require(no==1,'COURSE_NOT_OPEN','句子魔法相机目前只开放 Unit 1。',404)
    if game==fireworks.FIREWORKS:
        require(no==1,'COURSE_NOT_OPEN','声音烟花目前只开放 Unit 1。',404)
    if game==detective.DETECTIVE:
        require(no==1,'COURSE_NOT_OPEN','字母侦探目前只开放 Unit 1。',404)
    if game==relay.RELAY:
        require(no==1,'COURSE_NOT_OPEN','对话接力目前只开放 Unit 1。',404)
    if game==action_blocks.BLOCKS:
        require(no==action_blocks.ANCHOR_LESSON,'COURSE_NOT_OPEN','请从动作积木入口开始。',404)
    if game==comic.COMIC:
        require(no==1,'COURSE_NOT_OPEN','漫画配台词目前只开放 Unit 1。',404)
    with database(write=True) as conn:
        lesson=lesson_row(conn,no)
        if game not in playground.MODES:
            require(mode in mode_counts(conn).get(lesson['id'],{}),'COURSE_NOT_OPEN','本课此训练暂未开放。',404)
        conn.execute('DELETE FROM deci_course_activity_run WHERE created_at<=?',(int(time.time())-MAX_AGE,))
        old=conn.execute('SELECT id FROM deci_course_activity_run WHERE start_key=?',(data['start_key'],)).fetchone()
        if old:
            row=load_round(conn,old['id'])
            state=json.loads(row['state_json'])
            require(row['lesson_id']==lesson['id'] and row['mode']==mode and state.get('game')==game,
                    'KEY_REUSED','此开局编号已用于其他训练。',409)
            return jsonify(public_round(conn,row,state))
        cards=[r['id'] for r in conn.execute('SELECT id FROM deci_course_activity WHERE lesson_id=? AND mode=? AND state=? ORDER BY ordinal',
                                            (lesson['id'],mode,'local_preview'))]
        identifier=token_urlsafe(24)
        state=dict(cards=cards,cursor=0,correct=0,last=None,heard=False)
        if game in playground.MODES:
            state.update(playground.build(conn,lesson['id'],identifier,game))
        elif game==COURIER:
            state.update(game=COURIER,misdeliveries=0,parcel_attempts=0,first_try=0)
        elif game==RADIO:
            state.update(game=RADIO,auditions={})
        elif game==CLAW:
            sources,prizes=claw_bank(conn,lesson['id'])
            state.update(game=CLAW,cards=sources,prizes=prizes,misses=0)
        elif game==CAMERA:
            sources,shots=camera_bank(conn,lesson['id'])
            state.update(game=CAMERA,cards=sources,shots=shots,placed=[],hint=None)
        elif game==fireworks.FIREWORKS:
            sources,pairs=fireworks.build_show(conn,lesson['id'],identifier)
            state.update(game=fireworks.FIREWORKS,cards=sources,pairs=pairs,lit=[],misses=0)
        elif game==detective.DETECTIVE:
            sources,cases=detective.build_cases(conn,lesson['id'])
            state.update(game=detective.DETECTIVE,cards=sources,cases=cases,marked=False,hint=False)
        elif game==relay.RELAY:
            sources,dialogs=relay.build_dialogue(conn,lesson['id'])
            state.update(game=relay.RELAY,cards=sources,dialogs=dialogs,auditions={})
        elif game==action_blocks.BLOCKS:
            sources,blocks=action_blocks.build_set(conn,lesson['id'])
            state.update(game=action_blocks.BLOCKS,cards=sources,blocks=blocks)
        elif game==comic.COMIC:
            sources,panels=comic.build_panels(conn,lesson['id'])
            state.update(game=comic.COMIC,cards=sources,panels=panels,subtitles=False)
        elif game in (MINE,MINE_RECALL):
            eligible={}
            for card in conn.execute('SELECT id,answer_json FROM deci_course_activity WHERE lesson_id=? AND mode=? AND state=?',
                                     (lesson['id'],mode,'local_preview')):
                accepted=json.loads(card['answer_json']).get('accepted',[])
                if len(accepted)==1 and accepted[0] in MINE_WORDS:
                    require(accepted[0] not in eligible,'COURSE_NOT_OPEN','饼干屋的题卡暂未准备好。',404)
                    eligible[accepted[0]]=card['id']
            require(set(eligible)==set(MINE_WORDS),'COURSE_NOT_OPEN','饼干屋的题卡暂未准备好。',404)
            state.update(game=game,cards=[eligible[word] for word in MINE_WORDS],repairs=0,first_try=0,attempts=0,confirmed=[])
        row=dict(id=identifier,start_key=data['start_key'],
                 lesson_id=lesson['id'],mode=mode,state_json=encoded(state),created_at=int(time.time()))
        add(conn,'course_activity_run',**row)
        return jsonify(public_round(conn,dict(row,lesson_no=no),state))


@preview.get('/practice/rounds/<identifier>')
def get_activity(identifier):
    with database() as conn:
        row=load_round(conn,identifier)
        return jsonify(public_round(conn,row,json.loads(row['state_json'])))


@preview.get('/practice/rounds/<identifier>/audio/<ticket>')
def scout_audio(identifier,ticket):
    with database() as conn:
        state=json.loads(load_round(conn,identifier)['state_json'])
        require(state.get('game')==playground.SCOUT and state['cursor']<len(state['cards']),status=404)
        asset=playground.scout_tickets(identifier,state).get(ticket)
        require(asset,status=404)
    response=media(asset.rsplit('/',1)[-1])
    response.cache_control.private=True
    return response


def normal(text):
    return ' '.join(unicodedata.normalize('NFKC',text).casefold().replace('’',"'").strip().split()).rstrip('.')


def mine_tiles(run_id,card):
    word=json.loads(card['answer_json'])['accepted'][0]
    tiles=[{'id':public_id(run_id,card['id'],f'rail{i}'),'letter':ch} for i,ch in enumerate(word+MINE_WORDS[word])]
    Random('mine/'+run_id+'/'+card['id']).shuffle(tiles)
    return word,tiles


def mine_attempt(row,card,state,action,value):
    if state['game']==MINE:
        require(action=='lay')
        word,tiles=mine_tiles(row['id'],card)
        letters={tile['id']:tile['letter'] for tile in tiles}
        require(isinstance(value,list) and len(value)==len(word) and all(isinstance(x,str) and x in letters for x in value))
        require(len(set(value))==len(value))
        require(all(tile is None or tile==value[i] for i,tile in enumerate(state['confirmed'])),
                'STALE_CARDS','已经印对的字母不用改，请补上空格。',409)
        repaired=[tile if letters[tile]==word[i] else None for i,tile in enumerate(value)]
        correct=all(repaired)
        state['confirmed']=[] if correct else repaired
    else:
        require(action=='recall')
        correct,_=judge(row,card,value)
    if correct:
        state['first_try']+=int(state['attempts']==0)
        state['attempts']=0
        state['correct']+=1
    else:
        state['attempts']+=1
        state['repairs']+=1
    state['last']={'verdict':'correct' if correct else 'incorrect'}
    return correct


def judge(row, card, payload):
    mode=row['mode']
    key=json.loads(card['answer_json'])
    face=json.loads(card['face_json'])
    if mode=='spell':
        require(isinstance(payload,str) and 0<len(payload.strip())<=100)
        return normal(payload) in {normal(item) for item in key['accepted']},' / '.join(key['accepted'])
    options={public_id(row['id'],card['id'],x['id']):x for x in face['options']}
    if mode in ('listen','phrase'):
        require(isinstance(payload,str) and payload in options)
        return options[payload]['id']==key['choice'],key['expected']
    require(isinstance(payload,list) and len(payload)==face['slots'] and all(isinstance(x,str) and x in options for x in payload))
    require(len(set(payload))==len(payload))
    return [options[x]['label'] for x in payload]==key['sequence'],key['expected']


def radio_take(state, action, value):
    """Acknowledge on-device self-review, never audio data or a pronunciation score."""
    require(action in ('audition','checked') and type(value) is dict and set(value)=={'clip_id','duration_ms'})
    clip,duration=value['clip_id'],value['duration_ms']
    require(string_key(clip) and type(duration) is int and 500<=duration<=15000)
    auditions=state['auditions']
    if action=='audition':
        auditions.pop(clip,None)
        auditions[clip]=duration
        if len(auditions)>8:
            del auditions[next(iter(auditions))]
        return False
    require(auditions.get(clip)==duration,'CLIP_NOT_REVIEWED','先完整回听想保留的那次录音。',409)
    state['auditions']={}
    state['last']={'verdict':'completed','expected':None}
    return True


def claw_attempt(row,state,action,value):
    require(action=='grab' and isinstance(value,str))
    valid=claw_options(row['id'],state)
    require(value in valid)
    index=valid[value]
    correct=index==state['cursor']
    state['last']=dict(verdict='caught' if correct else 'miss',option_id=value,**state['prizes'][index])
    if correct:
        state['correct']+=1
    else:
        state['misses']+=1
    return correct


def camera_attempt(row,state,action,value):
    shot=state['shots'][state['cursor']]
    placed=state['placed']
    expected=shot['chunks'][len(placed)]
    tiles=camera_tiles(row['id'],state)
    if action=='focus':
        require(value is None)
        state['hint']=next(token for token,label in tiles.items() if label==expected and all(tile['id']!=token for tile in placed))
        state['last']={'verdict':'hint'}
        return False
    require(action=='place' and isinstance(value,str) and value in tiles)
    require(all(tile['id']!=value for tile in placed))
    if tiles[value]!=expected:
        state['last']={'verdict':'miss','option_id':value}
        return False
    placed.append({'id':value,'label':tiles[value]})
    state['hint']=None
    if len(placed)!=len(shot['chunks']):
        state['last']={'verdict':'placed'}
        return False
    state['correct']+=1
    state['placed']=[]
    state['last']={'verdict':'captured','photo_id':shot['photo']['id']}
    return True


@preview.post('/practice/rounds/<identifier>/actions')
def act_activity(identifier):
    data=body_fields(('request_key','item_id','action','value'))
    require(string_key(data['request_key']) and data['action'] in ('heard','answer','checked','deliver','lay','recall','audition','grab',
                                                                  'place','focus','ignite','trace','inspect','repair','snap',
                                                                  'caption','subtitles',*playground.ACTIONS))
    fingerprint=digest(encoded([data['item_id'],data['action'],data['value']]).encode())
    with database(write=True) as conn:
        row=load_round(conn,identifier)
        old=conn.execute('SELECT input_hash,response_json FROM deci_course_activity_action WHERE run_id=? AND request_key=?',
                         (identifier,data['request_key'])).fetchone()
        if old:
            require(old[0]==fingerprint,'KEY_REUSED','此编号已用于另一项操作。',409)
            return jsonify(json.loads(old[1]))
        state=json.loads(row['state_json'])
        require(state.get('game')!='phrase-theatre','ROUND_NOT_FOUND','旧版练习已下线。',404)
        require(state['cursor']<len(state['cards']),'ROUND_COMPLETE','这局已完成。',409)
        require(conn.execute('SELECT count(*) FROM deci_course_activity_action WHERE run_id=?',(identifier,)).fetchone()[0]<120,
                'ROUND_LIMIT','这局已达到操作上限。',409)
        claw=state.get('game')==CLAW
        camera=state.get('game')==CAMERA
        sounds=state.get('game')==fireworks.FIREWORKS
        letters=state.get('game')==detective.DETECTIVE
        relay_turn=state.get('game')==relay.RELAY
        blocks=state.get('game')==action_blocks.BLOCKS
        strip=state.get('game')==comic.COMIC
        playground_turn=state.get('game') in playground.MODES
        card=None if claw or camera or sounds or letters or blocks or strip or playground_turn else get_card(conn,state)
        if playground_turn:
            expected_id=playground.item_id(state)
        elif strip:
            expected_id=comic.item_id(state)
        elif blocks:
            expected_id=action_blocks.item_id(state)
        elif relay_turn:
            expected_id=relay.item_id(state)
        elif letters:
            expected_id=detective.item_id(state)
        elif sounds:
            expected_id=fireworks.item_id(state)
        elif camera:
            expected_id=camera_item_id(state)
        else:
            expected_id=f"capsule-{state['cursor']+1}" if claw else card['id'].rsplit('/',1)[-1]
        require(data['item_id']==expected_id,'STALE_CARDS','题目已变化，请刷新本局。',409)
        action,mode,value=data['action'],row['mode'],data['value']
        courier=state.get('game')==COURIER
        if playground_turn:
            if playground.act(state,action,value):
                state['cursor']+=1
                state['heard']=False
        elif action=='heard':
            if sounds:
                fireworks.acknowledge(state,value)
            else:
                require(mode in ('listen','speak') and card['asset_id'] and value is None)
                state['heard']=True
        else:
            if mode in ('listen','speak'):
                require(state['heard'],'AUDIO_NOT_PLAYED','请先听完示范音频。',409)
            advance=True
            if courier:
                require(action=='deliver')
                correct,_=judge(row,card,value)
                if correct:
                    state['correct']+=1
                    state['first_try']+=int(state['parcel_attempts']==0)
                    state['parcel_attempts']=0
                else:
                    state['misdeliveries']+=1
                    state['parcel_attempts']+=1
                    advance=False
                # A missed delivery doesn't reveal the key or discard a training word.
                state['last']={'verdict':'correct' if correct else 'incorrect'}
            elif state.get('game') in (MINE,MINE_RECALL):
                advance=mine_attempt(row,card,state,action,value)
            elif state.get('game')==RADIO or relay_turn:
                advance=radio_take(state,action,value)
                if relay_turn and advance:
                    relay.close(state)
            elif claw:
                advance=claw_attempt(row,state,action,value)
            elif camera:
                advance=camera_attempt(row,state,action,value)
            elif blocks:
                advance=action_blocks.snap(row['id'],state,action,value)
            elif strip:
                advance=comic.match(row['id'],state,action,value)
            elif sounds:
                advance=fireworks.ignite(row['id'],state,action,value)
            elif letters:
                advance=detective.investigate(row['id'],state,action,value)
            elif mode=='speak':
                require(action=='checked' and type(value) is int and 500<=value<=15000)
                state['last']={'verdict':'completed','expected':None}
            else:
                require(action=='answer')
                correct,text=judge(row,card,value)
                state['correct']+=int(correct)
                state['last']={'verdict':'correct' if correct else 'incorrect','expected':text}
            if advance:
                state['cursor']+=1
                state['heard']=False
        response=public_round(conn,row,state)
        conn.execute('UPDATE deci_course_activity_run SET state_json=? WHERE id=?',(encoded(state),identifier))
        add(conn,'course_activity_action',run_id=identifier,request_key=data['request_key'],input_hash=fingerprint,response_json=encoded(response))
        return jsonify(response)
