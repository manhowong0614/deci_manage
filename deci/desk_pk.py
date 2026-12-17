"""Two learners compete on one server-owned textbook question packet."""
import re
import time
from math import ceil

from flask import g, request

from . import course_difficulty as grade, course_mission_items as bank, course_route as route, store as s
from .api import endpoint
from .accounts import paginate
from .course_missions import adjudicate, item_points
from .course_reports import load_report
from .course_route_books import book_policy

OWNER = 'desk-pk:fixtures'
PACE = {'easy': 1.25, 'normal': 1, 'hard': .85}
MATCH_SCREEN = {'easy': 6, 'normal': 8, 'hard': 10}
SOURCE_LABELS = {'learned': '已学范围', 'unit': '整单元'}
GAMES = tuple(game for game in bank.PUBLISHED_MODES if game not in bank.COMPARISONS)


def now_ms():
    return time.time_ns() // 1_000_000


def player():
    return dict(index=0, points=0, correct=0, elapsed_ms=0, revision=0, started=None, accepted=[], cleared=[])


def load(id):
    s.check(re.fullmatch(r'[a-f0-9]{32}', id), 'NOT_FOUND', 404)
    duel = s.get('desk_pk_game', id, owner=OWNER)
    s.check(duel, 'NOT_FOUND', 404)
    return duel


def put(duel):
    return s.put('desk_pk_game', duel['id'], duel, owner=OWNER)


def participant_index(duel):
    s.put('desk_pk_index', duel['id'], dict(id=duel['id'], at=duel['created_at']))


def unit_label(policy, lesson):
    number = lesson['unit_no']
    return policy['unit_labels'].get(str(number)) or f'Unit {number}'


def source_lessons(lessons, passed):
    return [lesson for lesson in lessons if lesson['id'] in passed]


def source_pool(db, policy, lessons, seed, modes, match_size=8):
    scope = {(lesson['unit_id'], lesson['lesson_no']) for lesson in lessons}
    return bank.candidates(db, policy, None, salt=seed, modes=modes, lesson_scope=scope, match_size=match_size) if scope else {}


def make_packet(pool, stage, difficulty, seed):
    if difficulty != 'normal':
        ranked = sorted(pool, key=lambda question: question['difficulty'], reverse=difficulty == 'hard')
        preferred = ranked[:max(3, ceil(.6 * len(ranked)))]
        covered = {number for question in preferred for number in question['lesson_numbers']}
        for question in ranked[len(preferred):]:
            if set(question['lesson_numbers']) - covered:
                preferred.append(question)
                covered.update(question['lesson_numbers'])
        pool = preferred
    questions = grade.balanced(pool, stage, seed, cover_lessons=True)
    for question in questions:
        question['seconds'] = max(8, ceil(question['seconds'] * PACE[difficulty]))
        if question['face'].get('clips'):
            question['seconds'] += 12
    return questions


def result(duel):
    mine = duel['seats'][g.owner]
    other = next((seat for key, seat in duel['seats'].items() if key != g.owner), None)
    waiting = duel['items'] is None
    count = len(duel['items'] or ())
    done = not waiting and mine['index'] == count
    finished = done and other is not None and other['index'] == count
    winner = None
    if finished:
        left, right = [(seat['points'], -seat['elapsed_ms']) for seat in (mine, other)]
        winner = 'me' if left > right else 'friend' if left < right else 'tie'
    old_invite = duel.get('scope') not in SOURCE_LABELS and other is None
    return dict(id=duel['id'], game=duel['game'], book=duel['book'], book_title=duel['book_title'], lesson_id=duel['lesson']['id'],
                report_id=duel.get('report_id'),
                scope=duel.get('scope','lesson'), scope_label=duel.get('scope_label'),
                waiting=waiting, old_invite=old_invite, source_lessons=duel.get('source_lessons', []),
                difficulty=duel.get('difficulty','normal'),
                duration_minutes=duel.get('duration_minutes'),
                unit=duel['lesson']['unit_no'], lesson=duel['lesson']['lesson_no'],
                total=count, points_total=duel['points_total'], expires_at=duel['expires_at'],
                joined=other is not None, done=done, started=mine['index']>0 or mine['started'] is not None,
                finished=finished, expired=s.now()>=duel['expires_at'], winner=winner,
                my_points=mine['points'] if done else None, my_ms=mine['elapsed_ms'] if done else None,
                friend_points=other['points'] if finished else None, friend_ms=other['elapsed_ms'] if finished else None)


