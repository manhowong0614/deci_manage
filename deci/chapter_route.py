"""Ordered textbook checkpoints. Only the reviewed pilot is enabled."""

from collections import defaultdict

from . import store as s
BOOK = 'pep-2019-hs-en-compulsory-1'
KIND = 'chapter_route'
PILOT = {
    'welcome': (54, (('初识校园', 18), ('校园里的交流', 36), ('认识学习伙伴', 54))),
    'u1': (55, (('社团招新', 14), ('高中适应', 39), ('给朋友提建议', 55))),
}
PRACTICE_SIZE = 8
CHECK_SIZE = 5
PRACTICE_GAMES = ('H01', 'H02', 'R01', 'W01', 'W04')
CHECK_GAMES = ('W04', 'W01')


def stages(content):
    if not content or content['book_id'] != BOOK:
        return ()
    spec = PILOT.get(content['unit_id'])
    words = content['words']
    if not spec or len(words) != spec[0]:
        return ()
    if content['unit_id'] == 'u1' and tuple(words[i]['headword'].lower() for i in (0, 14, 39)) != (
        'teenage', 'challenge', 'adventure'
    ):
        return ()
    result, start = [], 0
    for index, (title, end) in enumerate(spec[1], 1):
        result.append((index, title, words[start:end]))
        start = end
    return result


def key(content):
    return [content['book_id'], content['unit_id']]


def state(content):
    return s.get(KIND, key(content), {})


def variant(form):
    return [form['game'], form['variant_key']]


def forms_for(word, game, *, check=False):
    valid = [form for form in word['forms'] if form['game'] == game and form.get('available', True)
             and not form.get('mastery_only') and not form['face'].get('cold')]
    if check:
        # Challenge answers must be deterministically scored without giving hints.
        required = {'W01': ('hard',), 'W04': ('normal', 'hard')}[game]
        valid = [f for f in valid if f['difficulty'] in required]
    order = ('normal', 'hard', 'easy') if check else ('easy', 'normal', 'hard')
    return sorted(valid, key=lambda form: order.index(form['difficulty']))


def pick(words, game, *, check=False, stamped=None, last_check=None):
    from .challenge_progress import board_pool
    pairs = {}
    for word in words:
        wid = word['id']
        for form in forms_for(word, game, check=check):
            if check and (variant(form) in (stamped or {}).get(wid, ()) or variant(form) == (last_check or {}).get(wid)):
                continue
            pairs[wid] = form
            break
    return list((board_pool(pairs) if game == 'R01' else pairs).items())


def plan(content, legacy_progress):
    """The same authoritative plan drives preview and launch; no student-supplied pool."""
    sections = stages(content)
    if not sections:
        return None, []
    data = state(content)
    current = next((n for n, _, _ in sections if not data.get(str(n), {}).get('passed')), None)
    if legacy_progress['clear']:
        current = None
    summaries = []
    for index, title, words in sections:
        item = data.get(str(index), {})
        passed = bool(legacy_progress['clear'] or item.get('passed'))
        summaries.append(dict(index=index, title=title, total=len(words),
                              practiced=len(words) if passed else sum(w['id'] in item.get('seen', {}) for w in words),
                              status='passed' if passed else 'current' if current == index else 'locked'))
    route = dict(stages=summaries, total=len(sections), passed=sum(r['status']=='passed' for r in summaries), next=None)
    if current is None:
        return route, []
    _, title, words = sections[current - 1]
    record = data.get(str(current), {})
    seen = record.get('seen', {})
    fresh = [w for w in words if w['id'] not in seen]
    remedial = set(record.get('remedial', ()))
    phase = 'practice' if fresh else 'review' if remedial else 'challenge'
    desired = fresh if fresh else [w for w in words if w['id'] in remedial] if remedial else words
    groups = []
    if phase == 'challenge':
        needed = min(CHECK_SIZE, len(words))
        # After a failed check, rotate words and avoid replaying its identical forms.
        attempts = record.get('attempts', 0)
        shift = attempts * needed % len(desired)
        desired = desired[shift:] + desired[:shift]
        for game in CHECK_GAMES:
            pairs = pick(desired, game, check=True, stamped=seen, last_check=record.get('last_check'))
            if len(pairs) >= needed:
                groups.append((game, pairs[:needed]))
        if groups:
            groups = groups[attempts % len(groups):] + groups[:attempts % len(groups)]
    else:
        preferred = PRACTICE_GAMES if phase == 'practice' else ('R01','W04','W01','H01','H02')
        last = record.get('recent_game')
        # Keep contiguous, uncovered material first. Sparse audio cannot grab a later unit page.
        window = desired[:PRACTICE_SIZE]
        for game in preferred:
            pairs = pick(window, game)
            if game == 'R01' and len(pairs) == 1 and not groups:
                first_wid = window[0]['id']
                if pairs[0][0] == first_wid:
                    desired_ids = {x['id'] for x in desired}
                    anchor = [w for w in words if w['id'] not in desired_ids]
                    paired = pick([window[0], *anchor], game)
                    if len(paired) >= 2:
                        pairs = paired[:2]
            if len(pairs) >= (2 if game == 'R01' else 1):
                groups.append((game, pairs))
        if groups:
            first_id = window[0]['id']
            groups.sort(key=lambda row: (row[0] not in ('H01','H02') or phase != 'practice',
                        row[1][0][0] != first_id, row[0] == last,
                        -len(row[1]), preferred.index(row[0])))
    next_ = dict(index=current, title=title, phase=phase, available=bool(groups))
    if groups:
        game, pairs = groups[0]
        next_.update(game=game, count=len(pairs))
        if phase == 'challenge':
            next_['correct_required'] = (4 * len(pairs) + 4) // 5
    else:
        pairs = []
    route['next'] = next_
    return route, pairs


