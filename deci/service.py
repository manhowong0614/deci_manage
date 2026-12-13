"""Discovery notebook, story shop and personalised spelling prescriptions."""
import re

from . import store as s
from .accounts import DAY, day, money, record_word
from .api import api, endpoint
from .catalog import STORIES, WORDS
from .exchange import next_exchange, public_goods
from .learning_activity import stamp_event
from .rounds import load, options, public, shuffled


@endpoint('POST','/rounds/{round_id}/discovery')
def discover(body,round_id):
    r = load(round_id)
    m = r.get('mystery')
    s.check(r['status']=='settled' and m,'WRONG_STATE',409)
    evidence = set(body['evidence_ids'])
    s.check(body['choice_id'] in [c['id'] for c in r['choices']] and evidence<={c['id'] for c in m['clues']})
    correct = body['choice_id']==r['solution'] and evidence==set(m['required_evidence'])
    ch = r['chapter']
    if correct and not s.get('note',ch):
        transfer = m['transfer']
        choices = options(transfer['choices'])
        s.put('note',ch,dict(chapter=ch,round_id=round_id,version=r['version'],explanation=m['explanation'],
                             evidence=sorted(evidence),done=False,due_at=s.now()+DAY,
                             transfer=dict(id=s.uid(),kind='transfer',prompt=transfer['prompt'],choices=shuffled(choices)),
                             solution=choices[transfer['correct']]['id']))
    s.log_event('discovery_attempted',round_id=round_id,correct=correct,choice_id=body['choice_id'],
                evidence=sorted(evidence))
    return dict(round=public(r),saved_note=correct,correct=correct,
                feedback=m['explanation'] if correct else '再读两条线索，核对结论和支持它的证据。')


@endpoint('GET','/notebook')
def notebook():
    items = []
    for note in sorted(s.records('note'),key=lambda n:n['chapter']):
        item = {k:note[k] for k in ('chapter','version','explanation','due_at','done')}
        if not item['done'] and item['due_at']<=s.now():
            item['transfer'] = note['transfer']
        items.append(item)
    return dict(items=items)


@endpoint('POST','/notebook/{chapter}/transfer')
def transfer(body,chapter):
    note = s.get('note',chapter)
    s.check(note,'NOT_FOUND',404)
    s.check(not note['done'],'WRONG_STATE',409)
    s.check(note['due_at']<=s.now(),'NOT_DUE',409,due_at=note['due_at'])
    s.check(body['choice_id'] in [c['id'] for c in note['transfer']['choices']])
    correct = body['choice_id']==note['solution']
    note.setdefault('first_correct',correct)
    note['done'] = correct
    if not correct:
        note['due_at'] = s.now()+DAY
    s.put('note',chapter,note)
    s.log_event('transfer_attempted',chapter=chapter,correct=correct)
    return dict(correct=correct,done=correct,due_at=note['due_at'],
                feedback=note['explanation'] if correct else '回看发现卡，明天再试一个新情境。')


def product(id):
    s.check(id in STORIES,'NOT_FOUND',404)
    return STORIES[id]


@endpoint('GET','/shop')
def shop():
    profile = s.profile()
    badge = profile.get('badge')
    items = []
    for id,p in STORIES.items():
        owned = s.get('story',id)
        items.append(dict(id=id,title=p['title'],price=p['price'],owned=bool(owned),
                          solved=bool(owned and owned['solved']),equipped=badge==id))
    goods, refresh_day = public_goods()
    return dict(items=items,exchange=goods,refresh_day=refresh_day,suggested=next_exchange(profile['balance']))


@endpoint('POST','/shop/{id}/redeem')
def redeem(body,id):
    price = product(id)['price']
    p = s.profile()
    debit = 0
    if not s.get('story',id):
        debit = price
        money(p,-price,'story/'+id)
        s.put('story',id,dict(solved=False,at=s.now()))
        s.log_event('story_redeemed',product=id,price=debit)
        s.save_profile(p)
    return dict(owned=True,debit=debit,balance_after=p['balance'])


@endpoint('GET','/shop/{id}/story')
def story(id):
    entry = product(id)
    s.check(s.get('story',id),'STORY_LOCKED',403)
    return dict(passage=entry['passage'],question=entry['question'],
                choices=[dict(id=str(i),label=label) for i,label in enumerate(entry['choices'])])


