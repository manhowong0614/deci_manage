"""The guided vocabulary round. Typed practice remains a separate activity."""
from copy import deepcopy
from datetime import timedelta
import re


ROUND_KEY = ':round'
ROUND_SIZE = 8
SPACING = (1, 3, 7, 14, 30)


def cue_for(card):
    """Use only an existing example with one identifiable occurrence of the target."""
    if not card.spellings:
        return None
    variants = sorted({card.word, *card.spellings}, key=lambda item: (-len(item), item))
    terms = [re.escape(word).replace(r'\ ', r'\s+') for word in variants if word.strip()]
    if not terms:
        return None
    pattern = re.compile(r'(?<![\w’\'-])(?:'+'|'.join(terms)+r')(?![\w’\'-])', re.I)
    for sentence, _ in card.examples:
        matches = list(pattern.finditer(sentence))
        if len(matches) == 1:
            match, = matches
            return sentence[:match.start()], sentence[match.end():], match[0]
    return None


def next_cards(cards, states, day):
    dates = day.isoformat()
    due = [c for c in cards if (s := states.get(c.id, {})).get('phase') == 'done' and s['due'] <= dates]
    due.sort(key=lambda c: states[c.id]['due'])
    return [(c.id, 'recall' if c.spellings else 'learn') for c in due] + [
        (c.id, 'learn') for c in cards if c.id not in states]


def retry_cards(cards, states):
    round = states.get(ROUND_KEY,{})
    effort, results = round.get('effort',{}), round.get('results',{})
    return [card for card in cards if card.spellings and card.gloss and (
        states.get(card.id,{}).get('needs_practice',False) or results.get(card.id)=='practise'
        or (card.id not in results and effort.get(card.id,{}).get('assisted')))]


def load_round(cards, stored, day, *, restart=False):
    ids = {c.id for c in cards}
    states = deepcopy({key: value for key, value in stored.items() if key == ROUND_KEY or key in ids})
    round = states.get(ROUND_KEY, {})
    if any(word not in ids for word in round.get('ids', ())):
        # Imported words may be withdrawn between visits. Keep valid schedules.
        round.update(queue=[], ids=[], results={}, abandoned=True)
    if not round.get('queue') and (not round or restart or round.get('day') != day.isoformat() or round.get('abandoned')):
        available = next_cards(cards, states, day)[:ROUND_SIZE]
        if available:
            round = dict(day=day.isoformat(), revision=round.get('revision',0)+1,
                         ids=[i for i,_ in available], queue=available, results={}, effort={})
    if round:
        states[ROUND_KEY] = round
    for key in ids:
        # An unfinished word has no schedule and is represented only by the round.
        if key in states and states[key].get('phase') != 'done':
            del states[key]
    return states


def round_view(cards, states, day):
    round = states.get(ROUND_KEY, {})
    results = round.get('results', {})
    view = dict(revision=round.get('revision',0), complete=len(results), total=len(round.get('ids', ())))
    if queue := round.get('queue'):
        key, phase = queue[0]
        card = next(c for c in cards if c.id == key)
        info = round['effort'].get(key,{})
        view.update(id=key, phase=phase, gloss=card.gloss, pos=card.pos, typing=bool(card.spellings))
        if phase in ('learn','copy'):
            view.update(word=card.word, ipa=card.ipa, example=card.example if phase=='learn' else '',
                        translation=card.example_zh if phase=='learn' else '')
        if phase=='context':
            before, after, _ = cue_for(card)
            view.update(before=before, after=after)
        if info.get('hint') and phase in ('recall','context'):
            answer = cue_for(card)[2] if phase=='context' else card.word
            view['hint'] = (answer[:1] if len(answer)>2 else '') + ' ' + '·'*(len(answer)-(len(answer)>2))
    else:
        dates = [s['due'] for k,s in states.items() if k != ROUND_KEY and s.get('phase')=='done' and s['due']>day.isoformat()]
        view.update(phase='done', independent=list(results.values()).count('independent'),
                    practise=list(results.values()).count('practise'), reviewed=list(results.values()).count('seen'),
                    nextDue=min(dates,default=None), ready=bool(next_cards(cards,states,day)))
    return view


def act_on_round(cards, states, day, data, spelling):
    """Mutate only the current action. Return feedback, or None for stale/invalid moves."""
    round = states.get(ROUND_KEY,{})
    if type(data.get('revision')) is not int or data['revision'] != round.get('revision',0):
        return None
    action = data.get('action')
    queue = round.get('queue',[])
    if action=='next-round' and not queue and next_cards(cards,states,day):
        replaced = load_round(cards,states,day,restart=True)
        states.update(replaced)
        return {}
    if not queue or data.get('id') != queue[0][0]:
        return None
    key, phase = queue[0]
    card = next(c for c in cards if c.id == key)
    effort = round['effort'].setdefault(key,{})

    def advance():
        queue.pop(0)
        effort.pop('hint',None)

    def finish(outcome):
        previous = states.get(key,{})
        level = min(previous.get('level',-1)+1,len(SPACING)-1) if outcome=='independent' else 0
        states[key] = dict(phase='done',level=level,due=(day+timedelta(days=SPACING[level])).isoformat(),
                           needs_practice=outcome=='practise')
        round['results'][key] = outcome

    feedback = {}
    if phase=='learn' and action in ('study','quick'):
        advance()
        if not card.spellings:
            finish('seen')
        elif action=='study':
            queue.insert(0,(key,'copy'))
        else:
            queue.insert(min(2,len(queue)),(key,'recall'))
    elif phase in ('recall','context') and action=='hint':
        effort.update(assisted=True,hint=True)
    elif phase in ('recall','context') and action=='later':
        effort.update(assisted=True)
        advance()
        retry = effort.get('deferred',0)
        if retry:
            finish('practise')
        else:
            effort['deferred'] = 1
            queue.insert(min(2,len(queue)),(key,phase))
    elif phase in ('copy','recall','context') and action=='answer':
        answer = data.get('answer')
        if not isinstance(answer,str) or not answer.strip() or len(answer)>300:
            return None
        expected = (card.word,) if phase=='copy' else (card.spellings if phase=='recall' else (cue_for(card)[2], *card.spellings))
        typed = spelling(answer)
        targets = [spelling(word) for word in expected]
        if typed not in targets:
            if phase!='copy':
                effort['assisted'] = True
            def first_difference(target):
                return next((i for i,(a,b) in enumerate(zip(typed,target),1) if a != b),
                            min(len(typed),len(target))+1)
            feedback['wrongAt'] = max(map(first_difference,targets))
        else:
            advance()
            if phase=='copy':
                queue.insert(min(2,len(queue)),(key,'recall'))
            elif phase=='recall' and cue_for(card):
                queue.insert(min(2,len(queue)),(key,'context'))
            else:
                finish('practise' if effort.get('assisted') else 'independent')
            feedback['correct'] = True
    else:
        return None
    round['revision'] += 1
    return feedback