def settle(content, round_):
    """Update route only for a settled, server-selected map round."""
    if not round_.get('route_step') or round_['source'] != 'map' or round_.get('free_practice'):
        return None
    from .challenge_progress import award_star, progress, unlocked_successor
    summary, step = None, round_['route_step']
    sections = stages(content)
    if not sections or not 1 <= step['index'] <= len(sections):
        return None
    index, title, words = sections[step['index'] - 1]
    allowed = {w['id'] for w in words}
    if not all(i['word_id'] in allowed for i in round_['items']):
        return None
    p = progress(*key(content))
    data = state(content)
    record = data.setdefault(str(index), {})
    if p['clear'] or record.get('passed') or any(not data.get(str(n), {}).get('passed') for n in range(1,index)):
        return None
    valid = [i for i in round_['items'] if i.get('first') in ('correct','incorrect') and not i.get('first_assisted')]
    phase = step['phase']
    record['recent_game'] = round_['game']
    if phase == 'challenge':
        seen = record.get('seen', {})
        if not allowed <= seen.keys() or record.get('remedial'):
            return None
        correct = sum(i['first']=='correct' for i in valid)
        needed = step['correct_required']
        passed = correct >= needed
        record['attempts'] = record.get('attempts', 0) + 1
        record['last_check'] = {i['word_id']:variant(i['form']) for i in round_['items']}
        if passed:
            record['passed'] = True
            award_star(*key(content), 1, round_['id'], p)
            if index == len(sections):
                p['clear'] = 'pending'
                s.put('unit_progress', key(content), p)
                award_star(*key(content), 2, round_['id'])
                round_['new_clear'] = True
                round_['unlocked_unit'] = unlocked_successor(*key(content))
        else:
            right = {i['word_id'] for i in valid if i['first']=='correct'}
            record['remedial'] = [i['word_id'] for i in round_['items'] if i['word_id'] not in right]
        summary = dict(pass_step=passed, correct=correct, needed=needed)
    elif phase in ('practice','review'):
        seen = record.setdefault('seen', {})
        valid_ids = set()
        for item in valid:
            wid = item['word_id']
            valid_ids.add(wid)
            played = seen.setdefault(wid, [])
            marker = variant(item['form'])
            if marker not in played:
                played.append(marker)
        if phase == 'review':
            record['remedial'] = [wid for wid in record.get('remedial', ()) if wid not in valid_ids]
    s.put(KIND, key(content), data)
    return dict(index=index, title=title, phase=phase, **(summary or {}), route=plan(content, p)[0])
