"""Account-owned gameplay missions for the current textbook lesson."""
from flask import request

from . import course_difficulty as difficulty, course_mission_items as material, course_route as route, store as s
from .accounts import day
from . import welfare
from .api import endpoint
from .course_route_books import book_policy
from .course_reports import save_report
from .learning_activity import attendance_progress, stamp_event
from .shop_goods import spelling_stock, spend_spelling_card, spend_tool
from .spaced_cards import note_practice
from .writing_games import clean

ATTEMPTS = 4
DIRECT = 3
PRACTICE = 2
PLUS_EXTRA = 2
REPAIRS = 2
MAX_CORRECTIONS = 1


def clock(mission, skill, today):
    daily = mission.get('attempts', {}).get(skill, {})
    return daily if daily.get('day') == today else dict(day=today, used=0, repaired=False, repairs=0)


def limits(profile):
    extra = PLUS_EXTRA if profile['member_until'] > s.now() else 0
    return dict(direct=DIRECT + extra, formal=ATTEMPTS + extra, practice=PRACTICE + extra)


def practice_used(mission, game, today):
    row = mission['practice'].get(game)
    if isinstance(row, dict):
        return row['used'] if row['day'] == today else 0
    return int(row == today)


def score(run):
    items = run['items']
    first = [item for item in items if item['first'] is True]
    values = [item_points(item) for item in items]
    return dict(total=len(items), done=sum(item['done'] for item in items), correct=len(first),
                points=sum(earned for earned, _ in values),
                hard_points=sum(earned for item, (earned, _) in zip(items, values) if item['difficulty'] >= 63),
                remaining=sum(possible for _, possible in values),
                hard_remaining=sum(possible for item, (_, possible) in zip(items, values) if item['difficulty'] >= 63))


def pair_results(q):
    cleared, misses = set(q['cleared']), set(q.get('pair_misses', []))
    return [(ref, en in cleared, en in misses) for (en, _), ref in zip(q['answer'], q['references'])]


def item_points(q):
    if not q.get('pair_weight'):
        return (q['weight'] if q['first'] is True else 0,
                q['weight'] if not q['done'] and q['first'] is not False else 0)
    pairs = pair_results(q)
    earned = sum(cleared and not missed for _, cleared, missed in pairs)
    remaining = sum(not cleared and not missed for _, cleared, missed in pairs) if not q['done'] else 0
    return earned * q['pair_weight'], remaining * q['pair_weight']


def start_items(picked):
    return [dict(q, done=False, first=None, accepted=[], cleared=[], errors=0, deadline=None) for q in picked]


def hintable(run, q):
    return (run['mode'] in ('practice', 'trial') and run['skill']=='spell'
            and q['face']['kind'] in ('typed','order') and not q.get('hint_used'))


def match_review_tools(run, q):
    return run['mode'] == 'unit-match' and run['game'] == 'match' and q['face']['kind'] == 'pair'


def active_compass(q):
    pair = q.get('compass_pair', [])
    return pair if pair and pair[0] not in q['cleared'] else []


def record_item(book, run, q, correct, at):
    for ref in q['references']:
        note_practice(dict(en=ref['line'], zh=ref['clue'], entry_id=ref['id'], book_id=book,
                           unit_id=run['lesson']['unit_id']), correct, at)
        if correct and run['mode']=='formal' and material.games.ENGLISH.fullmatch(ref['line']):
            key = [ref['line'].casefold(), ref['clue']]
            s.put('shop_recall_word', key, dict(en=ref['line'], zh=ref['clue'], at=at))


def active_item(run):
    return next((item for item in run['items'] if not item['done']), None)


def public_run(run):
    if not run:
        return None
    exposed = {key: run[key] for key in ('id', 'lesson', 'game', 'skill', 'mode', 'status', 'revision', 'charged', 'last', 'result')}
    exposed.update(score(run), **run['target'], now=s.now(), item=None)
    q = active_item(run)
    if q and run['status'] == 'active':
        exposed['item'] = dict(q['face'], id=q['id'], deadline=q['deadline'], difficulty=q['difficulty'],
                               weight=q['weight'], seconds=q['seconds'], accepted=q['accepted'], cleared=q['cleared'])
        if hintable(run, q):
            exposed['item']['hint_stock'] = spelling_stock()
        if match_review_tools(run, q):
            labels = {card['id']:card['label'] for card in q['face']['cards']}
            words = [dict(id=en, line=labels[en], clue=labels[zh]) for en, zh in q['answer']]
            exposed['item'].update(review_words=words, compass_pair=active_compass(q),
                                   compass_stock=s.get('shop_stock', 'match_hint', 0))
    return exposed


