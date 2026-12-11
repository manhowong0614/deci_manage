"""Complete a fixed verb phrase to play a movement tied to the textbook phrase."""

import json
from random import Random

from .course_lab import digest, require

BLOCKS='action-blocks'
ANCHOR_LESSON=6
# Order follows the textbook. The slot may precede or follow the supplied chunk.
SCENES={
    (6,'sit down'):dict(scene='sit',anchor='sit',side='right',answer='down',decoys=['up','here']),
    (15,'play the piano'):dict(scene='piano',anchor='play',side='right',answer='the piano',decoys=['a game','with a ball']),
    (16,'jump rope'):dict(scene='rope',anchor='jump',side='right',answer='rope',decoys=['high','up']),
    (17,'sweep the floor'):dict(scene='sweep',anchor='the floor',side='left',answer='sweep',decoys=['look at','stand on']),
    (20,'mix red and yellow'):dict(scene='mix',anchor='mix',side='right',answer='red and yellow',decoys=['blue and yellow','red and blue']),
}


def build_set(conn,lesson_id):
    rows=conn.execute("""SELECT a.id,a.face_json,a.answer_json,l.lesson_no
                         FROM deci_course_activity a JOIN deci_course_lesson l ON l.id=a.lesson_id
                         JOIN deci_course_unit u ON u.id=l.unit_id
                         WHERE u.edition_id=(SELECT au.edition_id FROM deci_course_lesson al
                                             JOIN deci_course_unit au ON au.id=al.unit_id WHERE al.id=?)
                           AND a.mode='phrase' AND a.state='local_preview'
                         ORDER BY l.lesson_no,a.ordinal,a.id""",(lesson_id,))
    cards,blocks,seen=[],[],set()
    for row in rows:
        phrase=json.loads(row['answer_json']).get('expected')
        clue=json.loads(row['face_json']).get('clue')
        activity=SCENES.get((row['lesson_no'],phrase))
        if not activity or not clue or phrase in seen:
            continue
        seen.add(phrase)
        cards.append(row['id'])
        blocks.append(dict(**activity,phrase=phrase,clue=clue,lesson_no=row['lesson_no']))
    require(blocks,'COURSE_NOT_OPEN','教材里暂时没有可用的动作词组。',404)
    return cards,blocks


def item_id(state):
    return f"action-block-{state['cursor']+1}"


def choices(run_id,state,block):
    labels=[block['answer'],*block['decoys']]
    Random(f'blocks/{run_id}/{state["cursor"]}').shuffle(labels)
    return {digest(f'{run_id}/{item_id(state)}/{label}'.encode())[:20]:label for label in labels}


def summary(block):
    return {field:block[field] for field in ('scene','phrase','clue','lesson_no')}


def public(run_id,state):
    turn=state['cursor']
    blocks=state['blocks']
    result=dict(game=BLOCKS,item=None,program=[summary(block) for block in blocks[:turn]])
    if turn<len(blocks):
        block=blocks[turn]
        result['item']=dict(id=item_id(state),clue=block['clue'],anchor=block['anchor'],side=block['side'],
                            lesson_no=block['lesson_no'],
                            options=[dict(id=token,label=label) for token,label in choices(run_id,state,block).items()])
    return result


def snap(run_id,state,action,value):
    require(action=='snap' and isinstance(value,str))
    block=state['blocks'][state['cursor']]
    tokens=choices(run_id,state,block)
    require(value in tokens)
    if tokens[value]!=block['answer']:
        state['last']=dict(verdict='miss',option_id=value)
        return False
    state['correct']+=1
    state['last']=dict(verdict='acted',act=summary(block))
    return True
