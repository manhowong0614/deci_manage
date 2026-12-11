"""Five separate mechanics on the local textbook practice-round storage."""
import json
import re
from random import Random

from .course_fireworks import audible_bank
from .course_lab import digest, media_url, require, string_key

SCOUT='sound-scout'
VAULT='word-vault'
REPORT='picture-reporter'
HIGHLIGHT='phrase-spotlight'
CANVAS='sentence-canvas'
MODES={SCOUT:'listen',VAULT:'spell',REPORT:'speak',HIGHLIGHT:'phrase',CANVAS:'sentence'}
ACTIONS=('scout','unlock','initial','draft','compare','seal','spot','paint')

REPORTS={
    10:('It’s a big cat.','动物角','🐈','这只猫有什么特点？','它是一只大猫。'),
    19:('I see a bee.','小花园','🐝','说说你看见了什么。','我看见一只蜜蜂。'),
    22:('I see a rainbow.','雨后天空','🌈','说说你看见了什么。','我看见一道彩虹。'),
}
PHRASE_LESSONS=(6,10,11,15,17,20,22,28)
# Each pair of controls represents two independent pieces of meaning in the printed sentence.
PAINTINGS={
    5:('I have six classes today.','课程板',('画什么',(('class','课程','📘'),('ball','篮球','🏀'),('bag','书包','🎒')),'class'),
       ('选数量',(('4','4',''),('6','6',''),('8','8','')),'6')),
    7:('There are twelve basketballs.','体育馆',('画什么',(('football','足球','⚽'),('ball','篮球','🏀'),('tennis','网球','🎾')),'ball'),
       ('选数量',(('10','10',''),('12','12',''),('15','15','')),'12')),
    8:('There are fifteen pandas in my family.','动物之家',('画什么',(('bear','熊','🐻'),('panda','熊猫','🐼'),('rabbit','兔子','🐇')),'panda'),
       ('选数量',(('12','12',''),('13','13',''),('15','15','')),'15')),
    10:('It’s a big cat.','公园',('画什么',(('dog','狗','🐕'),('cat','猫','🐈'),('rabbit','兔子','🐇')),'cat'),
        ('选大小',(('small','小',''),('big','大','')),'big')),
    13:('It’s an old rabbit.','动物花园',('画什么',(('bird','鸟','🐦'),('rabbit','兔子','🐇'),('dog','狗','🐕')),'rabbit'),
        ('选年龄',(('young','年幼',''),('old','年老','')),'old')),
}
def course_rows(conn,lesson_id,mode,whole=True):
    scope=('u.edition_id=(SELECT au.edition_id FROM deci_course_lesson al '
           'JOIN deci_course_unit au ON au.id=al.unit_id WHERE al.id=?)') if whole else 'l.id=?'
    return conn.execute(f"""SELECT a.id,a.asset_id,a.face_json,a.answer_json,l.lesson_no,
                                   media.oss_key,media.byte_length,media.mime,media.kind
                            FROM deci_course_activity a JOIN deci_course_lesson l ON l.id=a.lesson_id
                            JOIN deci_course_unit u ON u.id=l.unit_id
                            LEFT JOIN deci_content_asset media ON media.id=a.asset_id
                            WHERE {scope} AND a.mode=? AND a.state='local_preview'
                            ORDER BY l.lesson_no,a.ordinal,a.id""",(lesson_id,mode))


def decoded(row):
    return json.loads(row['face_json']),json.loads(row['answer_json'])


def choices(group):
    label,options,_=group
    return dict(label=label,options=[dict(id=id_,label=tag,icon=icon) for id_,tag,icon in options])


