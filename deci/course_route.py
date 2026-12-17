"""Account-owned formal checkpoints for the independently imported textbook.

The read-only textbook is the source of questions. Attempts, progress and wallet
writes use a single transaction in the account database, never the preview runs.
"""

from collections import Counter
from contextlib import contextmanager
import json
from random import Random
import re

from flask import jsonify, request

from . import store as s
from .accounts import money
from .api import endpoint
from .catalog import growth
from .course_progress import summary as study_summary
from .read_cache import public_course
from . import companion_growth as companion
from .course_lab import PilotError, database, preview, require
from .course_practice import normal
from . import course_route_selection as selection
from . import course_route_books as editions
from .course_mysql import MySQLCourseConnection
from .course_approval import filter_active

RECORD='course_formal_route'
COINS, XP=5,8
MAX_ACTIONS=120
TOTAL, REQUIRED=6,5
GAME_NAMES=dict(match='单词消消乐',spell='单词密码门',phrase='词组抓抓乐',sentence='句子魔法相机')


@contextmanager
def material():
    try:
        with database() as conn:
            yield conn
    except PilotError as e:
        raise s.Failure('COURSE_ROUTE_NOT_READY', 404) from e


def catalog(conn,book, *, policy=None):
    if not policy or policy['id'] != book:
        editions.book_policy(conn,book)
    return public_course("route-lessons", book, lambda: load_catalog(conn,book))


def load_catalog(conn,book):
    rows=conn.execute('''SELECT l.id,l.lesson_no,l.title,u.id AS unit_id,u.unit_no,u.title AS unit_title
                         FROM deci_course_lesson l JOIN deci_course_unit u ON u.id=l.unit_id
                         WHERE u.edition_id=? ORDER BY u.unit_no,l.lesson_no,l.id''',(book,)).fetchall()
    s.check(rows,'COURSE_ROUTE_NOT_READY',404)
    return [dict(row) for row in rows]


def state(book, *, owner=None):
    progress = s.get(RECORD,book,dict(passed={},run=None),owner=owner)
    mission = progress.get('mission',{})
    filter_active(book,[(progress,'run'),(progress,'unit_match'),(mission,'run'),(mission,'other_run')])
    return progress


def next_lesson(lessons,progress):
    return next((lesson for lesson in lessons if lesson['id'] not in progress['passed']),None)


def unlocked_lesson(lessons, progress, lesson_id):
    current = next_lesson(lessons, progress)
    lesson = next((row for row in lessons if row['id'] == lesson_id), None)
    s.check(lesson and (lesson == current or lesson_id in progress['passed']), 'CHAPTER_LOCKED', 409)
    return lesson


def complete_unit(policy, lessons, unit, passed):
    if not unit or not all(row['id'] in passed for row in unit):
        return False
    return unit[0]['unit_id'] != lessons[-1]['unit_id'] or not editions.coverage(policy, len(lessons))['partial']


def summary_cards(conn,lesson):
    """Use only actual released R01 pairs, not the legacy map's words or preview receipts."""
    rows=conn.execute('''SELECT i.face_json,s.answer_json
                         FROM deci_material_release_item ri JOIN deci_game_item i ON i.id=ri.item_id
                         JOIN deci_game_item_solution s ON s.item_id=i.id
                         WHERE i.game_code='R01' AND ri.release_id=(
                           SELECT r.id FROM deci_material_release r WHERE r.lesson_id=? AND r.game_code='R01'
                           AND r.state='local_preview' ORDER BY r.created_at DESC,r.id DESC LIMIT 1)
                         ORDER BY i.id''',(lesson['id'],))
    items=[]
    for row in rows:
        labels={c['id']:c['label'].strip() for c in json.loads(row['face_json'])['cards']}
        en,zh=(labels[k] for k in json.loads(row['answer_json'])['pair'])
        if en and zh:
            items.append((en,zh))
    return items


def tokens(rows, rng):
    options=[dict(id=s.uid(),label=label) for label in rows]
    rng.shuffle(options)
    return options


