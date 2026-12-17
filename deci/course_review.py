"""Optional review of passed curriculum lessons. Does not write course progress or rewards."""

from datetime import date, timedelta
from random import Random
import re
from flask import request

from . import store as s
from .accounts import day
from .api import endpoint
from . import companion_growth as companion
from .course_route_books import book_policy
from .course_approval import filter_active
from .course_fireworks import gloss_keys
from .course_practice import normal
from .course_route import catalog, material, materialize, question_pools, state
from .course_route_selection import SKILLS, question_key
from .course_progress import record_skill
from .learning_activity import stamp_event

RECORD='course_review'
MODES=('wrong','unseen','due')
INTERVALS=(1,3,7)
LIMIT=6


def plus_days(stamp,days):
    return (date.fromisoformat(stamp)+timedelta(days=days)).isoformat()


def reviewed(book):
    review = s.get(RECORD,book,dict(memory={},rounds={}))
    rounds = review['rounds']
    filter_active(book,[(rounds,key) for key in rounds])
    return review


def reopen_misses(book, words, today):
    """A missed word returns to error practice even midway through its review cycle."""
    misses = {word['line'].casefold() for word in words if not word['correct']}
    if not misses:
        return
    review = reviewed(book)
    changed = False
    for memory in review['memory'].values():
        for record in memory.values():
            if record.get('word') in misses and not record['wrong']:
                record.update(step=0,wrong=True,confirmed=False,next_day=None,last_day=today)
                changed = True
    if changed:
        s.put(RECORD, book, review)


def recognition_foils(target,cards):
    target_aliases={normal(w) for w in target['line'].split('/')}
    target_meanings=gloss_keys(target['clue'])
    found=[]
    for q in cards:
        if target_aliases & {normal(w) for w in q['line'].split('/')}:
            continue
        label=q['clue']
        if label!=target['clue'] and not gloss_keys(label)&target_meanings and label not in found:
            found.append(label)
    return found


def review_scope(fields):
    lesson,unit=fields.get('lesson_id'),fields.get('unit_id')
    s.check(not (lesson and unit))
    return ('id',lesson) if lesson else ('unit_id',unit) if unit else None


def round_key(mode,scope):
    return mode if not scope else s.digest([mode,*scope])


def inventory(book,progress,review,today,scope=None):
    queues={mode:[] for mode in MODES}
    future=[]
    completed=0
    with material() as conn:
        lessons=catalog(conn,book)
        for lesson in lessons:
            lid=lesson['id']
            passed=progress['passed'].get(lid)
            if not passed or scope and lesson[scope[0]]!=scope[1]:
                continue
            completed+=1
            learned=progress.get('history',{}).get(lid,{}).get('records',{})
            memory=review['memory'].get(lid,{})
            pools=question_pools(conn,lesson)
            seen=set()
            for kind in SKILLS:
                for raw in pools[kind]:
                    key=question_key(raw)
                    if key in seen:
                        continue
                    seen.add(key)
                    q=dict(**raw,key=key,lesson_no=lesson['lesson_no'],unit_no=lesson['unit_no'],lesson_id=lid)
                    if kind=='match':
                        foils=recognition_foils(raw,pools['match'])
                        if not foils:
                            continue
                        q['foils']=foils
                    base=learned.get(key)
                    record=memory.get(key)
                    if record is None and base is not None:
                        record=dict(wrong=base['due'],step=0,
                                    next_day=None if base['due'] else plus_days(day(passed['at']),INTERVALS[0]),
                                    last_day=day(passed['at']))
                    if record is None:
                        queues['unseen'].append(q)
                    elif record['wrong']:
                        queues['wrong'].append(dict(**q,review_record=record))
                    elif record['next_day']:
                        if record['next_day']<=today:
                            queues['due'].append(dict(**q,review_record=record))
                        else:
                            future.append(record['next_day'])
    queues['due'].sort(key=lambda q:q['review_record']['next_day'])
    queues['wrong'].sort(key=lambda q:q['review_record']['last_day'])
    return queues,min(future,default=None),completed


def roll_plan(book,progress,review,today,scope=None):
    queues,next_date,completed=inventory(book,progress,review,today,scope)
    groups={}
    for mode in MODES:
        run=review['rounds'].get(round_key(mode,scope))
        groups[mode]=dict(count=len(queues[mode]),active=public(run) if run and run['state']=='active' else None)
    return dict(day=today,next_date=next_date,intervals=list(INTERVALS),max_items=LIMIT,passed=completed,groups=groups)


def make_session(mode,queue):
    ident=s.uid()
    rng=Random(ident)
    cards=[]
    for q in queue[:LIMIT]:
        q=dict(q)
        if q['kind']=='match':
            q['labels']=[q['clue'],*rng.sample(q['foils'],min(3,len(q['foils'])))]
            q.pop('foils')
        q=materialize(q,rng)
        if q['kind']=='match':
            q['answer']=next(o['id'] for o in q['options'] if o['label']==q['clue'])
        q['id']=s.uid()
        cards.append(q)
    return dict(id=ident,mode=mode,revision=0,state='active',index=0,cards=cards,feedback=None,results=[])