def build(conn,lesson_id,run_id,game):
    cards,items=[],[]
    if game==SCOUT:
        bank=list({entry['clip_hash']:entry for entry in audible_bank(conn,lesson_id)}.values())
        rng=Random(f'{game}/{run_id}')
        rng.shuffle(bank)
        for offset in range(0,min(8,len(bank)-len(bank)%2),2):
            pair=bank[offset:offset+2]
            odd=rng.randrange(3)
            cards.append(pair[0]['source'])
            items.append(dict(odd=odd,clips=[pair[int(i==odd)]['asset'] for i in range(3)],repeat=pair[0]['en'],
                              different=pair[1]['en'],gloss=pair[1]['zh']))
    else:
        if game==HIGHLIGHT:
            phrases={r['lesson_no']:decoded(r) for r in course_rows(conn,lesson_id,'phrase')}
        seen=set()
        for row in course_rows(conn,lesson_id,'sentence' if game==HIGHLIGHT else MODES[game],whole=game!=VAULT):
            no=row['lesson_no']
            face,key=decoded(row)
            if game==VAULT:
                word=next(iter(key.get('accepted',[])),None)
                if len(key.get('accepted',[]))!=1 or not re.fullmatch(r'[a-z]{3,12}',word or '') or not face.get('clue') or word in seen:
                    continue
                item=dict(word=word,clue=face['clue'],slots=len(word))
                seen.add(word)
            elif game==REPORT:
                prompt=REPORTS.get(no)
                if (not prompt or face.get('text')!=prompt[0] or not row['oss_key'] or not row['byte_length']
                        or row['kind']!='audio' or not (row['mime'] or '').startswith('audio/')):
                    continue
                line,scene,icon,clue,meaning=prompt
                item=dict(scene=scene,icon=icon,clue=clue,line=line,meaning=meaning,audio=media_url(row['asset_id']))
            elif game==HIGHLIGHT:
                if no not in PHRASE_LESSONS or no not in phrases:
                    continue
                phrase_face,phrase_key=phrases[no]
                label,phrase=phrase_face.get('clue'),phrase_key.get('expected')
                line=key.get('expected')
                if not label or not phrase or not line:
                    continue
                tokens=line.split()
                plain=[token.strip('.,!?').casefold() for token in tokens]
                target=phrase.casefold().split()
                offsets=[i for i in range(len(plain)-len(target)+1) if plain[i:i+len(target)]==target]
                if len(offsets)!=1 or len(target)<2:
                    continue
                item=dict(line=line,tokens=tokens,clue=label,meaning=face.get('clue'),phrase=phrase,
                          span=[offsets[0],offsets[0]+len(target)-1])
            else:
                prompt=PAINTINGS.get(no)
                if not prompt or prompt[0]!=key.get('expected'):
                    continue
                line,scene,subject,detail=prompt
                item=dict(line=line,scene=scene,meaning=face.get('clue'),groups=[choices(subject),choices(detail)],
                          target=[subject[2],detail[2]])
            if game!=VAULT:
                if no in seen:
                    continue
                seen.add(no)
            cards.append(row['id'])
            items.append(dict(**item,lesson_no=no))
    require(len(items)>=3,'COURSE_NOT_OPEN','这一玩法还没有足够的教材素材。',404)
    return dict(game=game,cards=cards,play_items=items,review=[],audible=[],initial=False,record=None,compared=False)


def item_id(state):
    return f"{state['game']}-{state['cursor']+1}"


def scout_tickets(run_id,state):
    card=state['play_items'][state['cursor']]
    return {digest(f'{run_id}/{item_id(state)}/{i}'.encode())[:24]:asset for i,asset in enumerate(card['clips'])}