def pdf_text_questions(conn, lesson):
    """Use published PDF excerpts from this lesson, or earlier lessons in its unit."""
    rows = conn.execute('''SELECT t.kind,t.text_en,t.text_zh,e.locator_json
        FROM deci_course_practice_text t
        JOIN deci_course_source_page p ON p.evidence_id=t.evidence_id AND p.edition_id=t.edition_id
        JOIN deci_content_evidence e ON e.id=p.evidence_id
        WHERE p.unit_id=? ORDER BY e.file_page,t.id''', (lesson['unit_id'],))
    grouped = {'phrase': [], 'sentence': []}
    for row in rows:
        number = json.loads(row['locator_json']).get('lesson_no')
        if not isinstance(number, int):
            continue
        line, clue = (row[key].strip() for key in ('text_en', 'text_zh'))
        words = line.split()
        if clue and 2 <= len(words) <= 12:
            grouped[row['kind']].append((number, line, clue, words))

    pools = {}
    for kind, items in grouped.items():
        candidates = []
        for number, line, clue, words in items:
            if number > lesson['lesson_no']:
                continue
            if kind == 'phrase':
                others = {}
                for _, alternative, meaning, _ in items:
                    if normal(alternative) != normal(line) and normal(meaning) != normal(clue):
                        others.setdefault(normal(alternative), alternative)
                labels = [line, *list(others.values())[:3]]
                if len(labels) < 2:
                    continue
                item = dict(labels=labels)
            else:
                if len(set(words)) < 2:
                    continue
                item = dict(labels=words, answer=words)
            candidates.append(dict(**item, kind=kind, clue=clue, line=line, review=number < lesson['lesson_no']))
        pools[kind] = [item for item in candidates if not item['review']] or candidates
    return pools


def reviewed_pools(conn, lesson):
    """Build formal rounds from the same reviewed materials as the games."""
    from .course_game_material import course_words, course_material
    edition = lesson['unit_id'].split('/')[0]
    cache = vars(conn).setdefault('_approved_round_material', {})
    if edition not in cache:
        words = course_words(conn, edition, include_phrases=True, include_review=True)
        texts = {kind:course_material(conn, kind, edition, vocabulary=words) for kind in ('phrase','sentence')}
        cache[edition] = words, texts
    words, texts = cache[edition]
    cards = [r for r in words if r['lesson_id']==lesson['id']]
    matches = [dict(kind='match',line=r['line'],clue=r['clue']) for r in cards]
    approved = {(normal(r['line']),r['clue']) for r in cards}
    spells = []
    for face,answer in conn.execute("""SELECT face_json,answer_json FROM deci_course_activity
            WHERE lesson_id=? AND state='local_preview' AND mode='spell' ORDER BY ordinal,id""",(lesson['id'],)):
        clue = json.loads(face).get('clue')
        accepted = json.loads(answer).get('accepted',[])
        if len(accepted)==1:
            word = normal(accepted[0])
            if (word,clue) in approved and re.fullmatch('[a-z]{2,24}',word):
                spells.append(dict(kind='spell', clue=clue, answer=word, slots=len(word)))
    def released(row):
        return (row['unit_id']==lesson['unit_id'] and isinstance(row['lesson_no'],int)
                and row['lesson_no']<=lesson['lesson_no'])
    choices = {r['line']:r['clue'] for r in words if r['unit_id']==lesson['unit_id']}
    choices.update({r['line']:r['clue'] for r in texts['phrase'] if r['unit_id']==lesson['unit_id']})
    phrases, sentences = [], []
    for row in [*texts['phrase'],*cards]:
        line,clue = row['line'],row['clue']
        if ' ' not in line or (row not in cards and not released(row)):
            continue
        alternatives = [other for other,meaning in choices.items()
                        if normal(line)!=normal(other) and normal(meaning)!=normal(clue)]
        if alternatives:
            phrases.append(dict(kind='phrase',line=line,clue=clue,labels=[line,*alternatives[:3]]))
    for row in texts['sentence']:
        tokens = row['line'].split()
        if released(row) and len(set(tokens))>=2:
            sentences.append(dict(kind='sentence',line=row['line'],clue=row['clue'],labels=tokens,answer=tokens))
    return dict(match=matches,spell=spells,phrase=phrases,sentence=sentences)


