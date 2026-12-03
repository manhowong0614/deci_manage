"""Private, frozen challenge snapshots and their public projections."""
import random
import re

from flask import g, send_file
from . import store as s
from . import textbooks
from .dictionary import book_flash_batch, module_deck, word_recordings
from .accounts import DAY, active_id, day, member, money, record_word
from .api import ROOT, api, endpoint, identify
from .catalog import CHAPTERS, CONTENT, STAGES, WORDS, GLOBAL, chapter_access, growth, preview, published_word, rules
from .learning_activity import client_reward, stamp_event

rng = random.SystemRandom()
BOARD_MODES = ('clear','pair')


def shuffled(items):
    items = list(items)
    rng.shuffle(items)
    return items


def options(labels):
    return [dict(id=s.uid(),label=label) for label in labels]


def chapter_deck(body):
    chapter = body.get('chapter','')
    info, rule, base, pool, version = chapter_access(chapter)
    mode = body['mode']
    s.check(mode not in ('review','book'))
    s.check(not info['boss_required'] or mode=='gauntlet','BOSS_REQUIRED',403)
    mystery = base['mystery'] if mode!='flash' else None
    stage = base['stage']
    article = ' '.join(CHAPTERS[f'{stage}-{i+1}']['article'] for i in rule['pool']) if mode=='article' else None
    return dict(chapter=chapter, stage=stage, rule=rule, rule_version=version, mystery=mystery,
                boss=rule.get('boss',chapter.endswith('-4')), article=article, objective=[chapter,mode],
                words=rng.sample(pool,rule['count']))


def book_deck(body):
    p = s.profile()
    stage = p['stage'] or 'primary'
    book_id = body.get('book_id')
    s.check(body['mode']=='book' and book_id and p['books'].get(stage)==book_id,'BOOK_REQUIRED',403)
    official = textbooks.book(book_id)
    book = official or s.get('book',book_id,{},GLOBAL)
    s.check(book.get('stage')==stage,'BOOK_REQUIRED',403)
    unit = next((u for u in book['units'] if u['id']==body.get('unit_id')),None)
    group = body.get('group',0)
    s.check(unit is not None)
    if official:
        words = textbooks.group_words(book_id,unit['id'],group)
    else:
        words = [published_word(book_id,unit['id'],w)
                 for w in unit['words'][group*8:group*8+8]]
    s.check(words)
    return dict(words=shuffled(words),stage=stage,book_version=book['version'],
                objective=['book',book['id'],unit['id'],group])


def personal_deck(body):
    source = body['source']
    rows = s.records('word')
    s.check(body['mode']==('flash' if source=='saved' else 'review'))
    if source=='weak':
        member()
        rows = sorted((w for w in rows if w['misses']),key=lambda w:(-w['misses'],w['sense_id']))
    elif source=='wrong':
        waiting = [w['due'] for w in rows if w['wrong'] and w['due']>s.now()]
        rows = sorted((w for w in rows if w['wrong'] and w['due']<=s.now()),key=lambda w:(w['due'],-w['misses'],w['sense_id']))
        s.check(rows,'EMPTY_POOL',422,**({'due_at':min(waiting)} if waiting else {}))
    else:
        rows = shuffled(w for w in rows if w['saved'])
    s.check(rows,'EMPTY_POOL')
    return dict(stage=s.profile()['stage'] or 'primary',words=[w['word'] for w in rows[:8]])


