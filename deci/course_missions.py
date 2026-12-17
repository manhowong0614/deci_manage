"""Account-owned gameplay missions for the current textbook lesson."""
from flask import request

from . import course_difficulty as difficulty, course_mission_items as material, course_route as route, store as s
from .accounts import day
from . import welfare
from .api import endpoint
from .course_route_books import book_policy
from .course_reports import save_report
from .course_progress import observe, recommendations
from .course_review import reopen_misses
from .read_cache import public_course
from .learning_activity import attendance_progress, stamp_event
from .shop_goods import spelling_stock, spend_spelling_card, spend_tool
from .spaced_cards import note_practice
from .writing_games import clean

ROUNDS_PER_GAME = 4
PLUS_EXTRA = 2
MAX_CORRECTIONS = 1


def limits(profile):
    count = ROUNDS_PER_GAME + (PLUS_EXTRA if profile['member_until'] > s.now() else 0)
    # Legacy clients still read the three names. All consume the same per-game counter.
    return dict(direct=count, formal=count, practice=count)


def practice_used(mission, game, today):
    row = mission.get('practice', {}).get(game)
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
        return (q['weight'] if q['first'] is True or q.get('corrected') else 0,
                q['weight'] if not q['done'] and (q['first'] is not False or q.get('retry')) else 0)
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
    exposed.update(score(run), **run['target'], now=s.now(), item=None,
                   advances=run['mode']=='formal', extension=run.get('extension',False),
                   book_practice=run.get('book_practice',False))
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


def menu_pool(conn, policy, lesson, modes):
    """The picker needs availability, not prompts, private audio or answer keys."""
    identity = (policy['id'], lesson['id'] if lesson else None, tuple(modes))

    def load():
        pool = material.candidates(conn, policy, lesson, salt=identity[1] or policy['id'], modes=modes)
        return {game: [dict(extension=bool(items[0].get('extension')),
                            references=[dict(id=ref['id']) for q in items for ref in q['references']] if lesson else [])]
                for game, items in pool.items() if items}

    return public_course('mission-menu-v3', identity, load)


def lesson_context(conn, book, progress, allow_completed, lesson_id=None):
    policy = book_policy(conn, book)
    lessons = route.catalog(conn, book, policy=policy)
    current = (route.unlocked_lesson(lessons, progress, lesson_id) if lesson_id
               else route.next_lesson(lessons, progress))
    if not current and allow_completed:
        current = lessons[-1]
    return policy, current


def active_runs(mission):
    # Old clients could leave two timed games in progress. Do not restart their clocks.
    return [run for run in (mission.get('run'), mission.get('other_run')) if run and run['status']=='active']


def focus_run(mission, run):
    other = next((old for old in active_runs(mission) if old['id'] != run['id']), None)
    mission.update(run=run, other_run=other)


def mission_state(progress, lesson):
    entry = progress.get('mission', {})
    if entry.get('lesson_id') == lesson['id']:
        return entry
    previous = next((r for r in active_runs(entry) if r['charged'] and r['mode'] in ('practice', 'trial')), None)
    return dict(lesson_id=lesson['id'], passed={}, practice={}, run=previous)


def public_view(book, policy, lesson, pool, mission, book_pool=None, *, completed=False):
    book_pool = book_pool or {}
    profile = s.profile()
    quota, today = limits(profile), day()
    groups = []
    for skill, (label, games) in material.SKILLS.items():
        options = []
        for game in games:
            if game not in pool and game not in book_pool:
                continue
            comparison = game in material.COMPARISONS
            left = max(0, quota['practice'] - practice_used(mission, game, today))
            options.append(dict(id=game, comparison=comparison, remaining=left, practice_left=left,
                                advances=not completed and not comparison and game in pool,
                                book_practice=game in book_pool,
                                extension=bool(book_pool.get(game) and book_pool[game][0].get('extension'))))
        if options:
            left = max(g['remaining'] for g in options)
            groups.append(dict(id=skill, label=label, games=options, remaining=left, direct_remaining=left,
                               required=any(g['advances'] for g in options), passed=False, needs_repair=False))
    stage = difficulty.stage_key(policy['stage'])
    other = mission.get('other_run')
    return dict(book=book, stage=stage, pass_percent=difficulty.threshold(stage, policy['pass_percent']),
                title=policy['title'], lesson=lesson, groups=groups, completed=completed,
                ready=any(group['required'] for group in groups), games_needed=0 if completed else 1,
                other_run={key: other[key] for key in ('id','game','lesson','mode','status','charged')} if other else None,
                run=public_run(mission['run']), balance=profile['balance'], trial_count=welfare.trials(),
                limits=quota, plus=profile['member_until'] > s.now())