def lesson_material(book, salt=None, allow_completed=False, lesson_id=None):
    progress = route.state(book)
    with route.material() as conn:
        policy, lessons = book_policy(conn, book), route.catalog(conn, book)
        current = route.unlocked_lesson(lessons,progress,lesson_id) if lesson_id else route.next_lesson(lessons, progress)
        if not current and allow_completed:
            current = lessons[-1]
        if not current:
            return progress, policy, None, {}
        pool = material.candidates(conn, policy, current, salt=salt or current['id'])
    return progress, policy, current, pool


def mission_state(progress, lesson, policy, pool):
    entry = progress.get('mission', {})
    stage = difficulty.stage_key(policy['stage'])
    if entry.get('lesson_id') == lesson['id']:
        available = {material.PUBLISHED_MODES[mode] for mode in pool if mode not in material.COMPARISONS}
        retained = [skill for skill in entry['required'] if skill in available or skill in entry['passed']]
        if len(retained) != len(entry['required']):
            replacements = [skill for skill in material.PRIORITY[stage] if skill in available and skill not in retained]
            return dict(entry, required=(retained + replacements)[:len(entry['required'])])
        return entry
    return dict(lesson_id=lesson['id'], required=material.required_skills(stage, pool, lesson),
                passed={}, attempts={}, misses={}, practice={}, run=None)


def public_view(book, policy, lesson, pool, mission, book_pool=None):
    book_pool = book_pool or {}
    available_pool = {**book_pool, **pool}
    profile = s.profile()
    quota = limits(profile)
    today = day()
    groups = []
    for skill, (label, games) in material.SKILLS.items():
        available = [game for game in games if game in available_pool]
        if not available:
            continue
        attempt = clock(mission, skill, today)
        required = skill in mission['required']
        passed = skill in mission['passed']
        left = max(0, quota['formal'] - attempt['used'])
        direct_left = left if attempt['repaired'] else max(0, quota['direct'] - attempt['used'])
        repair = required and not passed and left > 0 and attempt['used'] >= quota['direct'] and not attempt['repaired']
        missed = set(mission['misses'].get(skill, {}).get('refs', ()))
        groups.append(dict(id=skill, label=label, required=required, passed=passed,
                           remaining=left, direct_remaining=direct_left, needs_repair=repair,
                           repair_remaining=max(0, REPAIRS-attempt['repairs']),
                           games=[dict(id=game, comparison=game in material.COMPARISONS,
                                       practice_left=max(0, quota['practice'] - practice_used(mission, game, today)),
                                       book_practice=game in book_pool,
                                       repair_available=game in pool and (not missed or any(
                                           ref['id'] in missed for item in pool[game] for ref in item['references'])))
                                  for game in available]))
    stage = difficulty.stage_key(policy['stage'])
    return dict(book=book, stage=stage, pass_percent=difficulty.threshold(stage, policy['pass_percent']),
                title=policy['title'], lesson=lesson, groups=groups, ready=len(mission['required']) >= 2,
                run=public_run(mission['run']), balance=profile['balance'], trial_count=welfare.trials(),
                limits=quota, plus=profile['member_until'] > s.now())


@endpoint('GET', '/course-route/{book}/mission')
def view_mission(book):
    context = request.args.get('context')
    if context == 'unit-match':
        return dict(run=public_run(route.state(book).get('unit_match')))
    catalogue = context == 'catalogue'
    lesson_id=request.args.get('lesson_id') if context=='pk' else None
    progress, policy, lesson, pool = lesson_material(book, allow_completed=context in ('pk', 'trial', 'catalogue'),
                                                     lesson_id=lesson_id)
    latest = public_run(progress.get('mission', {}).get('run'))
    if not lesson:
        return dict(book=book, title=policy['title'], lesson=None, groups=[], ready=False, run=latest)
    missing = [game for game in material.PUBLISHED_MODES if game not in pool] if catalogue else []
    book_pool = {}
    if missing:
        with route.material() as conn:
            book_pool = material.candidates(conn, policy, None, salt=book, modes=missing)
    view = public_view(book, policy, lesson, pool, mission_state(progress, lesson, policy, pool), book_pool)
    if context == 'pk':
        view['pk_scope'] = material.question_scope(policy, lesson, False)
    if catalogue or context == 'pk':
        view['completed'] = lesson['id'] in progress['passed']
    if catalogue:
        legacy = progress['run']
        view['legacy_active'] = bool(legacy and legacy['status']=='active')
    if not view['run'] and latest and latest['status'] != 'active':
        view['run'] = latest
    return view


