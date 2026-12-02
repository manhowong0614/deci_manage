"""Presentation and grading rules for writing practice, separate from mastery."""
import re


WRITING_MODES = {
    'zh-en': ('中译英', 'Chinese to English'),
    'en-zh': ('英译中', 'English to Chinese'),
    'dictation': ('听写', 'Dictation'),
}
WRITING_FORMATS = {
    'word': ('单词', 'Words'),
    'parts': ('分格填句', 'Word by word'),
    'sentence': ('整句', 'Whole sentences'),
}
WRITING_ROUTES = {
    f'writing-{mode}-{layout}/': f'?mode=writing&exercise={mode}&format={layout}'
    for mode in WRITING_MODES for layout in WRITING_FORMATS
}


def part_widths(answer, chinese):
    if chinese:
        # Chinese translations need not have the same word boundaries as the example.
        clauses = [s for s in re.split(r'[，。！？、；：,.!?;:]+',answer) if s.strip()]
        return [8]*max(2,min(4,len(clauses)))
    return [max(3,min(15,len(word))) for word in answer.split()]


def current_card(cards, states):
    return next((card for card in cards if states.get(card.id,{}).get('phase')!='done'),None)


def writing_view(cards, states, mode, layout):
    chinese = mode=='en-zh'
    completed = [states[c.id] for c in cards if states.get(c.id,{}).get('phase')=='done']
    view = dict(total=len(cards), complete=len(completed),
                checked=sum(s.get('outcome') in ('matched','self') for s in completed),
                again=sum(s.get('outcome')=='again' for s in completed))
    if not (card := current_card(cards,states)):
        return dict(view, phase='done')
    state = states.get(card.id,{})
    view.update(id=card.id, phase=state.get('phase','answer'))
    answer = card.gloss if chinese else card.word
    if layout=='parts':
        widths = part_widths(answer,chinese)
        # Prefer full-sentence entry for unusually long source lines.
        view['widths'] = widths if len(widths)<=22 else []
    if mode=='dictation':
        view['audio'] = card.word
    else:
        view['prompt'] = card.word if chinese else card.gloss
    if view['phase']=='compare':
        view.update(reference=answer, response=state.get('response',''))
    return view


def english_form(value, spelling, sentence):
    word = spelling(value)
    if sentence:
        word = re.sub(r'\s+([.,?!:;])',r'\1',word).rstrip('.!?')
    return word


def writing_action(cards, states, mode, layout, data, spelling):
    card = current_card(cards,states)
    action = data.get('action')
    if action=='restart' and card is None and cards:
        states.clear()
        return {}
    if not card or card.id != data.get('id'):
        return None
    state = dict(states.get(card.id,{}))
    phase = state.get('phase','answer')
    chinese = mode=='en-zh'
    if action in ('check','reference') and phase=='answer':
        response = data.get('answer','')
        if not isinstance(response,str) or len(response)>800 or (action=='check' and not response.strip()):
            return None
        response = response.strip()
        if action=='reference' or chinese:
            states[card.id] = dict(state, phase='compare', response=response, assisted=action=='reference')
            return {}
        sentence = layout!='word'
        candidates = {english_form(x,spelling,sentence) for x in card.spellings}
        if english_form(response,spelling,sentence) in candidates:
            states[card.id] = dict(phase='done',outcome='again' if state.get('assisted') else 'matched')
            return {'correct':True}
        return {'mismatch':True}
    if action=='edit' and phase=='compare':
        states[card.id] = dict(phase='answer',assisted=True)
        return {'restore':state.get('response','')}
    if action in ('accept','again') and phase=='compare':
        # Recognize a learner's own judgment separately from exact spelling matches.
        own_translation = action=='accept' and mode!='dictation' and state.get('response')
        states[card.id] = dict(phase='done',outcome='self' if own_translation else 'again')
        return {}
    return None
