"""Permanent learning milestones for Xiaode, separate from levels and the wallet."""

from . import store as s
from .api import endpoint


RECORD='companion_growth'
FIRST_UNIT='first-unit'
FIRST_REVIEW='first-due-review'
BADGE='book-badge'

FIXED={
    FIRST_UNIT:dict(title='树屋叶灯',description='首次通完任意教材的一个单元'),
    FIRST_REVIEW:dict(title='小得欢呼',description='首次完成一组到期复测，正确率至少 80%'),
}


def fact(kind,book,at,unit_title=None):
    item=dict(id=f'book:{book["id"]}' if kind==BADGE else kind,kind=kind,book_id=book['id'],
              book_title=book['title'],at=at,unit_title=unit_title)
    if kind==BADGE:
        return {**item,'title':'全册纪念徽章','description':'完成 '+book['title']+' 全部正式关卡'}
    return {**item,**FIXED[kind]}


def grant(kind,book,*,unit_title=None):
    """Called inside the same owner-locked write as the qualifying receipt."""
    candidate=fact(kind,book,s.now(),unit_title)
    if s.get(RECORD,candidate['id']):
        return None
    prior={}
    if did_formal_practice():
        history(prior,only=candidate['id'])
    if candidate['id'] in prior:
        s.put(RECORD,candidate['id'],prior[candidate['id']])
        return None
    return s.put(RECORD,candidate['id'],candidate)


def passed_review(run):
    return (run['mode']=='due' and run['state']=='completed' and bool(run['cards'])
            and sum(bool(row['correct']) for row in run['results'])*100>=80*len(run['cards']))


def did_formal_practice():
    return any(route.get('passed') for route in s.records('course_formal_route'))


def history(earned,only=None):
    """Recover older earned facts without changing old receipts or inferring lost review runs."""
    from .course_lab import database, PilotError
    from .course_route_books import bookshelf
    from .course_route import catalog, state
    from .course_review import reviewed

    def add_prior(candidate):
        old=earned.get(candidate['id'])
        if not old or (candidate['at'] is not None and (old['at'] is None or candidate['at']<old['at'])):
            earned[candidate['id']]=candidate

    seek_unit=only in (None,FIRST_UNIT) and FIRST_UNIT not in earned
    seek_review=only in (None,FIRST_REVIEW) and FIRST_REVIEW not in earned
    try:
        with database() as conn:
            for book in bookshelf(conn):
                badge_id=f'book:{book["id"]}'
                seek_badge=only in (None,badge_id) and badge_id not in earned
                passed=state(book['id'])['passed'] if seek_unit or seek_badge else {}
                if passed:
                    groups={}
                    lessons=catalog(conn,book['id'])
                    if seek_unit:
                        for lesson in lessons:
                            groups.setdefault(lesson['unit_id'],[]).append(lesson)
                        for rows in groups.values():
                            if all(row['id'] in passed for row in rows):
                                add_prior(fact(FIRST_UNIT,book,max(passed[row['id']]['at'] for row in rows),rows[0]['unit_title']))
                    if seek_badge and lessons and all(lesson['id'] in passed for lesson in lessons):
                        add_prior(fact(BADGE,book,max(passed[lesson['id']]['at'] for lesson in lessons)))
                if seek_review:
                    last=reviewed(book['id'])['rounds'].get('due')
                    if last and passed_review(last):
                        add_prior(fact(FIRST_REVIEW,book,last.get('closed_at')))
    except PilotError:
        # Previously issued permanent awards are still available without the content library.
        pass


def snapshot():
    earned={item['id']:item for item in s.records(RECORD)}
    if did_formal_practice():
        history(earned)
    milestones=[{**item,**earned.get(kind,{}),'id':kind,'earned':kind in earned} for kind,item in FIXED.items()]
    badges=sorted((row for row in earned.values() if row['kind']==BADGE),key=lambda row:(row['at'] or 0,row['id']))
    return dict(milestones=milestones,badges=badges,leaf_lamp=FIRST_UNIT in earned,cheer=FIRST_REVIEW in earned)


@endpoint('GET','/companion/growth')
def companion_growth_view():
    return snapshot()
