"""Two-clip listening sequences made from the local course's audible vocabulary."""

import json
from random import Random
import re
import unicodedata

from .course_lab import digest, media_url, require

FIREWORKS='sound-fireworks'
MAX_PAIRS=4


def phonetic_key(word):
    return unicodedata.normalize('NFKC',word).casefold().strip()


def gloss_keys(word):
    no_notes=re.sub(r'（[^）]*）|\([^)]*\)','',word)
    return {part.strip() for part in re.split(r'[，,、；;/。]',no_notes) if part.strip()}


def audible_bank(conn, lesson_id):
    rows=conn.execute("""SELECT a.id AS source,a.asset_id,a.face_json,a.answer_json,media.sha256 AS clip_hash
                         FROM deci_course_activity a JOIN deci_course_lesson l ON l.id=a.lesson_id
                         JOIN deci_content_asset media ON media.id=a.asset_id
                         WHERE l.unit_id=(SELECT unit_id FROM deci_course_lesson WHERE id=?)
                           AND a.mode='listen' AND a.state='local_preview'
                           AND media.kind='audio' AND media.mime LIKE 'audio/%'
                           AND media.byte_length>0 AND media.oss_key<>''
                         ORDER BY l.lesson_no,a.ordinal,a.id""",(lesson_id,))
    bank,english,meaning,assets=[],set(),set(),set()
    for row in rows:
        face,answer=json.loads(row['face_json']),json.loads(row['answer_json'])
        word,sep,_=str(answer.get('expected','')).partition(' · ')
        label=next((o['label'].strip() for o in face.get('options',[]) if o['id']==answer.get('choice')),None)
        zh=gloss_keys(label) if label else set()
        en=phonetic_key(word)
        if not sep or not en or not zh or en in english or zh & meaning or row['asset_id'] in assets:
            continue
        english.add(en)
        meaning.update(zh)
        assets.add(row['asset_id'])
        bank.append(dict(en=word.strip(),zh=label,asset=row['asset_id'],source=row['source'],clip_hash=row['clip_hash']))
    return bank


def build_show(conn, lesson_id, run_id):
    bank=audible_bank(conn,lesson_id)
    require(len(bank)>=3,'COURSE_NOT_OPEN','本单元还没有足够的听力素材。',404)
    rng=Random(f'{FIREWORKS}/{run_id}')
    rng.shuffle(bank)
    pairs=[]
    for start in range(0,min(len(bank)//2,MAX_PAIRS)*2,2):
        first,second=bank[start:start+2]
        foil=rng.choice(bank[:start]+bank[start+2:])
        pairs.append([first,second,foil])
    return [pair[0]['source'] for pair in pairs],pairs


def item_id(state):
    return f"burst-{state['cursor']+1}-{len(state['lit'])+1}"


def options(run_id,state):
    turn=state['cursor']
    order=[0,1,2]
    Random(f'{FIREWORKS}-choices/{run_id}/{turn}').shuffle(order)
    return {digest(f'{run_id}/burst/{turn}/{idx}'.encode())[:20]:idx for idx in order}


def public(run_id,state):
    pairs,turn=state['pairs'],state['cursor']
    result=dict(game=FIREWORKS,item=None,review=[summary(pair) for pair in pairs[:turn]],misses=state['misses'])
    if turn<len(pairs):
        pair=pairs[turn]
        result['item']=dict(id=item_id(state),audio_urls=[media_url(entry['asset']) for entry in pair[:2]],
                            audio_origin='synthetic_demo',lit=state['lit'],
                            options=[dict(id=token,label=pair[idx]['zh']) for token,idx in options(run_id,state).items()])
    return result


def summary(pair):
    return [dict(en=entry['en'],zh=entry['zh']) for entry in pair[:2]]


def acknowledge(state, value):
    require(value is None)
    state['heard']=True


def ignite(run_id,state,action,value):
    require(action=='ignite' and isinstance(value,str))
    choices=options(run_id,state)
    require(value in choices and value not in {entry['id'] for entry in state['lit']})
    idx=choices[value]
    if idx!=len(state['lit']):
        state['misses']+=1
        state['last']=dict(verdict='miss',option_id=value)
        return False
    pair=state['pairs'][state['cursor']]
    state['lit'].append(dict(id=value,label=pair[idx]['zh']))
    if len(state['lit'])==1:
        state['last']=dict(verdict='first_lit')
        return False
    state['last']=dict(verdict='burst',words=summary(pair))
    state['correct']+=1
    state['lit']=[]
    return True