def fresh_questions(items, stage, mode, previous, missed, game, old_game):
    overlap = set(missed.get('refs', ()))
    keys = set(previous or ())
    contenders = list(items)
    if mode == 'repair':
        variants = [q for q in items if overlap & {r['id'] for r in q['references']}]
        # A different renderer can test exactly the missed material. Where no
        # alternative question exists, include a fresh item alongside a repair.
        contenders = sorted(variants, key=lambda q: q['key'] in keys)
        if game == old_game:
            contenders += [q for q in items if q not in variants and q['key'] not in keys]
        return contenders[:3]
    if game == 'match':
        return contenders
    selected = difficulty.balanced([q for q in items if q['key'] not in keys], stage, s.uid())
    if len(selected) < min(3, len(items)):
        # Small lessons often have no second pool. Keep the curriculum scope;
        # remix the presentation and retain the same ability's daily budget.
        selected = difficulty.balanced(items, stage, s.uid())
    return selected


def retain_misses(mission, run):
    if run['mode'] != 'formal':
        return
    skill = run['skill']
    misses = mission['misses'].get(skill, {})
    refs = set()
    for item in run['items']:
        if item.get('pair_weight'):
            refs.update(ref['id'] for ref, cleared, missed in pair_results(item)
                        if missed or item.get('timed_out') and not cleared)
        elif item['first'] is False:
            refs.update(ref['id'] for ref in item['references'])
    if refs:
        refs.update(misses.get('refs', ()))
    mission['misses'][skill] = dict(game=run['game'], refs=sorted(refs)[:36],
                                    keys=[item['key'] for item in run['items']])


@endpoint('POST', '/course-route/{book}/mission/rounds')
def start_mission(body, book):
    game, mode = body['game'], body.get('mode', 'formal')
    if mode == 'unit-match':
        return start_unit_match(book, body)
    progress, policy, lesson, pool = lesson_material(book, s.uid(), allow_completed=mode in ('trial', 'practice'))
    s.check(lesson and lesson['id'] == body['lesson_id'], 'CHAPTER_LOCKED', 409)
    s.check(not progress['run'] or progress['run']['status'] != 'active', 'MISSION_LEGACY_ACTIVE', 409)
    mission = mission_state(progress, lesson, policy, pool)
    run = mission['run']
    if run and run['status'] == 'active' and run['game'] == game and run['mode'] == mode:
        return public_view(book, policy, lesson, pool, mission)
    s.check(game in material.PUBLISHED_MODES, 'MISSION_NO_MATERIAL', 409)
    book_pool = {}
    if game not in pool and mode == 'practice':
        with route.material() as conn:
            book_pool = material.candidates(conn, policy, None, salt=s.uid(), modes=(game,))
    available = pool.get(game) or book_pool.get(game)
    s.check(available, 'MISSION_NO_MATERIAL', 409)
    skill, stage = material.PUBLISHED_MODES[game], difficulty.stage_key(policy['stage'])
    if run and run['status'] == 'active':
        s.check(body.get('replace'), 'MISSION_SWITCH', 409)
        retain_misses(mission, run)
    today = day()
    quota = limits(s.profile())
    attempt = clock(mission, skill, today)
    required = skill in mission['required']
    passed = skill in mission['passed']
    if mode == 'trial':
        s.check(welfare.trials() > 0, 'WELFARE_NO_TRIAL', 409)
    elif mode == 'practice':
        s.check(not required or passed or game in material.COMPARISONS or game in book_pool
                or lesson['id'] in progress['passed'], 'MISSION_MANDATORY', 409)
        s.check(practice_used(mission, game, today) < quota['practice'], 'MISSION_PRACTICE_DONE', 409)
    else:
        s.check(required and not passed and game not in material.COMPARISONS, 'MISSION_MANDATORY', 409)
        s.check(len(mission['required']) >= 2, 'MISSION_NO_MATERIAL', 409)
        s.check(attempt['used'] < quota['formal'], 'MISSION_DAILY_LIMIT', 409)
        repair = attempt['used'] >= quota['direct'] and not attempt['repaired']
        s.check(repair == (mode == 'repair'), 'MISSION_REPAIR_REQUIRED', 409)
        if repair:
            s.check(attempt['repairs'] < REPAIRS, 'MISSION_DAILY_LIMIT', 409)
    missed = mission['misses'].get(skill, {})
    picked = fresh_questions(available, stage, mode, missed.get('keys'), missed, game, missed.get('game'))
    if mode == 'repair' and not picked:
        s.check(not missed.get('refs'), 'MISSION_REPAIR_MATERIAL', 409)
        picked = available[:2]
    target = difficulty.assessment(stage, picked, policy['pass_percent']) if game not in material.COMPARISONS else dict(
        points_total=0, points_needed=0, hard_needed=0)
    run = dict(id=s.uid(), lesson=lesson, game=game, skill=skill, mode=mode, status='active', revision=0,
               items=start_items(picked),
               target=target, charged=False, last=None, result=None)
    mission['run'] = run
    progress['mission'] = mission
    s.put(route.RECORD, book, progress)
    return public_view(book, policy, lesson, pool, mission, book_pool)