def public(run_id,state):
    game,turn=state['game'],state['cursor']
    result=dict(game=game,item=None,review=state['review'])
    if turn>=len(state['cards']):
        return result
    card=state['play_items'][turn]
    keys={SCOUT:(),VAULT:('clue','slots'),REPORT:('scene','icon','clue'),
          HIGHLIGHT:('tokens','clue'),CANVAS:('line','scene','groups')}[game]
    item=dict(id=item_id(state),**{k:card[k] for k in keys})
    if game==SCOUT:
        item.update(played=state['audible'],audio_origin='synthetic_demo',
                    clips=[f'/deci/v1/course-preview/practice/rounds/{run_id}/audio/{ticket}' for ticket in scout_tickets(run_id,state)])
    if game==VAULT and state['initial']:
        item['initial']=card['word'][0]
    if game==REPORT and state['record']:
        item.update(take=state['record']['clip_id'],audio_url=card['audio'],audio_origin='synthetic_demo',
                    line=card['line'],meaning=card['meaning'],model_heard=state['heard'],compared=state['compared'])
    if game==HIGHLIGHT:
        item['tokens']=[dict(id=i,label=label) for i,label in enumerate(card['tokens'])]
    result['item']=item
    return result


def take(value):
    require(type(value) is dict and set(value)=={'clip_id','duration_ms'} and string_key(value['clip_id'])
            and type(value['duration_ms']) is int and 500<=value['duration_ms']<=12000)
    return value


def act(state,action,value):
    game=state['game']
    card=state['play_items'][state['cursor']]
    if game==SCOUT:
        require(action in ('heard','scout') and type(value) is int and 0<=value<=2)
        if action=='heard':
            state['audible']=sorted(set([*state['audible'],value]))
            state['last']=None
            return False
        require(len(state['audible'])==3,'AUDIO_NOT_PLAYED','先完整听过三个声音。',409)
        passed=value==card['odd']
        summary=dict(line=card['different'],meaning=f"不同的是 {('A','B','C')[value]} · {card['gloss']}（另外两个是 {card['repeat']}）")
    elif game==VAULT:
        if action=='initial':
            require(value is None)
            state['initial']=True
            state['last']=None
            return False
        require(action=='unlock' and isinstance(value,str) and re.fullmatch(r'[a-zA-Z]{1,12}',value))
        passed=value.lower()==card['word']
        summary=dict(line=card['word'],meaning=card['clue'])
    elif game==REPORT:
        require(action in ('draft','heard','compare','seal'))
        value=take(value)
        if action=='draft':
            state.update(record=value,heard=False,compared=False,last=None)
            return False
        require(state['record']==value,'CLIP_NOT_REVIEWED','请重新录制这次播报。',409)
        if action=='heard':
            state['heard']=True
            return False
        require(state['heard'],'AUDIO_NOT_PLAYED','请完整听完参考播报。',409)
        if action=='compare':
            state['compared']=True
            return False
        require(state['compared'],'CLIP_NOT_REVIEWED','请完整回听自己的播报。',409)
        passed=True
        summary=dict(line=card['line'],meaning=card['meaning'])
    elif game==HIGHLIGHT:
        require(action=='spot' and type(value) is list and len(value)==2
                and all(type(i) is int for i in value) and 0<=value[0]<=value[1]<len(card['tokens']))
        passed=value==card['span']
        summary=dict(line=card['line'],meaning=f"{card['phrase']} · {card['clue']}")
    else:
        require(action=='paint' and type(value) is list and len(value)==len(card['groups'])
                and all(isinstance(v,str) and v in {o['id'] for o in g['options']} for v,g in zip(value,card['groups'])))
        passed=value==card['target']
        subject,detail=(next(o for o in g['options'] if o['id']==v) for v,g in zip(value,card['groups']))
        summary=dict(line=card['line'],meaning=card['meaning'],art=value,
                     picture=dict(icon=subject['icon'],count=int(detail['id']) if detail['id'].isdigit() else 1,
                                  size=detail['id'] if detail['id'] in ('small','big') else '',label=detail['label']))
    state['last']=dict(verdict='done' if passed else 'miss',**(summary if passed else {}))
    if passed:
        if game!=REPORT:
            state['correct']+=1
        state['review'].append(dict(**summary,lesson_no=card.get('lesson_no')))
        state.update(audible=[],initial=False,record=None,compared=False)
    return passed