def question_pools(conn,lesson):
    if isinstance(conn, MySQLCourseConnection):
        return reviewed_pools(conn,lesson)
    matches=[dict(kind='match',line=en,clue=zh) for en,zh in summary_cards(conn,lesson)]
    modes={'spell':[], 'phrase':[], 'sentence':[]}
    for row in conn.execute('''SELECT mode,face_json,answer_json FROM deci_course_activity WHERE lesson_id=? AND
                               mode IN ('spell','phrase','sentence') AND state='local_preview' ORDER BY ordinal,id''',(lesson['id'],)):
        modes[row['mode']].append((json.loads(row['face_json']),json.loads(row['answer_json'])))

    spells=[]
    used_spells=set()
    for face,answer in modes['spell']:
        candidates=answer.get('accepted',[])
        if len(candidates)!=1 or not face.get('clue'):
            continue
        word=normal(candidates[0])
        if not re.fullmatch(r'[a-z]{2,24}',word) or word in used_spells:
            continue
        used_spells.add(word)
        spells.append(dict(kind='spell',clue=face['clue'],answer=word,slots=len(word)))
    phrases=[]
    for face,key in modes['phrase']:
        labels=[op['label'] for op in face.get('options',[])]
        answer=next((op['label'] for op in face.get('options',[]) if op['id']==key.get('choice')),None)
        if face.get('clue') and answer and len(set(labels))==len(labels) and len(labels)>=2:
            phrases.append(dict(kind='phrase',clue=face['clue'],labels=labels,line=answer))
    sentences=[]
    for face,key in modes['sentence']:
        labels=[op['label'] for op in face.get('options',[])]
        seq=key.get('sequence',[])
        if (face.get('clue') and len(seq)>=2 and Counter(seq)<=Counter(labels)
                and key.get('expected')==' '.join(seq)):
            sentences.append(dict(kind='sentence',clue=face['clue'],labels=labels,answer=seq,line=key['expected']))
    if (not phrases or not sentences) and hasattr(conn, 'has_table') and conn.has_table('deci_course_practice_text'):
        published = pdf_text_questions(conn, lesson)
        phrases = phrases or published['phrase']
        sentences = sentences or published['sentence']
    return dict(match=matches,spell=spells,phrase=phrases,sentence=sentences)


def materialize(question,rng):
    q=dict(question)
    if 'labels' in q:
        q['options']=tokens(q.pop('labels'),rng)
    if q['kind']=='phrase':
        q['answer']=next(o['id'] for o in q['options'] if o['label']==q['line'])
    elif q['kind']=='sentence':
        q['placed']=[]
    return q