def start_unit_match(book, body):
    s.check(body['game'] == 'match')
    progress = route.state(book)
    with route.material() as conn:
        policy, lessons = book_policy(conn, book), route.catalog(conn, book)
        unit = [row for row in lessons if row['unit_id'] == body.get('unit_id')]
        s.check(route.complete_unit(policy, lessons, unit, progress['passed']), 'UNIT_MATCH_LOCKED', 409)
        s.check(any(row['id'] == body['lesson_id'] for row in unit))
        previous = progress.get('unit_match')
        if previous and previous['status'] == 'active' and previous['lesson']['unit_id'] == unit[0]['unit_id']:
            return dict(title=policy['title'], run=public_run(previous))
        scope = {(row['unit_id'], row['lesson_no']) for row in unit}
        items = material.candidates(conn, policy, None, salt=s.uid(), modes=('match',), lesson_scope=scope).get('match')
    s.check(items, 'MISSION_NO_MATERIAL', 409)
    target = difficulty.assessment(policy['stage'], items, policy['pass_percent'])
    run = dict(id=s.uid(), lesson=unit[0], game='match', skill='recognize', mode='unit-match', status='active',
               revision=0, items=start_items(items), target=target, charged=False, last=None, result=None)
    progress['unit_match'] = run
    s.put(route.RECORD, book, progress)
    return dict(title=policy['title'], run=public_run(run))


def charge(mission, run):
    if run['charged']:
        return
    today = day()
    quota = limits(s.profile())
    if run['mode'] == 'trial':
        welfare.consume_trial()
    elif run['mode'] == 'practice':
        used = practice_used(mission, run['game'], today)
        s.check(used < quota['practice'], 'MISSION_PRACTICE_DONE', 409)
        mission['practice'][run['game']] = dict(day=today, used=used + 1)
    elif run['mode'] != 'unit-match':
        skill = run['skill']
        daily = clock(mission, skill, today)
        if run['mode'] == 'formal':
            s.check(daily['used'] < quota['formal'], 'MISSION_DAILY_LIMIT', 409)
            s.check(daily['used'] < quota['direct'] or daily['repaired'], 'MISSION_REPAIR_REQUIRED', 409)
            daily['used'] += 1
        else:
            s.check(daily['used'] >= quota['direct'] and daily['used'] < quota['formal'] and not daily['repaired'],
                    'MISSION_REPAIR_REQUIRED', 409)
            s.check(daily['repairs'] < REPAIRS, 'MISSION_DAILY_LIMIT', 409)
            daily['repairs'] += 1
        mission.setdefault('attempts', {})[skill] = daily
    run['charged'] = True
    run['attempt_day'] = today


