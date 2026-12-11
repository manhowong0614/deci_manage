"""Letter detection and repair over reviewed Unit 1 spelling cards."""

import json
from random import Random

from .course_lab import digest, require

DETECTIVE='letter-detective'
# Each independently authored typo changes one position, never a valid form for the word.
CASES=(
    ('name',1,'e','ou'),
    ('what',0,'v','hm'),
    ('from',3,'n','st'),
    ('morning',4,'u','ao'),
    ('friend',2,'e','ao'),
)


def build_cases(conn,lesson_id):
    rows=conn.execute("""SELECT a.id,a.face_json,a.answer_json,l.lesson_no
                         FROM deci_course_activity a JOIN deci_course_lesson l ON l.id=a.lesson_id
                         WHERE l.unit_id=(SELECT unit_id FROM deci_course_lesson WHERE id=?)
                           AND a.mode='spell' AND a.state='local_preview'
                         ORDER BY l.lesson_no,a.ordinal,a.id""",(lesson_id,))
    source,known={},set()
    for row in rows:
        words=json.loads(row['answer_json']).get('accepted',[])
        known.update(word.casefold() for word in words)
        clue=json.loads(row['face_json']).get('clue')
        if len(words)==1 and clue:
            source.setdefault(words[0],dict(id=row['id'],zh=clue,lesson_no=row['lesson_no']))
    cases=[]
    for word,index,typo,distractors in CASES:
        if word not in source:
            continue
        broken=word[:index]+typo+word[index+1:]
        if broken in known:
            continue
        cases.append(dict(**source[word],word=word,broken=broken,index=index,distractors=distractors))
    require(cases,'COURSE_NOT_OPEN','词库里暂时没有可调查的拼写。',404)
    return [case['id'] for case in cases],cases


def item_id(state):
    return f"case-{state['cursor']+1}-"+('repair' if state['marked'] else 'scan')


def choices(run_id,state,case):
    turn=state['cursor']
    letters=[case['word'][case['index']],*case['distractors']]
    Random(f'detective/{run_id}/{turn}').shuffle(letters)
    return {digest(f'{run_id}/detective/{turn}/{letter}'.encode())[:20]:letter for letter in letters}


def summary(case):
    return {field:case[field] for field in ('word','broken','zh','index','lesson_no')}


def public(run_id,state):
    turn=state['cursor']
    cases=state['cases']
    result=dict(game=DETECTIVE,item=None,casebook=[summary(case) for case in cases[:turn]])
    if turn<len(cases):
        case=cases[turn]
        options=[dict(id=token,letter=letter) for token,letter in choices(run_id,state,case).items()] if state['marked'] else []
        result['item']=dict(id=item_id(state),clue=case['zh'],letters=list(case['broken']),
                            marked=case['index'] if state['marked'] else None,
                            hint=case['index'] if state['hint'] else None,options=options)
    return result


def investigate(run_id,state,action,value):
    case=state['cases'][state['cursor']]
    suspect=case['index']
    if not state['marked']:
        if action=='trace':
            require(value is None)
            state['hint']=True
            state['last']=dict(verdict='hint')
            return False
        require(action=='inspect' and type(value) is int and 0<=value<len(case['broken']))
        state['marked']=value==suspect
        state['hint']=False if state['marked'] else state['hint']
        state['last']=dict(verdict='found' if state['marked'] else 'miss',index=value)
        return False
    require(action=='repair' and isinstance(value,str))
    options=choices(run_id,state,case)
    require(value in options)
    if options[value]!=case['word'][suspect]:
        state['last']=dict(verdict='bad_repair',option_id=value)
        return False
    state['correct']+=1
    state['marked']=False
    state['hint']=False
    state['last']=dict(verdict='closed',case=summary(case))
    return True