@endpoint('POST','/shop/{id}/answer')
def story_answer(body,id):
    question = story(id)
    s.check(body['choice_id'] in [c['id'] for c in question['choices']])
    correct = body['choice_id']==str(STORIES[id]['key'])
    p = s.profile()
    if correct:
        owned = s.get('story',id)
        if not owned['solved']:
            s.log_event('story_solved',product=id)
        owned['solved'] = True
        s.put('story',id,owned)
        p['badge'] = id
        s.save_profile(p)
    return dict(correct=correct,equipped=p.get('badge')==id,feedback='已佩戴故事徽章' if correct else '再读一次故事。')


def clinic_words():
    stage = s.profile()['stage'] or 'primary'
    glossary = {(w['en'],w['zh']):w for w in WORDS.values() if w['sense_id'].startswith(stage+'-')}
    candidates = sorted((w for w in s.records('word') if w['misses']),
                        key=lambda w:(not w['wrong'],-w['misses'],w['en'],w['sense_id']))
    words = {}
    for row in candidates:
        reviewed = glossary.get((row['en'],row['zh']))
        if reviewed and row['en'] not in words:
            words[row['en']] = dict(reviewed,sense_id=row['sense_id'])
        if len(words)==5:
            break
    return list(words.values())


def offer_id(words):
    return 'plan-'+s.digest(sorted(w['sense_id'] for w in words))[:32]


@endpoint('GET','/clinic/preview')
def clinic_preview():
    words = clinic_words()
    if len(words)<3:
        return dict(offer=None)
    key = offer_id(words)
    return dict(offer=dict(plan_id=key,words=[w['en'] for w in words],price=12,owned=bool(s.get('plan',key))))


@endpoint('POST','/clinic/{plan_id}/redeem')
def clinic_redeem(body,plan_id):
    p = s.profile()
    debit = 0
    if not s.get('plan',plan_id):
        words = clinic_words()
        s.check(len(words)>=3 and plan_id==offer_id(words),'OFFER_CHANGED',409)
        debit = 12
        money(p,-debit,'clinic/'+plan_id)
        items = []
        for w in words:
            sentence = ' '.join(w['chunks'])
            items.append(dict(item_id=s.uid(),word=w,sentence=sentence,
                              cloze=re.sub(r'\b'+re.escape(w['en'])+r'\b','____',sentence,flags=re.I),
                              translation=w['translation']))
        s.put('plan',plan_id,dict(items=items,at=s.now()))
        s.save_profile(p)
    return dict(plan_id=plan_id,debit=debit,balance=p['balance'])


def plan(plan_id):
    value = s.get('plan',plan_id)
    s.check(value,'NOT_FOUND',404)
    return value


@endpoint('GET','/clinic/{plan_id}')
def clinic_read(plan_id):
    return dict(plan_id=plan_id,items=[dict(item_id=i['item_id'],cloze=i['cloze'],translation=i['translation'],
                                         answer_length=len(i['word']['en'].strip())) for i in plan(plan_id)['items']])


@endpoint('POST','/clinic/{plan_id}/attempts')
def clinic_submit(body,plan_id):
    items = plan(plan_id)['items']
    answers = {a['item_id']:a['input'].strip().casefold() for a in body['answers']}
    s.check(len(body['answers'])==len(items) and set(answers)=={i['item_id'] for i in items})
    feedback = []
    correct = 0
    for i in items:
        word = i['word']
        ok = answers[i['item_id']]==word['en'].casefold()
        correct += ok
        record_word(word,ok)
        feedback.append(dict(item_id=i['item_id'],answer=word['en'],sentence=i['sentence'],
                             translation=i['translation'],correct=ok))
    identifier, at = s.uid(), s.now()
    profile = s.profile()
    check_in = stamp_event(profile,'clinic',identifier,at,correct=correct,total=len(items),observed=len(items))
    if check_in:
        s.save_profile(profile)
    result = dict(correct=correct,total=len(items),feedback=feedback,check_in=check_in)
    s.put('clinic_result',identifier,dict(id=identifier,plan_id=plan_id,at=at,report=result))
    return result