def question(kind,word,deck,round_id):
    label = word['en']
    q = dict(id=s.uid(),kind=kind,prompt=label)
    item = dict(public=q,word=word)
    if kind in BOARD_MODES:
        item['cards'] = [dict(id=s.uid(),side=side,label=word[side]) for side in ('en','zh')]
    elif kind=='spell':
        length = max(1,len(label)//3)
        start = max(1,(len(label)-length)//2)
        item['letters'] = label[start:start+length]
        q.update(prompt=word['zh'],mask=label[:start]+'_'*length+label[start+length:],gloss=word['zh'])
    elif kind=='order':
        chunks = options(word['chunks'])
        item['orders'] = [[chunks[i]['id'] for i in order] for order in
                          [list(range(len(chunks))), *word.get('accepted_orders', [])]]
        q.update(prompt=word['translation'],chunks=shuffled(chunks))
    elif kind=='flash':
        q['flipped_gloss'] = word['zh']
    else:
        field = 'en' if kind in ('listen','context') else 'zh'
        if kind=='listen':
            q.update(prompt='听发音，选择单词',audio=f'/deci/v1/rounds/{round_id}/audio/{q["id"]}')
        if kind=='context':
            q.update(prompt=re.sub(r'\b'+re.escape(label)+r'\b','____',' '.join(word['chunks']),flags=re.I),
                     gloss=word['translation'])
        candidates = shuffled(deck['words']) + shuffled(w for w in WORDS.values()
                                                        if w['sense_id'].startswith(deck['stage']+'-'))
        labels = [word[field]]
        for candidate in candidates:
            if candidate['en']!=label and candidate[field] not in labels:
                labels.append(candidate[field])
            if len(labels)==4:
                break
        choices = options(labels)
        item['answer'] = choices[0]['id']
        q['choices'] = shuffled(choices)
    return item


def load(round_id):
    r = s.get('round',round_id)
    s.check(r,'NOT_FOUND',404)
    if r['status'] in ('active','ready') and r['expires_at']<=s.now():
        r['status'] = 'expired'
    return r


def batch(r):
    start = r['done']//4*4
    # Completed pairs can be in any order within the current batch.
    return r['items'][start:start+4]


def clues(r):
    if not r.get('mystery'):
        return []
    thresholds = [(r['total']+1)//2,r['total']]
    return [dict(id=c['id'],text=c['text'],sense_id=c['sense_id']) for c,n in zip(r['mystery']['clues'],thresholds) if r['done']>=n]


def public(r):
    result = {k:r[k] for k in ('id','status','revision','mode','version','done','total','expires_at','forecast',
                                'prediction_closed','hint_left')}
    result.update(source=r['source'], chapter=r.get('chapter'), rule_version=r.get('rule_version'),
                  book_version=r.get('book_version'), clues=clues(r))
    if 'dictionary_slug' in r:
        result.update({k:r[k] for k in ('dictionary_slug','module_id','module_title','pool_word_count','pool_completed_before') if k in r})
    if r.get('mystery'):
        result.update(mystery_prompt=r['mystery']['prompt'],hypotheses=r['choices'])
    if r.get('article'):
        result.update(article=r['article'],revealable_words=[{k:w[k] for k in ('sense_id','en','zh')}
                                                             for w in r['words']])
    if r['status']=='active':
        if r['mode'] in BOARD_MODES:
            result['board'] = sorted((dict(card,matched=item['completed']) for item in batch(r)
                                      for card in item['cards']),key=lambda c:c['id'])
        else:
            item = r['items'][r['done']]
            result['current'] = dict(item['public'])
            if result['current']['kind'] == 'flash':
                result['current']['sense_id'] = item['word']['sense_id']
    if 'reward' in r:
        result['reward'] = r['reward']
    return result


def save(r):
    r['revision'] += 1
    s.put('round',r['id'],r)
    return public(r)


def writable(round_id,body,status='active'):
    r = load(round_id)
    s.check(r['status']!='expired','ROUND_EXPIRED',410)
    s.check(r['status'] in status.split('|'),'WRONG_STATE',409)
    s.check(body['revision']==r['revision'],'STALE_REVISION',409,current_revision=r['revision'])
    return r


@endpoint('POST','/rounds')
def create(body):
    active = active_id()
    s.check(not active,'ACTIVE_ROUND',409,round_id=active)
    source = body['source']
    s.check('module_id' not in body or source == 'dictionary')
    if source == 'dictionary':
        profile = s.profile()
        slug = profile.get('dictionary_slug')
        s.check(slug and body.get('dictionary_slug')==slug, 'BOOK_REQUIRED', 403)
        if 'module_id' in body:
            s.check(body['mode'] in ('clear','pair','spell','flash'))
            deck = module_deck(slug, body['module_id'])
        else:
            s.check(body['mode']=='flash')
            deck = book_flash_batch(slug)
        deck['stage'] = profile['stage'] or 'primary'
    elif source == 'chapter':
        deck = chapter_deck(body)
    elif source == 'book':
        deck = book_deck(body)
    else:
        deck = personal_deck(body)
    rid = s.uid()
    mode = body['mode']
    cycle = ('listen','context','spell','order') if mode=='gauntlet' else (mode,)
    items = []
    for i,w in enumerate(deck['words']):
        item = question(cycle[i%len(cycle)],w,deck,rid)
        items.append(dict(item,independent=True,completed=False))
    r = dict(deck,id=rid,mode=mode,source=source,version=CONTENT['version'],revision=0,status='active',
             items=items,done=0,total=len(items),expires_at=s.now()+DAY,forecast=None,prediction_closed=False,
             hint_left=3 if mode=='pair' else 0,hinted=False)
    if r.get('mystery'):
        choices = options(r['mystery']['hypotheses'])
        r.update(solution=choices[r['mystery']['solution']]['id'],choices=shuffled(choices))
    s.put('round',rid,r)
    s.put('active','round',rid)
    s.log_event('round_started',round_id=rid,version=r['version'],source=source,mode=mode)
    return public(r)


@endpoint('GET','/rounds/active')
def active():
    rid = active_id()
    return public(load(rid)) if rid else None


@endpoint('GET','/rounds/{round_id}')
def read(round_id):
    return public(load(round_id))


@endpoint('GET','/rounds/{round_id}/preview')
def round_preview(round_id):
    r = load(round_id)
    result = preview(r['words'],r['total'],r.get('rule_version'))
    sources = {w['sense_id']: int(w['sense_id'].split('.')[1]) for w in r['words']
               if re.fullmatch(r'dictionary\.[0-9]+', w['sense_id'])}
    recordings = word_recordings(sources.values())
    for row in result['words']:
        if row['sense_id'] in sources:
            row['audio_url'] = recordings.get(sources[row['sense_id']]) or row['audio_url']
    return result


@api.get('/rounds/<round_id>/audio/<item_id>')
def audio(round_id,item_id):
    g.owner = identify(False)
    r = load(round_id)
    s.check(r['status']=='active','WRONG_STATE',409)
    item = r['items'][r['done']]
    s.check(item['public']['id']==item_id and item['public']['kind']=='listen','NOT_FOUND',404)
    return send_file(ROOT/'static'/item['word']['audio'],mimetype='audio/wav',download_name='question.wav')


@endpoint('POST','/rounds/{round_id}/prediction')
def prediction(body,round_id):
    r = writable(round_id,body)
    s.check(r.get('mystery') and not r['prediction_closed'],'WRONG_STATE',409)
    s.check(body['choice_id'] is None or body['choice_id'] in [c['id'] for c in r['choices']])
    r['forecast'] = body['choice_id']
    s.log_event('prediction_saved',round_id=round_id,choice_id=r['forecast'])
    return save(r)


@endpoint('POST','/rounds/{round_id}/hint')
def hint(body,round_id):
    r = writable(round_id,body)
    s.check(r['mode']=='pair' and r['hint_left']>0,'WRONG_STATE',409)
    item = rng.choice([i for i in batch(r) if not i['completed']])
    item['independent'] = False
    r.update(hint_left=r['hint_left']-1,hinted=True)
    s.log_event('hint_used',round_id=round_id,item_id=item['public']['id'])
    return dict(round=save(r),revealed_cards=[c['id'] for c in item['cards']])


def grade(r,body):
    if r['mode'] in BOARD_MODES:
        s.check(set(body)=={'revision','card_ids'})
        visible = {c['id']:(q,c['side']) for q in batch(r) if not q['completed'] for c in q['cards']}
        ids = body['card_ids']
        s.check(all(k in visible for k in ids))
        (item,side),(other,other_side) = [visible[k] for k in ids]
        s.check(side!=other_side)
        return item,item is other
    item = r['items'][r['done']]
    q = item['public']
    s.check(body.get('item_id')==q['id'])
    field = {'spell':'text','order':'ordered_ids','flash':'self_known'}.get(q['kind'],'choice_id')
    s.check(set(body)=={'revision','item_id',field})
    value = body[field]
    if field=='self_known':
        correct = value
    elif field=='text':
        correct = value.strip().casefold() in (item['word']['en'].casefold(),item['letters'].casefold())
    elif field=='ordered_ids':
        s.check(len(value)==len(q['chunks']) and set(value)=={c['id'] for c in q['chunks']})
        correct = value in item['orders']
    else:
        s.check(value in [v['id'] for v in q['choices']])
        correct = value==item['answer']
    return item,correct


@endpoint('POST','/rounds/{round_id}/answers')
def answer(body,round_id):
    r = writable(round_id,body)
    item,correct = grade(r,body)
    old_count = len(clues(r))
    r['prediction_closed'] = True
    if not correct:
        item['independent'] = False
    if correct or r['mode'] not in BOARD_MODES:
        item['completed'] = True
        r['done'] += 1
    w = item['word']
    record_word(w,correct,round_id if r['mode']=='review' else None, independent=item['independent'])
    s.log_event('answer_submitted',round_id=round_id,item_id=item['public']['id'],revision=r['revision'],
                correct=correct,independent=item['independent'],sense_id=w['sense_id'])
    for clue in clues(r)[old_count:]:
        s.log_event('clue_unlocked',round_id=round_id,clue_id=clue['id'])
    if r['done']==r['total']:
        r['status'] = 'ready'
    sentence = ' '.join(w.get('chunks', []))
    feedback = ' · '.join(x for x in (w['en'], w['zh'], sentence) if x)
    return dict(round=save(r),correct=correct,feedback=feedback,
                word={k:w[k] for k in ('sense_id','en','zh')})


@endpoint('POST','/rounds/{round_id}/abandon')
def abandon(body,round_id):
    r = writable(round_id,body,'active|ready')
    r['status'] = 'abandoned'
    return save(r)


@endpoint('POST','/rounds/{round_id}/settle')
def settle(body,round_id):
    existing = load(round_id)
    if existing['status']=='settled':
        return existing['reward']
    r = writable(round_id,body,'ready')
    n = sum(item['independent'] for item in r['items'])
    p = s.profile()
    settled_at = s.now()
    learning_day = day(settled_at)
    stars = xp = coins = 0
    boss_passed = False
    upcoming = None
    if r['source'] in ('chapter','book') and r['mode']!='flash':
        best = s.get('best',r['objective'],dict(xp=0,coins=0))
        target = dict(xp=0,coins=2*n)
        if r['source']=='chapter':
            target = next(t for t in reversed(r['rule']['tiers']) if t['min']<=n)
            stars = target['stars']
            passed = stars>=r['rule']['passStars']
            ch = r['chapter']
            progress = s.get('progress',ch,{})
            s.put('progress',ch,dict(passed=passed or progress.get('passed',False),
                                     best_stars=max(stars,progress.get('best_stars',0))))
            stage,index = ch.split('-')
            if (passed or progress.get('passed')) and f'{STAGES.index(stage)}-{index}' in rules()['chapters']:
                upcoming = f'{stage}-{int(index)+1}'
            boss_passed = r['boss'] and passed and r['mode']=='gauntlet'
        xp = max(0,target['xp']-best['xp'])
        coins = max(0,target['coins']-best['coins'])
        s.put('best',r['objective'],dict(xp=best['xp']+xp,coins=best['coins']+coins))
        if n and not s.get('first_win',learning_day):
            coins += 5
            s.put('first_win',learning_day,round_id)
    money(p,coins,'challenge')
    if coins:
        s.log_event('coin_granted',round_id=round_id,amount=coins)
    p['xp'] += xp
    source = 'review' if r['mode']=='review' else 'textbook'
    objective = r['mode']!='flash'
    check_in = stamp_event(p,source,round_id,settled_at,correct=n if objective else 0,
                           total=r['total'] if objective else 0, observed=r['total'],book_id=r.get('book_id'))
    s.save_profile(p)
    reward = dict(round_id=round_id,independent=n,total=r['total'],stars=stars,gain_xp=xp,growth=growth(p['xp']),
                  next_chapter=upcoming,boss_passed=boss_passed,hinted=r['hinted'],coin_delta=coins,
                  balance_after=p['balance'],rule_version=r.get('rule_version'))
    reward.update(check_in=check_in,wallet=client_reward(p,coins))
    if 'last_word_id' in r:
        s.put('dictionary_position',r['dictionary_slug'],
              dict(last_id=r['last_word_id'], completed=r['pool_completed_before']+r['total']))
    r.update(status='settled',reward=reward)
    save(r)
    s.put('history',round_id,dict(round_id=round_id,mode=r['mode'],correct=n,total=r['total'],
                                  hinted=r['hinted'],settled_at=settled_at,learning_source=source))
    s.log_event('round_settled',round_id=round_id,stars=stars)
    return reward
