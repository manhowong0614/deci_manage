"""Situation-to-sentence matching using the released Unit 1 sentence cards."""

import json
from random import Random

from .course_lab import digest, require

COMIC='comic-dialogue'
PANELS={
    (1,'What’s your name?'):dict(scene='gate',title='校门口遇见新同学',prop='校门口',partner='新同学',
        task='小得还不知道对方的名字，想开口问一问。',response='My name is Mia.',response_zh='我的名字是米娅。'),
    (2,'He’s from Canada.'):dict(scene='map',title='班上的旅行分享',prop='🍁 Canada',partner='新同学',
        task='小得要告诉大家，这位同学来自加拿大。',response='Nice to meet you!',response_zh='大家说「很高兴认识你！」'),
    (3,'Good afternoon, Mr Li.'):dict(scene='hall',title='午后的走廊',prop='14:00',partner='李老师',
        task='下午，小得遇到了李老师，想向老师问好。',response='Good afternoon!',response_zh='下午好！'),
    (4,'Hello, my friend!'):dict(scene='books',title='和好朋友一起读书',prop='📚 图书角',partner='好朋友',
        task='小得认出了自己的好朋友，想和朋友打招呼。',response='Hi! Let’s read together.',response_zh='你好！我们一起读吧。'),
}


def build_panels(conn,lesson_id):
    rows=conn.execute("""SELECT a.id,a.face_json,a.answer_json,l.lesson_no
                         FROM deci_course_activity a JOIN deci_course_lesson l ON l.id=a.lesson_id
                         WHERE l.unit_id=(SELECT unit_id FROM deci_course_lesson WHERE id=?)
                           AND a.mode='sentence' AND a.state='local_preview'
                         ORDER BY l.lesson_no,a.ordinal,a.id""",(lesson_id,))
    cards,panels,seen=[],[],set()
    for row in rows:
        sentence=json.loads(row['answer_json']).get('expected')
        zh=json.loads(row['face_json']).get('clue')
        panel=PANELS.get((row['lesson_no'],sentence))
        if not panel or not zh or sentence in seen:
            continue
        seen.add(sentence)
        cards.append(row['id'])
        panels.append(dict(**panel,lesson_no=row['lesson_no'],sentence=sentence,zh=zh))
    require(len(panels)>=3,'COURSE_NOT_OPEN','还没有足够的教材台词。',404)
    return cards,panels


def item_id(state):
    return f"comic-{state['cursor']+1}"


def choices(run_id,state):
    current=state['cursor']
    rng=Random(f'comic/{run_id}/{current}')
    distractors=[i for i in range(len(state['panels'])) if i!=current]
    labels=[current,*rng.sample(distractors,2)]
    rng.shuffle(labels)
    return {digest(f'{run_id}/{item_id(state)}/{i}'.encode())[:20]:i for i in labels}


def public(run_id,state):
    turn=state['cursor']
    panels=state['panels']
    result=dict(game=COMIC,item=None,album=panels[:turn])
    if turn<len(panels):
        panel=panels[turn]
        options=[]
        for token,index in choices(run_id,state).items():
            option=dict(id=token,label=panels[index]['sentence'])
            if state['subtitles']:
                option['zh']=panels[index]['zh']
            options.append(option)
        result['item']=dict(id=item_id(state),subtitles=state['subtitles'],options=options,
                            **{k:panel[k] for k in ('lesson_no','scene','title','prop','partner','task')})
    return result


def match(run_id,state,action,value):
    if action=='subtitles':
        require(value is None)
        state['subtitles']=True
        state['last']=dict(verdict='subtitles')
        return False
    require(action=='caption' and isinstance(value,str))
    options=choices(run_id,state)
    require(value in options)
    index=options[value]
    if index!=state['cursor']:
        state['last']=dict(verdict='miss',option_id=value,chosen_zh=state['panels'][index]['zh'])
        return False
    state['correct']+=1
    state['subtitles']=False
    state['last']=dict(verdict='matched',panel=state['panels'][index])
    return True