def response(duel):
    mine = duel['seats'].get(g.owner)
    s.check(mine is not None, 'NOT_FOUND', 404)
    view = result(duel)
    item = None
    points = mine['points']
    stamp = now_ms()
    if mine['started'] is not None and not view['done'] and not view['expired']:
        question = duel['items'][mine['index']]
        deadline = mine['started'] + question['seconds'] * 1000
        item = dict(question['face'], id=question['id'], seconds=question['seconds'], deadline=(deadline + 999)//1000,
                    deadline_ms=deadline, accepted=mine['accepted'], cleared=mine['cleared'])
        if question.get('pair_weight'):
            points += item_points(dict(question, cleared=mine['cleared'], pair_misses=mine.get('pair_misses', []), done=False))[0]
    status = 'passed' if view['done'] else 'failed' if view['expired'] else 'waiting' if view['waiting'] else 'active'
    return dict(duel=view, round=dict(id=duel['id'], game=duel['game'], mode='duel', status=status,
                                      now=stamp//1000, now_ms=stamp, expires_at_ms=duel['expires_at']*1000,
                                      revision=mine['revision'], item=item,
                                      total=view['total'], done=mine['index'], points=points,
                                      correct=mine['correct'], points_total=view['points_total'],
                                      last=mine.get('last'), result=view if status!='active' else None))


@endpoint('GET', '/desk-pk')
def pk_history():
    page = paginate(s.records('desk_pk_index'), lambda row:(row['at'],row['id']), True)
    duels = [s.get('desk_pk_game', row['id'], owner=OWNER) for row in page['items']]
    return dict(page, items=[result(duel) for duel in duels if duel and g.owner in duel['seats']])


@endpoint('POST', '/desk-pk')
def pk_create(body):
    game, book = body['game'], body['book']
    scope = body.get('scope', 'learned')
    s.check(game in GAMES or body.get('report_id') and game in bank.RETIRED_MODES - bank.COMPARISONS,
            'PK_GAME_UNAVAILABLE', 409)
    progress = route.state(book)
    report = load_report(body['report_id']) if body.get('report_id') else None
    with route.material() as db:
        policy, lessons = book_policy(db, book), route.catalog(db, book)
        lesson = route.unlocked_lesson(lessons, progress, body['lesson_id'])
        if report:
            s.check(report['owner'] == g.owner and report['book'] == book and report['game'] == game
                    and report['unit_id'] == lesson['unit_id'], 'PK_REPORT_SCOPE', 409)
        unit = [row for row in lessons if row['unit_id'] == lesson['unit_id']]
        learned = source_lessons(unit, progress['passed'])
        s.check(scope != 'unit' or route.complete_unit(policy, lessons, unit, progress['passed']), 'PK_HOST_UNIT_INCOMPLETE', 409)
        s.check(learned, 'PK_NO_SHARED_LESSONS', 409)
        seed = s.uid()
        s.check(game in source_pool(db, policy, learned, seed, (game,)), 'PK_GAME_UNAVAILABLE', 409)
    minutes = body.get('duration_minutes',30)
    stamp = s.now()
    scope_label = f'{unit_label(policy, lesson)} · {SOURCE_LABELS[scope]}'
    duel = put(dict(id=seed, book=book, book_title=policy['title'], lesson=lesson, game=game, items=None, scope=scope,
                    report_id=report['id'] if report else None,
                    points_total=0, host=g.owner, seats={g.owner:player()},
                    scope_label=scope_label, difficulty=body.get('difficulty','normal'), duration_minutes=minutes,
                    created_at=stamp, expires_at=stamp+minutes*60))
    participant_index(duel)
    return response(duel)


