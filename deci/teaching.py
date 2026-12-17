"""Opt-in recommendations. Sharing a link never gives teachers access to a learner."""
from datetime import date, timedelta

from flask import g

from ext import db
from . import store as s
from .api import endpoint
from .identity import Learner
from .learning_activity import day, EVENT

DIRECTORY = 'teaching:directory'
R = s.DeciRecord


def learner_records():
    # Match both leading PK columns (owner, kind) instead of scanning large course payloads.
    return R.owner.in_(db.select('learner:' + db.cast(Learner.id, db.String)).where(Learner.id > 0))


def accepted_rows(teacher=None):
    query = db.select(R.owner, R.value).where(learner_records(), R.kind == 'teacher_accept')
    if teacher:
        query = query.where(R.value['teacher'].as_string() == teacher)
    return db.session.execute(query).all()


def engagement(rows):
    """Count distinct recipients with a verified completion within seven days of accepting."""
    if not rows:
        return set()
    from sqlalchemy.orm import aliased
    action = aliased(R)
    start = R.value['at'].as_integer()
    stamp = action.value['at'].as_integer()
    return set(db.session.scalars(db.select(R.owner).join(
        action, (action.owner == R.owner) & (action.kind == EVENT)
    ).where(R.kind == 'teacher_accept', R.owner.in_([owner for owner, _ in rows]),
            stamp >= start, stamp < start + 7*86400).distinct()))


@endpoint('GET', '/teaching')
def teaching_summary():
    rows = accepted_rows(g.owner)
    # Suppress learning counts for small groups.
    return dict(code=s.get('teacher_link', 'code'), joined=bool(s.get('teacher_accept', 'one')),
                accepted=len(rows), activated=len(engagement(rows)) if len(rows) >= 5 else None)


@endpoint('POST', '/teaching/share')
def teaching_link(body):
    code = s.get('teacher_link', 'code')
    if body['enabled'] and not code:
        code = s.uid()
        s.put('teacher_key', code, g.owner, owner=DIRECTORY)
        s.put('teacher_link', 'code', code)
        s.put('teacher_created', 'first', s.get('teacher_created', 'first', dict(at=s.now())))
    elif not body['enabled'] and code:
        db.session.delete(s.row('teacher_key', code, owner=DIRECTORY))
        db.session.delete(s.row('teacher_link', 'code'))
        code = None
    return dict(code=code)


def inviter(body):
    teacher = s.get('teacher_key', body['code'], owner=DIRECTORY)
    return [teacher] if teacher else []


@endpoint('POST', '/teaching/accept', related_owners=inviter)
def teaching_accept(body):
    teachers = inviter(body)
    existing = s.get('teacher_accept', 'one')
    s.check(teachers and teachers[0] != g.owner and (not existing or existing['teacher'] == teachers[0]),
            'TEACHER_LINK', 409)
    if not existing:
        s.put('teacher_accept', 'one', dict(teacher=teachers[0], at=s.now()))
    return dict(joined=True)


@endpoint('POST', '/teaching/leave')
def teaching_leave(body):
    row = s.row('teacher_accept', 'one')
    if row:
        db.session.delete(row)
    return dict(joined=False)


def retention(offset, excluded):
    """Mature first-activity cohorts, with a full Shanghai calendar day to return."""
    from sqlalchemy.orm import aliased
    today = date.fromisoformat(day())
    entry = R.value['day'].as_string()
    first = db.select(R.owner, db.func.min(entry).label('start')).where(
        learner_records(), R.kind == EVENT, ~R.owner.in_(excluded)).group_by(R.owner).subquery()
    activity = aliased(R)
    starts = {str(today - timedelta(days=i)): str(today - timedelta(days=i-offset))
              for i in range(offset+1, offset+31)}
    result = db.session.execute(db.select(first.c.owner, first.c.start, activity.value['day'].as_string())
        .outerjoin(activity, (activity.owner == first.c.owner) & (activity.kind == EVENT) &
                   activity.value['day'].as_string().in_(list(starts.values())))
        .where(first.c.start.in_(list(starts))).distinct())
    cohort, returned = set(), set()
    for owner, start, active in result:
        cohort.add(owner)
        if starts[start] == active:
            returned.add(owner)
    return dict(offset=offset, eligible=len(cohort), returned=len(returned),
                rate=round(len(returned) * 100 / len(cohort), 1) if cohort else None)