@endpoint('GET', '/course-route/{book}/mission')
def view_mission(book):
    context = request.args.get('context')
    if context == 'unit-match':
        return dict(run=public_run(route.state(book).get('unit_match')))
    run_id = request.args.get('run_id')
    if run_id:
        saved = route.state(book).get('mission', {})
        run = next((saved[k] for k in ('run', 'other_run')
                    if saved.get(k) and saved[k]['id'] == run_id), None)
        return dict(run=public_run(run))
    return mission_menu(book, context)


def mission_menu(book, context):
    catalogue = context == 'catalogue'
    lesson_id=request.args.get('lesson_id') if context=='pk' else None
    progress = route.state(book)
    latest = progress.get('mission', {}).get('run')
    with route.material() as conn:
        policy, lesson = lesson_context(conn, book, progress, context in ('pk', 'trial', 'catalogue'), lesson_id)
        if not lesson:
            return dict(book=book, title=policy['title'], lesson=None, groups=[], ready=False, run=public_run(latest))
        pool = menu_pool(conn, policy, lesson, material.PUBLISHED_MODES)
        missing = [game for game in material.PUBLISHED_MODES if game not in pool] if catalogue else []
        book_pool = menu_pool(conn, policy, None, missing) if missing else {}
    view = public_view(book, policy, lesson, pool, mission_state(progress, lesson), book_pool,
                       completed=lesson['id'] in progress['passed'])
    view['recommendations'] = recommendations(progress, day(), s.get('course_review',book,{}))
    if context == 'pk':
        view['pk_scope'] = material.question_scope(policy, lesson, False)
    if catalogue:
        legacy = progress['run']
        view['can_review'] = bool(progress['passed'])
        view['legacy_active'] = bool(legacy and legacy['status']=='active')
    if not view['run'] and latest and latest['status'] != 'active':
        view['run'] = public_run(latest)
    return view


def fresh_questions(items, stage, previous, game):
    keys = set(previous or ())
    if game == 'match':
        return list(items)
    selected = difficulty.balanced([q for q in items if q['key'] not in keys], stage, s.uid())
    if len(selected) < min(3, len(items)):
        # Small lessons often have no second pool. Keep the curriculum scope;
        # remix the presentation without changing the evidence threshold.
        selected = difficulty.balanced(items, stage, s.uid())
    return selected


@endpoint('POST', '/course-route/{book}/mission/rounds')
def start_mission(body, book):
    game, requested = body['game'], body.get('mode', 'learn')
    restarting = 'restart_id' in body or 'restart_revision' in body
    if requested == 'unit-match':
        s.check(not restarting, 'INVALID_ACTION', 409)
        return start_unit_match(book, body)
    s.check(game in material.PUBLISHED_MODES, 'MISSION_NO_MATERIAL', 409)
    progress = route.state(book)
    with route.material() as conn:
        policy, lesson = lesson_context(conn, book, progress, True)
        return start_lesson_game(conn, book, body, progress, policy, lesson, restarting)