@endpoint('GET', '/desk-pk/options')
def pk_options():
    book = request.args.get('book')
    s.check(book)
    scope = request.args.get('scope', 'learned')
    requested_lesson = request.args.get('lesson_id')
    requested_unit = request.args.get('unit_id')
    report_id = request.args.get('report_id')
    progress = route.state(book)
    with route.material() as db:
        policy, lessons = book_policy(db, book), route.catalog(db, book)
        passed = progress['passed']
        current = route.next_lesson(lessons, progress)
        completed = source_lessons(lessons, passed)
        unit_id = requested_unit or (completed[-1] if completed else current)['unit_id']
        if requested_lesson and not requested_unit:
            unit_id = route.unlocked_lesson(lessons, progress, requested_lesson)['unit_id']
        grouped = {}
        for row in lessons:
            grouped.setdefault(row['unit_id'], []).append(row)
        unit = grouped.get(unit_id)
        s.check(unit, 'NOT_FOUND', 404)
        learned = source_lessons(unit, passed)
        whole_available = route.complete_unit(policy, lessons, unit, passed)
        ready = learned and (scope == 'learned' or whole_available)
        modes = GAMES
        if report_id and ready:
            report = load_report(report_id)
            if (report['owner'] == g.owner and report['book'] == book and report['unit_id'] == unit_id
                    and report['game'] in bank.RETIRED_MODES - bank.COMPARISONS):
                modes = (*modes, report['game'])
        games = source_pool(db, policy, learned, unit_id, modes) if ready else {}
        units = [dict(id=identifier, label=unit_label(policy, rows[0]), learned=len(source_lessons(rows, passed)),
                      total=len(rows), complete=route.complete_unit(policy, lessons, rows, passed))
                 for identifier, rows in grouped.items()]
        return dict(units=units, unit_id=unit_id, whole_available=whole_available,
                    lesson=learned[0] if learned else None, games=list(games), learned=len(learned), total=len(unit))


@endpoint('GET', '/desk-pk/{id}')
def pk_details(id):
    duel = load(id)
    if request.args.get('view') == 'entry' and g.owner not in duel['seats']:
        if len(duel['seats']) > 1:
            return dict(full=True)
        return dict(invitation=invitation_summary(duel))
    return response(duel)


@endpoint('GET', '/desk-pk/{id}/invitation')
def pk_invitation(id):
    duel = load(id)
    s.check(len(duel['seats']) == 1 or g.owner in duel['seats'], 'DUEL_FULL', 409)
    return invitation_summary(duel)


def invitation_summary(duel):
    return dict(id=duel['id'], book=duel['book'], book_title=duel['book_title'], game=duel['game'], report_id=duel.get('report_id'),
                scope=duel.get('scope'), scope_label=duel.get('scope_label'),
                expired=s.now()>=duel['expires_at'], old_invite=duel.get('scope') not in SOURCE_LABELS)


def duel_owners(body, id):
    s.check(re.fullmatch(r'[a-f0-9]{32}', id), 'NOT_FOUND', 404)
    return ('desk-pk:'+id,)


def join_owners(body, id):
    duel = load(id)
    return (*duel_owners(body, id), duel.get('host') or next(iter(duel['seats'])))