def build_round(conn,lesson,records=None,policy=None):
    records=records or {}
    ident=s.uid()
    rng=Random(ident)
    policy=policy or dict(counts=selection.DEFAULT_COUNTS,optional=[],pass_percent=80)
    questions,eligible=selection.select(question_pools(conn,lesson),records,rng,policy['counts'],policy['optional'])
    s.check(questions and len(questions)>=2,'COURSE_CHECKPOINT_NOT_READY',409)
    questions=[materialize(q,rng) for q in questions]

    cards=[]
    for q in questions:
        if q['kind']=='match':
            left,right=s.uid(),s.uid()
            cards.extend([dict(id=left,label=q['line'],side='en'),dict(id=right,label=q['clue'],side='zh')])
            q.update(en=left,answer=right)
        q.update(id=s.uid(),first=None,done=False)
    rng.shuffle(cards)
    return dict(id=ident,lesson=lesson,status='active',revision=0,questions=questions,cards=cards,
                selection=selection.selection_summary(questions,records),eligible=eligible,
                needed=(len(questions)*policy['pass_percent']+99)//100,last=None,result=None,opened_at=s.now())


def current(run):
    return next((q for q in run['questions'] if not q['done']),None)


def scores(run):
    questions=run['questions']
    total=len(questions)
    return dict(total=total,needed=run.get('needed',REQUIRED),done=sum(q['done'] for q in questions),
                correct=sum(q['first'] is True for q in questions))


def public_round(run):
    if not run:
        return None
    result={k:run[k] for k in ('id','lesson','status','revision','last','result')}
    if 'selection' in run:
        result['selection']=run['selection']
    result.update(scores(run),item=None)
    if run['status']!='active':
        return result
    question=current(run)
    kind=question['kind']
    result['game']=GAME_NAMES[kind]
    item=dict(id=question['id'],kind=kind)
    if question.get('review'):
        item['review']=True
    if kind=='match':
        cleared={card for q in run['questions'] if q['kind']=='match' and q['done'] for card in (q['en'],q['answer'])}
        item['cards']=[c for c in run['cards'] if c['id'] not in cleared]
    elif kind=='spell':
        item.update(clue=question['clue'],slots=question['slots'])
    elif kind=='phrase':
        item.update(clue=question['clue'],options=question['options'])
    else:
        placed=question['placed']
        item.update(clue=question['clue'],slots=len(question['answer']),placed=placed,
                    options=[o for o in question['options'] if not any(o['id']==p['id'] for p in placed)])
    result['item']=item
    return result


def plan(book,lessons,progress,balance=None):
    upcoming=next_lesson(lessons,progress)
    coverage=editions.coverage(book,len(lessons))
    units={}
    for row in lessons:
        unit=units.setdefault(row['unit_id'],dict(id=row['unit_id'],number=row['unit_no'],title=row['unit_title'],lessons=[]))
        passed=progress['passed'].get(row['id'])
        status='passed' if passed else 'current' if upcoming and upcoming['id']==row['id'] else 'locked'
        unit['lessons'].append(dict(id=row['id'],number=row['lesson_no'],title=row['title'],status=status,record=passed))
    last_unit=next(reversed(units),None)
    for unit in units.values():
        unit['done']=sum(row['status']=='passed' for row in unit['lessons'])
        unit['total']=len(unit['lessons'])
        # Only formal checkpoint passes affect the stars. Review does not gate the route.
        provisional=coverage['partial'] and unit['id']==last_unit
        complete=unit['done']==unit['total'] and not provisional
        current_unit=upcoming['unit_id']==unit['id'] if upcoming else provisional
        unit['star_count']=2 if complete else 1 if unit['done'] else 0
        unit['status']='passed' if complete else 'current' if current_unit else 'locked'
    total=sum(book['counts'].values())
    profile=s.profile() if balance is None else None
    coins=COINS * (2 if profile and profile['member_until'] > s.now() else 1)
    return dict(book=editions.public(book),units=list(units.values()),next=upcoming,
                study=study_summary(progress, len(lessons), s.get('course_review',book['id'],{})) if balance is None else None,
                done=sum(row['id'] in progress['passed'] for row in lessons),total=len(lessons),coverage=coverage,reward=dict(coins=coins,xp=XP),
                rules=dict(total=total,needed=(total*book['pass_percent']+99)//100,pass_percent=book['pass_percent'],variable=bool(book['optional'])),
                round=public_round(progress['run']),balance=profile['balance'] if balance is None else balance)


@preview.get('/course-map')
def guest_course_map():
    """Browse the structure of the local course without opening a round."""
    with database() as conn:
        books=editions.bookshelf(conn)
        require(books,'COURSE_ROUTE_NOT_READY','暂时没有可闯关的教材。',404)
        wanted=request.args.get('book')
        book=next((b for b in books if b['id']==wanted),books[0])
        course=plan(book,catalog(conn,book['id']),dict(passed={},run=None),balance=0)
        return jsonify(books=[editions.public(b) for b in books],course=course)


def adjudicate(run,body):
    question=current(run)
    kind=question['kind']
    wire={'match':'cards','spell':'text','phrase':'choice','sentence':'choice'}[kind]
    s.check(body['action']==kind and set(body)=={'revision','action',wire})
    value=body[wire]
    advanced=True
    if kind=='match':
        s.check(len(value)==2)
        left,right=value
        remaining=[q for q in run['questions'] if q['kind']==kind and not q['done']]
        question=next((q for q in remaining if q['en']==left),None)
        s.check(question and any(q['answer']==right for q in remaining))
        correct=question['answer']==right
    elif kind=='spell':
        s.check(re.fullmatch(r'[A-Za-z]{2,24}',value))
        correct=normal(value)==question['answer']
    else:
        item=next((option for option in question['options'] if option['id']==value),None)
        s.check(item)
        if kind=='phrase':
            correct=value==question['answer']
        else:
            placed=question['placed']
            s.check(not any(tile['id']==value for tile in placed))
            correct=item['label']==question['answer'][len(placed)]
            if correct:
                placed.append(item)
                advanced=len(placed)==len(question['answer'])
    if question['first'] is None and (not correct or advanced):
        question['first']=correct
    if correct and advanced:
        question['done']=True
    run['revision']+=1
    run['last']=dict(kind=kind,verdict='correct' if correct and advanced else 'placed' if correct else 'incorrect')
    if correct and advanced:
        run['last']['line']=question.get('line', question['answer'])
        run['last']['meaning']=question['clue']


def unit_progress(book, lessons, progress):
    current = next_lesson(lessons, progress) or lessons[-1]
    unit = [lesson for lesson in lessons if lesson['unit_id'] == current['unit_id']]
    done = sum(lesson['id'] in progress['passed'] for lesson in unit)
    number = current['unit_no']
    # Unit counts reset on promotion. The home action follows the whole book.
    mission = progress.get('mission') or {}
    started = bool(progress['passed'] or progress.get('run') or mission.get('passed') or mission.get('attempts') or mission.get('practice'))
    return dict(label=book['unit_labels'].get(str(number)) or f'Unit {number}',
                done=done, total=len(unit), started=started)


@endpoint('GET','/course-route-books')
def course_route_books():
    with material() as conn:
        books=editions.bookshelf(conn)
        selected=editions.book_choice(books)
        current = request.args.get('current') == '1'
        result=dict(items=[editions.public(book) for book in books if not current or book['id']==selected],selected=selected)
        if request.args.get('progress')=='1':
            book=next((book for book in books if book['id']==selected),None)
            result['progress']=unit_progress(book,catalog(conn,selected),state(selected)) if book else None
    if selected and request.args.get('catalogue') == '1':
        from .course_missions import mission_menu
        requested = request.args.get('book')
        target = requested if any(row['id']==requested for row in books) else selected
        result['catalogue'] = mission_menu(target, 'catalogue')
    return result


@endpoint('POST','/course-route-books/selection')
def select_course_book(body):
    with material() as conn:
        book=editions.book_policy(conn,body['book_id'])
    editions.choose(book['id'])
    return dict(selected=book['id'],book=editions.public(book))


@endpoint('GET','/course-route/{book}')
def view_course_route(book):
    with material() as conn:
        return plan(editions.book_policy(conn,book),catalog(conn,book),state(book))


@endpoint('POST','/course-route/{book}/rounds')
def start_course_route(body,book):
    progress=state(book)
    with material() as conn:
        policy=editions.book_policy(conn,book)
        lessons=catalog(conn,book)
        lesson=next_lesson(lessons,progress)
        s.check(lesson and body['lesson_id']==lesson['id'],'CHAPTER_LOCKED',409)
        run=progress['run']
        s.check(run and run['lesson']['id']==lesson['id'] and run['status']=='active','MISSION_REQUIRED',409)
        return plan(policy,lessons,progress)


def settle_checkpoint(policy, lessons, progress, lesson, record, result):
    upcoming=next_lesson(lessons,progress)
    s.check(upcoming and upcoming['id']==lesson['id'],'STALE_REVISION',409)
    profile=s.profile()
    previous=growth(profile['xp'])
    coins=COINS * (2 if profile['member_until'] > s.now() else 1)
    money(profile,coins,f'course-route:{policy["id"]}:{lesson["lesson_no"]}')
    profile['xp']+=XP
    updated=growth(profile['xp'])
    s.save_profile(profile)
    progress['passed'][lesson['id']]=dict(coin=coins,xp=XP,at=s.now(),**record)
    nxt=next_lesson(lessons,progress)
    complete_edition=not editions.coverage(policy,len(lessons))['partial']
    result.update(coins=coins,xp=XP,next=nxt,book_complete=nxt is None and complete_edition,
                  growth=dict(before_level=previous['level'],**updated),
                  unit_complete=lesson['unit_id']!=nxt['unit_id'] if nxt else complete_edition)
    awards=[]
    if result['unit_complete']:
        awards.append(companion.grant(companion.FIRST_UNIT,policy,unit_title=lesson['unit_title']))
    if result['book_complete']:
        awards.append(companion.grant(companion.BADGE,policy))
    if any(awards):
        result['companion_awards']=[award for award in awards if award]


@endpoint('POST','/course-route/{book}/rounds/{identifier}/actions')
def act_course_route(body,book,identifier):
    progress=state(book)
    run=progress['run']
    s.check(run and identifier==run['id'],'NOT_FOUND',404)
    s.check(run['status']=='active' and body['revision']==run['revision'],'STALE_REVISION',409)
    adjudicate(run,body)
    if not current(run) or run['revision']>=MAX_ACTIONS:
        tally=scores(run)
        passed=tally['done']==tally['total'] and tally['correct']>=tally['needed']
        result=dict(**tally,passed=passed,coins=0,xp=0,unit_complete=False,book_complete=False,next=None,
                    reason=None if passed else 'accuracy' if tally['done']==tally['total'] else 'limit')
        if passed:
            with material() as conn:
                policy=editions.book_policy(conn,book)
                lessons=catalog(conn,book)
            settle_checkpoint(policy,lessons,progress,run['lesson'],tally,result)
        run.update(status='passed' if passed else 'failed',result=result,closed_at=s.now())
        selection.remember(progress,run)
    s.put(RECORD,book,progress)
    return dict(round=public_round(run),balance=s.profile()['balance'])