def public(run):
    view={k:run[k] for k in ('id','mode','revision','state','feedback')}
    graded=run['results']
    view.update(total=len(run['cards']),answered=len(graded),correct=sum(row['correct'] for row in graded),item=None)
    if run.get('companion_award'):
        view['companion_award']=run['companion_award']
    if run['state']=='active' and not run['feedback']:
        q=run['cards'][run['index']]
        kind=q['kind']
        item={k:q[k] for k in ('id','kind','lesson_no','unit_no')}
        item['prompt']=q['line'] if kind=='match' else q['clue']
        if kind=='spell':
            item['slots']=q['slots']
        elif kind=='sentence':
            placed=q['placed']
            item.update(slots=len(q['answer']),placed=placed,
                        options=[o for o in q['options'] if not any(t['id']==o['id'] for t in placed)])
        else:
            item['options']=q['options']
        view['item']=item
    return view


def answer(q,body):
    kind=q['kind']
    if kind=='spell':
        s.check(set(body)=={'action','revision','text'} and re.fullmatch(r'[A-Za-z]{2,24}',body['text']))
        return normal(body['text'])==q['answer']
    s.check(set(body)=={'action','revision','choice'})
    option=next((o for o in q['options'] if o['id']==body['choice']),None)
    s.check(option)
    if kind!='sentence':
        return option['id']==q['answer']
    placed=q['placed']
    s.check(not any(o['id']==option['id'] for o in placed))
    if option['label']!=q['answer'][len(placed)]:
        return False
    placed.append(option)
    return True if len(placed)==len(q['answer']) else None


def schedule(mode,q,correct,today):
    if not correct:
        return dict(wrong=True,last_day=today,step=0,next_day=None)
    step=q['review_record']['step']+1 if mode=='due' else 0
    return dict(wrong=False,last_day=today,step=step,
                next_day=plus_days(today,INTERVALS[step]) if step<len(INTERVALS) else None)


@endpoint('GET','/course-route/{book}/review')
def course_review_view(book):
    return roll_plan(book,state(book),reviewed(book),day(),review_scope(request.args))


@endpoint('POST','/course-route/{book}/review/rounds')
def course_review_start(body,book):
    mode=body['mode']
    review=reviewed(book)
    scope=review_scope(body)
    key=round_key(mode,scope)
    run=review['rounds'].get(key)
    if not run or run['state']!='active':
        queues,_,_=inventory(book,state(book),review,day(),scope)
        s.check(queues[mode],'COURSE_REVIEW_EMPTY',409)
        if run and companion.passed_review(run) and not s.get(companion.RECORD,companion.FIRST_REVIEW):
            prior={}
            companion.history(prior,only=companion.FIRST_REVIEW)
            if prior:
                s.put(companion.RECORD,companion.FIRST_REVIEW,prior[companion.FIRST_REVIEW])
        run=make_session(mode,queues[mode])
        review['rounds'][key]=run
        s.put(RECORD,book,review)
    return public(run)


@endpoint('POST','/course-route/{book}/review/rounds/{identifier}/actions')
def course_review_act(body,book,identifier):
    review=reviewed(book)
    run=next((r for r in review['rounds'].values() if r['id']==identifier),None)
    s.check(run,'NOT_FOUND',404)
    s.check(run['state']=='active' and body['revision']==run['revision'],'STALE_REVISION',409)
    if body['action']=='next':
        s.check(set(body)=={'action','revision'} and run['feedback'])
        run['index']+=1
        run['feedback']=None
        if run['index']==len(run['cards']):
            run['state']='completed'
            run['closed_at']=s.now()
            fresh = [r for r in run['results'] if not r.get('previously_reviewed')]
            stamp_event(s.profile(), 'review', run['id'], run['closed_at'],
                        correct=sum(r['correct'] for r in fresh), total=len(fresh),
                        observed=len(fresh), book_id=book, auto_attendance=False)
            if companion.passed_review(run) and not s.get(companion.RECORD,companion.FIRST_REVIEW):
                with material() as conn:
                    policy=book_policy(conn,book)
                award=companion.grant(companion.FIRST_REVIEW,policy)
                if award:
                    run['companion_award']=award
    else:
        s.check(not run['feedback'])
        q=run['cards'][run['index']]
        correct=answer(q,body)
        if correct is not None:
            today=day()
            record=schedule(run['mode'],q,correct,today)
            memory=review['memory'].setdefault(q['lesson_id'],{})
            current=memory.get(q['key'])
            # Two scopes may have opened the same question. Only the first answer
            # may advance a particular scheduled review or reset its interval.
            stale = current is not None and current != q.get('review_record')
            if stale:
                record=current
            else:
                tested=run['mode']=='due' or bool((current or {}).get('tested'))
                if q['kind'] in ('match','spell'):
                    record.update(word=q.get('line',q['answer']).casefold(), tested=tested,
                                  confirmed=correct and record['step']==len(INTERVALS))
                if run['mode']=='due':
                    skill='recognize' if q['kind']=='match' else q['kind']
                    record_skill(review,skill,int(correct),1,today)
                    if q['kind'] in ('match', 'spell') and q['review_record']['last_day'] < today:
                        s.put('recall_evidence', [book, q['lesson_id'], q['key'], today],
                              dict(day=today, word=record['word'], skill=skill, correct=correct,
                                   gap=(date.fromisoformat(today)-date.fromisoformat(q['review_record']['last_day'])).days,
                                   confirmed=record['confirmed']))
                memory[q['key']]=record
            run['feedback']=dict(correct=correct,en=q.get('line',q['answer']),zh=q['clue'],next_date=record['next_day'],
                                 previously_reviewed=stale,cycle_done=correct and record['step']==len(INTERVALS))
            run['results'].append(run['feedback'])
    run['revision']+=1
    s.put(RECORD,book,review)
    return public(run)
