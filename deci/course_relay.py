"""Unit 1 conversation prompts and authored replies for on-device speaking practice."""

import json

from .course_lab import media_url, require

RELAY='conversation-relay'
SCENES={
    (1,'What’s your name?'):dict(title='认识新伙伴',situation='小得想认识你，听听它问了什么。',
        opener_zh='你叫什么名字？',model='My name is ___.',tip='空格里可以说英文昵称，不用报真名。',
        response='Nice to meet you!',response_zh='很高兴认识你！'),
    (2,'He’s from Canada.'):dict(title='打个招呼',situation='小得正在介绍一位新朋友。听完后，和这位朋友打招呼。',
        opener_zh='他来自加拿大。',model='Hi! Nice to meet you.',tip='也可以先用一句 Hi! 开口。',
        response='Let’s play together!',response_zh='我们一起玩吧！'),
    (4,'Hello, my friend!'):dict(title='朋友见面',situation='小得看见了你，先跟你打招呼。',
        opener_zh='你好，我的朋友！',model='Hello! Good to see you.',tip='用自己的方式回一句问候。',
        response='Good to see you, too!',response_zh='我也很高兴见到你！'),
}


def build_dialogue(conn, lesson_id):
    rows=conn.execute("""SELECT a.id,a.asset_id,a.face_json,l.lesson_no
                         FROM deci_course_activity a JOIN deci_course_lesson l ON l.id=a.lesson_id
                         JOIN deci_content_asset audio ON audio.id=a.asset_id
                         WHERE l.unit_id=(SELECT unit_id FROM deci_course_lesson WHERE id=?)
                           AND a.mode='speak' AND a.state='local_preview'
                           AND audio.kind='audio' AND audio.mime LIKE 'audio/%'
                           AND audio.byte_length>0 AND audio.oss_key<>''
                         ORDER BY l.lesson_no,a.ordinal,a.id""",(lesson_id,))
    cards,dialogs,seen=[],[],set()
    for row in rows:
        line=json.loads(row['face_json']).get('text')
        scene=SCENES.get((row['lesson_no'],line))
        if not scene or row['lesson_no'] in seen:
            continue
        seen.add(row['lesson_no'])
        cards.append(row['id'])
        dialogs.append(dict(**scene,opener=line,lesson_no=row['lesson_no'],audio_url=media_url(row['asset_id'])))
    require(cards,'COURSE_NOT_OPEN','本单元还没有可用的对话音频。',404)
    return cards,dialogs


def item_id(state):
    return f"relay-{state['cursor']+1}"


def public(state):
    dialogs,turn=state['dialogs'],state['cursor']
    result=dict(game=RELAY,item=None,topics=[dialog['title'] for dialog in dialogs[:turn]])
    if turn<len(dialogs):
        live=dialogs[turn]
        result['item']=dict(id=item_id(state),audio_origin='synthetic_demo',
                            **{k:v for k,v in live.items() if k not in ('response','response_zh')})
    return result


def close(state):
    dialog=state['dialogs'][state['cursor']]
    state['last']=dict(verdict='relayed',title=dialog['title'],response=dialog['response'],response_zh=dialog['response_zh'])