@endpoint('POST', '/desk-pk/{id}/join', related_owners=join_owners)
def pk_join(body, id):
    duel = load(id)
    if g.owner not in duel['seats']:
        s.check(s.now()<duel['expires_at'], 'DUEL_EXPIRED', 409)
        s.check(len(duel['seats'])<2, 'DUEL_FULL', 409)
        s.check(duel.get('scope') in SOURCE_LABELS, 'PK_INVITE_OUTDATED', 409)
        book, scope = duel['book'], duel['scope']
        host_passed = route.state(book, owner=duel['host'])['passed']
        friend_passed = route.state(book)['passed']
        with route.material() as db:
            policy = book_policy(db, book)
            lessons = route.catalog(db, book)
            unit = [row for row in lessons if row['unit_id'] == duel['lesson']['unit_id']]
            common = host_passed.keys() & friend_passed.keys()
            shared = source_lessons(unit, common)
            s.check(scope != 'unit' or route.complete_unit(policy, lessons, unit, common), 'PK_UNIT_INCOMPLETE', 409)
            s.check(shared, 'PK_NO_SHARED_LESSONS', 409)
            pool = source_pool(db, policy, shared, id, (duel['game'],), MATCH_SCREEN[duel['difficulty']]).get(duel['game'])
            s.check(pool, 'PK_SHARED_MATERIAL_SHORT', 409)
            questions = make_packet(pool, policy['stage'], duel['difficulty'], id)
        s.check(s.now()<duel['expires_at'], 'DUEL_EXPIRED', 409)
        numbers = [row['lesson_no'] for row in shared]
        label = '第 ' + '、'.join(map(str, numbers)) + ' ' + policy['label']
        duel.update(items=questions, points_total=sum(q['weight'] for q in questions),
                    source_lessons=numbers, scope_label=f'{unit_label(policy, duel["lesson"])} · {SOURCE_LABELS[scope]} · {label}')
        duel['seats'][g.owner] = player()
        put(duel)
        participant_index(duel)
    return response(duel)


@endpoint('POST', '/desk-pk/{id}/actions', related_owners=duel_owners)
def pk_action(body, id):
    duel = load(id)
    seat = duel['seats'].get(g.owner)
    s.check(seat is not None, 'NOT_FOUND', 404)
    s.check(s.now()<duel['expires_at'], 'DUEL_EXPIRED', 409)
    s.check(duel.get('scope') in SOURCE_LABELS or len(duel['seats']) == 2, 'PK_INVITE_OUTDATED', 409)
    s.check(duel['items'] is not None, 'PK_WAITING_FOR_FRIEND', 409)
    s.check(seat['revision']==body['revision'] and seat['index']<len(duel['items']), 'STALE_REVISION', 409)
    stamp = now_ms()
    question = duel['items'][seat['index']]
    if body['action']=='ready':
        s.check(seat['started'] is None, 'STALE_REVISION', 409)
        seat.update(started=stamp, last=None)
    else:
        s.check(seat['started'] is not None, 'MISSION_NOT_READY', 409)
        spent = max(0, stamp-seat['started'])
        budget = question['seconds']*1000
        timeout = spent>=budget
        if body['action']=='expire':
            s.check(timeout, 'MISSION_NOT_EXPIRED', 409)
        correct, complete = False, False
        pair = question.get('pair_weight')
        active = dict(question, accepted=seat['accepted'], cleared=seat['cleared'],
                      pair_misses=seat.get('pair_misses', []))
        if not timeout:
            correct, complete = adjudicate(active, dict(body, strict=duel['game']=='sentence-repair'), False)
        seat['last'] = dict(verdict='timeout' if timeout else 'correct' if complete and correct else 'placed' if correct else 'incorrect')
        if pair and not correct:
            seat['pair_misses'] = active['pair_misses']
            seat['pair_errors'] = seat.get('pair_errors', 0) + 1
        if complete or timeout or not correct and (not pair or seat['pair_errors'] > max(1, len(question['answer'])//4)):
            if correct:
                seat['correct'] += 1
            if pair:
                seat['points'] += item_points(dict(active, done=True))[0]
            elif correct:
                seat['points'] += question['weight']
            seat['elapsed_ms'] += min(spent,budget)
            seat.update(index=seat['index']+1, started=None, accepted=[], cleared=[], pair_misses=[], pair_errors=0)
    seat['revision'] += 1
    put(duel)
    return response(duel)