def adjudicate(q, body, comparison):
    kind, face, answer = q['face']['kind'], q['face'], q['answer']
    if comparison:
        text = body.get('text', '')
        return (text == 'compared' if kind == 'speak' else len(difficulty.TOKEN.findall(text)) >= 3), True
    if kind == 'pair':
        pair = body.get('parts', [])
        remaining = [p for p in answer if p[0] not in q['cleared']]
        valid_en = {p[0] for p in remaining}
        valid_zh = {p[1] for p in remaining}
        s.check(len(pair) == 2 and pair[0] in valid_en and pair[1] in valid_zh)
        correct = pair in remaining
        if correct:
            q['cleared'].extend(pair)
        elif q.get('pair_weight'):
            misses = q.setdefault('pair_misses', [])
            if pair[0] not in misses:
                misses.append(pair[0])
        return correct, len(q['cleared']) == 2 * len(answer)
    if kind == 'order':
        chip_id = body.get('selection')
        choices = {chip['id']: chip['label'] for chip in face['chips']}
        s.check(chip_id in choices and chip_id not in q['accepted'])
        correct = clean(choices[chip_id]).casefold() == clean(answer[len(q['accepted'])]).casefold()
        if correct:
            q['accepted'].append(chip_id)
        return correct, len(q['accepted']) == len(answer)
    if kind == 'typed':
        text = clean(body.get('text', ''))
        s.check(text)
        return (text == answer if body.get('strict') else text.casefold() == clean(answer).casefold()), True
    if kind == 'choice':
        selected = body.get('selection')
        s.check(selected in {chip['id'] for chip in face['chips']})
        return selected == answer, True
    marks = body.get('parts', [])
    s.check(len(marks) == 2 and set(marks) <= {chip['id'] for chip in face['chips']})
    return marks == answer, True


def finish(book, progress, mission, run):
    tally = score(run)
    comparison = run['game'] in material.COMPARISONS
    passed = tally['done'] == tally['total'] and (tally['correct'] == tally['total'] if comparison else (
        tally['points'] >= run['target']['points_needed'] and tally['hard_points'] >= run['target']['hard_needed']))
    result = dict(tally, **run['target'], passed=passed, coins=0, xp=0, lesson_passed=False, next=None)
    answers = {}
    for item in run['items']:
        outcomes = ([(ref, cleared and not missed) for ref, cleared, missed in pair_results(item)]
                    if item.get('pair_weight') else [(ref, item['first'] is True) for ref in item['references']])
        for ref, correct in outcomes:
            answers[ref['id']] = dict(line=ref['line'], meaning=ref['clue'], correct=correct)
    correct_count, total_count = tally['correct'], tally['total']
    if run['game'] == 'match' and all(item.get('pair_weight') for item in run['items']):
        correct_count = sum(cleared and not missed for item in run['items'] for _, cleared, missed in pair_results(item))
        total_count = sum(len(item['answer']) for item in run['items'])
    result.update(answers_correct=correct_count, answers_total=total_count, words=list(answers.values()))
    with route.material() as conn:
        policy, lessons = book_policy(conn, book), route.catalog(conn, book)
    skill = run['skill']
    if run['mode'] == 'repair' and passed:
        if run['attempt_day'] == day():
            mission['attempts'][skill]['repaired'] = True
    elif run['mode'] == 'formal':
        observed = sum(len(q['answer']) if q.get('pair_weight') and q['done'] else
                       len([p for p in pair_results(q) if p[1] or p[2]]) if q.get('pair_weight')
                       else q['first'] is not None for q in run['items'])
        stamp_event(s.profile(), 'textbook', run['id'], s.now(), correct=correct_count, total=observed,
                    observed=observed, book_id=book, auto_attendance=False)
        retain_misses(mission, run)
        if passed:
            mission['passed'][skill] = result.copy()
            if all(skill in mission['passed'] for skill in mission['required']):
                results = [mission['passed'][key] for key in mission['required']]
                record = {key: sum(entry[key] for entry in results) for key in ('total','done','correct')}
                record['needed'] = sum((entry['total'] * entry['points_needed'] + entry['points_total'] - 1) //
                                       entry['points_total'] for entry in results)
                record['skills'] = mission['passed']
                route.settle_checkpoint(policy, lessons, progress, run['lesson'], record, result)
                result['lesson_passed'] = True
    unit = [row for row in lessons if row['unit_id'] == run['lesson']['unit_id']]
    date = day()
    result.update(completed_on=date, balance=s.profile()['balance'],
                  streak=attendance_progress(date, bool(s.get('attendance', date)))['streak'],
                  unit_progress=dict(done=sum(row['id'] in progress['passed'] for row in unit), total=len(unit)),
                  unit_stars=2 if route.complete_unit(policy, lessons, unit, progress['passed']) else 0)
    if run['mode'] == 'formal' and passed:
        result['report_id'] = save_report(policy, run, result)
    run.update(status='passed' if passed else 'failed', result=result)