def start_lesson_game(conn, book, body, progress, policy, lesson, restarting):
    game, trial = body['game'], body.get('mode') == 'trial'
    compact = request.args.get('compact') == '1'
    s.check(lesson and lesson['id'] == body['lesson_id'], 'CHAPTER_LOCKED', 409)
    s.check(not progress['run'] or progress['run']['status'] != 'active', 'MISSION_LEGACY_ACTIVE', 409)
    mission = mission_state(progress, lesson)
    completed = lesson['id'] in progress['passed']
    active = active_runs(mission)
    resume = next((r for r in active if r['game']==game and (r['mode']=='trial')==trial), None)

    def response(pool, book_pool=None):
        if compact:
            return dict(title=policy['title'], plus=s.profile()['member_until'] > s.now(), run=public_run(mission['run']))
        return public_view(book, policy, lesson, pool, mission, book_pool, completed=completed)

    if restarting:
        # Only a confirmed restart of this exact active revision may discard progress.
        s.check(resume and resume['id'] == body.get('restart_id') and
                resume['revision'] == body.get('restart_revision'), 'STALE_REVISION', 409)
        active.remove(resume)
    elif resume:
        focus_run(mission, resume)
        progress['mission'] = mission
        s.put(route.RECORD, book, progress)
        # The existing timed round already contains the questions and their deadlines.
        return response({} if compact else material.candidates(conn, policy, lesson, salt=s.uid()))
    s.check(restarting or not active or body.get('replace'), 'MISSION_SWITCH', 409)
    # Keep source rows within this call only. A different seed must shuffle a fresh copy.
    sources = {}
    pool = material.candidates(conn, policy, lesson, salt=s.uid(), sources=sources,
                               modes=(game,) if compact else material.PUBLISHED_MODES)
    book_pool = {}
    if game not in pool:
        # Reproduce the original menu's deterministic presentation before changing scope.
        pool = material.candidates(conn, policy, lesson, salt=lesson['id'], sources=sources)
        if game not in pool and not trial:
            book_pool = material.candidates(conn, policy, None, salt=s.uid(), modes=(game,), sources=sources)
            if not book_pool:
                book_pool = material.candidates(conn, policy, None, salt=book, modes=(game,), sources=sources)
    available = pool.get(game) or book_pool.get(game)
    s.check(available, 'MISSION_NO_MATERIAL', 409)
    skill, stage = material.PUBLISHED_MODES[game], difficulty.stage_key(policy['stage'])
    # Eligibility is server-derived. Old formal/practice links are aliases.
    if trial:
        s.check(welfare.trials() > 0, 'WELFARE_NO_TRIAL', 409)
        mode = 'trial'
    else:
        mode = 'practice' if completed or book_pool or game in material.COMPARISONS else 'formal'
        s.check(practice_used(mission, game, day()) < limits(s.profile())['practice'], 'MISSION_PRACTICE_DONE', 409)
    if restarting:
        mission.update(run=None, other_run=active[0] if active else None)
    elif active:
        mission.update(run=None, other_run=active[1] if len(active)>1 else None)
    previous = mission.get('last_keys', {}).get(game)
    picked = fresh_questions(available, stage, previous, game)
    if game == 'match' and book_pool:
        picked = picked[:2]
    target = difficulty.assessment(stage, picked, policy['pass_percent']) if game not in material.COMPARISONS else dict(
        points_total=0, points_needed=0, hard_needed=0)
    run = dict(id=s.uid(), lesson=lesson, game=game, skill=skill, mode=mode, status='active', revision=0,
               items=start_items(picked), book_practice=game in book_pool, extension=bool(picked[0].get('extension')),
               target=target, charged=False, last=None, result=None)
    focus_run(mission, run)
    progress['mission'] = mission
    s.put(route.RECORD, book, progress)
    return response(pool, book_pool)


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
    elif run['mode'] not in ('unit-match', 'repair'):
        used = practice_used(mission, run['game'], today)
        s.check(used < quota['practice'], 'MISSION_PRACTICE_DONE', 409)
        mission.setdefault('practice', {})[run['game']] = dict(day=today, used=used + 1)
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


def attempted_answers(run):
    """Early settlement must not count unseen questions as mistakes or send them to recall."""
    answers = {}
    correct_count = total_count = 0
    for item in run['items']:
        if item.get('pair_weight'):
            outcomes = [(ref, cleared and not missed) for ref, cleared, missed in pair_results(item)
                        if cleared or missed or item.get('timed_out')]
            total_count += len(outcomes)
            correct_count += sum(correct for _, correct in outcomes)
        elif item['first'] is not None:
            correct = item['first'] is True
            outcomes = [(ref, correct) for ref in item['references']]
            total_count += 1
            correct_count += correct
        else:
            continue
        for ref, correct in outcomes:
            previous = answers.get(ref['id'])
            answers[ref['id']] = dict(line=ref['line'], meaning=ref['clue'],
                                      correct=correct and (previous is None or previous['correct']))
    return dict(answers_correct=correct_count, answers_total=total_count, words=list(answers.values()))