@endpoint('POST', '/course-route/{book}/mission/rounds/{identifier}/actions')
def act_mission(body, book, identifier):
    progress = route.state(book)
    mission = progress.get('mission', {})
    run = mission.get('run')
    unit_match = progress.get('unit_match')
    if unit_match and unit_match['id'] == identifier:
        run = unit_match
    s.check(run and run['id'] == identifier, 'NOT_FOUND', 404)
    s.check(run['status'] == 'active' and run['revision'] == body['revision'], 'STALE_REVISION', 409)
    q = active_item(run)
    now = s.now()
    if body['action'] == 'ready':
        s.check(q['deadline'] is None, 'STALE_REVISION', 409)
        charge(mission, run)
        q['deadline'] = now + q['seconds']
        run['last'] = None
    elif body['action']=='hint':
        s.check(q['deadline'] is not None and now < q['deadline'] and hintable(run, q), 'TOOL_UNAVAILABLE', 409)
        spend_spelling_card()
        q['hint_used'] = True
        run['last'] = dict(verdict='hint', note='第一个字母是 '+q['references'][0]['line'][0]+'。')
    elif body['action']=='compass':
        s.check(match_review_tools(run, q) and q['deadline'] is not None and now < q['deadline'], 'TOOL_UNAVAILABLE', 409)
        if not active_compass(q):
            pair = next((pair for pair in q['answer'] if pair[0] not in q['cleared']), None)
            s.check(pair, 'TOOL_UNAVAILABLE', 409)
            spend_tool('match_hint')
            q['compass_pair'] = pair
        run['last'] = dict(verdict='hint', note='配对罗盘标出了一对词卡。')
    elif body['action']=='replay':
        s.check(match_review_tools(run, q) and q['deadline'] is not None, 'TOOL_UNAVAILABLE', 409)
        q.update(compass_pair=active_compass(q), cleared=[], pair_misses=[], first=None,
                 errors=0, deadline=now + q['seconds'])
        run['last'] = dict(verdict='replay', note='本组重新开始。')
    else:
        s.check(q['deadline'] is not None, 'MISSION_NOT_READY', 409)
        comparison = run['game'] in material.COMPARISONS
        timed_out = now >= q['deadline']
        if body['action'] == 'expire':
            s.check(timed_out, 'MISSION_NOT_EXPIRED', 409)
        pair_card = (body.get('parts') or [None])[0] if q.get('pair_weight') else None
        already_missed = pair_card in q.get('pair_misses', [])
        if timed_out:
            correct, complete = False, False
            q['timed_out'] = True
        else:
            correct, complete = adjudicate(q, dict(body, strict=run['game'] == 'sentence-repair'), comparison)
            if correct and complete and comparison:
                q['first'] = True
        if q.get('pair_weight') and run['mode'] in ('formal', 'repair'):
            if timed_out:
                for ref, cleared, missed in pair_results(q):
                    if not cleared and not missed:
                        record_item(book, run, dict(references=[ref]), False, now)
            elif not already_missed:
                ref = next(ref for pair, ref in zip(q['answer'], q['references']) if pair[0] == pair_card)
                record_item(book, run, dict(references=[ref]), correct, now)
        if correct and complete:
            q['done'] = True
            if q['first'] is None:
                q['first'] = True
                if not comparison and run['mode']=='formal' and not q.get('pair_weight'):
                    record_item(book, run, q, True, now)
        elif not correct:
            q['errors'] += 1
            if q['first'] is None:
                q['first'] = False
                if not comparison and run['mode'] in ('formal','repair') and not q.get('pair_weight'):
                    record_item(book, run, q, False, now)
            corrections = max(MAX_CORRECTIONS, len(q['answer'])//4) if q.get('pair_weight') else MAX_CORRECTIONS
            q['done'] = timed_out or q['errors'] > corrections and run['mode'] != 'unit-match'
        tally, target = score(run), run['target']
        unreachable = not comparison and (tally['points']+tally['remaining'] < target['points_needed'] or
                                           tally['hard_points']+tally['hard_remaining'] < target['hard_needed'])
        run['last'] = dict(verdict='timeout' if timed_out else 'correct' if correct and complete else 'placed' if correct else 'incorrect',
                           reference=q['references'][0]['line'] if q['done'] and not comparison else '',
                           meaning=q['references'][0]['clue'] if q['done'] and not comparison else '')
        if not active_item(run) or unreachable and run['mode'] != 'unit-match':
            finish(book, progress, mission, run)
    run['revision'] += 1
    s.put(route.RECORD, book, progress)
    return dict(round=public_run(run), balance=s.profile()['balance'])