def finish(book, progress, mission, run):
    tally = score(run)
    comparison = run['game'] in material.COMPARISONS
    passed = tally['done'] == tally['total'] and (tally['correct'] == tally['total'] if comparison else (
        tally['points'] >= run['target']['points_needed'] and tally['hard_points'] >= run['target']['hard_needed']))
    result = dict(tally, **run['target'], passed=passed, coins=0, xp=0, lesson_passed=False, next=None,
                  **attempted_answers(run))
    with route.material() as conn:
        policy, lessons = book_policy(conn, book), route.catalog(conn, book)
    skill = run['skill']
    if run['mode'] in ('practice', 'unit-match', 'repair', 'formal'):
        # Reading aloud is observable practice but self-comparison cannot prove accuracy.
        n = 0 if comparison else result['answers_total']
        stamp_event(s.profile(), 'textbook', run['id'], s.now(),
                    correct=0 if comparison else result['answers_correct'], total=n,
                    observed=tally['done'] if comparison else n, book_id=book, auto_attendance=False)
    if run['mode'] in ('formal', 'practice') and mission['lesson_id']==run['lesson']['id']:
        mission.setdefault('last_keys', {})[run['game']] = [item['key'] for item in run['items']]
    if run['mode']=='formal' and passed and not comparison and not run.get('extension') and not run.get('book_practice'):
        record = {key: tally[key] for key in ('total','done','correct')}
        record['needed'] = (tally['total'] * result['points_needed'] + result['points_total'] - 1) // result['points_total']
        record['skills'] = {**mission.get('passed', {}), skill: result.copy()}
        route.settle_checkpoint(policy, lessons, progress, run['lesson'], record, result)
        result['lesson_passed'] = True
    unit = [row for row in lessons if row['unit_id'] == run['lesson']['unit_id']]
    date = day()
    if not comparison:
        observe(progress, run, result, date)
        if run['mode'] in ('formal', 'practice', 'unit-match') and skill in ('listen', 'spell', 'recognize'):
            from .member_benefits import keep_examples
            keep_examples(run['game'], result['words'])
        if run['mode'] != 'trial' and skill in ('listen','recognize','spell'):
            reopen_misses(book, result['words'], date)
    result.update(completed_on=date, balance=s.profile()['balance'],
                  corrected=sum(bool(item.get('corrected')) for item in run['items']),
                  extension=run.get('extension', False),
                  unit_label=policy['unit_labels'].get(str(run['lesson']['unit_no'])) or f"Unit {run['lesson']['unit_no']}",
                  lesson_label=policy['label'], book_practice=run.get('book_practice', False),
                  streak=attendance_progress(date, bool(s.get('attendance', date)))['streak'],
                  unit_progress=dict(done=sum(row['id'] in progress['passed'] for row in unit), total=len(unit)),
                  unit_stars=2 if route.complete_unit(policy, lessons, unit, progress['passed']) else 0)
    if result['lesson_passed']:
        result['report_id'] = save_report(policy, run, result)
    run.update(status='passed' if passed else 'failed', result=result)


@endpoint('POST', '/course-route/{book}/mission/rounds/{identifier}/actions')
def act_mission(body, book, identifier):
    progress = route.state(book)
    mission = progress.get('mission', {})
    run = mission.get('run')
    unit_match = progress.get('unit_match')
    other = mission.get('other_run')
    if other and other['id'] == identifier:
        run = other
        focus_run(mission, run)
    elif unit_match and unit_match['id'] == identifier:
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
            if q.get('retry'):
                q['corrected'] = True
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
            if (not q['done'] and run['mode'] == 'formal' and not q.get('pair_weight')
                    and 3 <= len(run['items']) <= 5 and not any(x.get('retry') for x in run['items'])):
                q['retry'] = True
        tally, target = score(run), run['target']
        unreachable = not comparison and (tally['points']+tally['remaining'] < target['points_needed'] or
                                           tally['hard_points']+tally['hard_remaining'] < target['hard_needed'])
        run['last'] = dict(verdict='timeout' if timed_out else 'correct' if correct and complete else 'placed' if correct else 'incorrect',
                           retry=bool(q.get('retry') and not q['done']),
                           reference=q['references'][0]['line'] if q['done'] and not comparison else '',
                           meaning=q['references'][0]['clue'] if q['done'] and not comparison else '')
        if not active_item(run) or unreachable and run['mode'] in ('formal', 'repair'):
            finish(book, progress, mission, run)
    run['revision'] += 1
    s.put(route.RECORD, book, progress)
    return dict(round=public_run(run), balance=s.profile()['balance'])
