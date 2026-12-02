"""Server-authoritative timed exams and comparable, per-edition final scores."""
import re
import time
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from unicodedata import normalize

from sqlalchemy import func
from sqlalchemy.orm import selectinload

from deyan.bank_content import is_graded, mark
from deyan.exam_import import text, walk_blocks
from deyan.models import BankParticipation, CourseAttempt, Learner, TimedExam, TimedExamTotal, WritingAssessment
from deyan.writing_ai import writing_spec
from ext import db

POINTS = re.compile(r'每\s*(?:小\s*)?题\s*([0-9]{1,2}(?:\s*\.\s*[0-9])?)\s*分')


def now_ms():
    return time.time_ns()//1_000_000


def exam_paper(entry):
    return bool(entry and entry.category in ('exam','mock'))


def timed_eligible(entry, content):
    return bool(exam_paper(entry) and content.get('kind')=='综合卷' and content.get('questions')
                and (content.get('paper_based') or (entry.category=='exam' and content.get('exam_material'))))


def bucket(label):
    for prefix in ('听力第一节','听力第二节','阅读理解'):
        if label.startswith(prefix):
            return prefix
    return label


def score_scheme(content):
    if content.get('paper_based'):
        return dict(weights={}, maximum=0, written={}, final_maximum=0, original=False, keyed=0, count=0, ready=False)
    objective = {q['number']:q for q in content['questions'] if q.get('type','choice')!='written'}
    expected, weights = {}, {}
    for group in content['exam_material']:
        category = bucket(group['label'])
        for number in range(group['first'],group['last']+1):
            if number in objective:
                expected[number] = category
        if category not in weights:
            for block in walk_blocks(group['blocks']):
                if match := POINTS.search(normalize('NFKC',text(block))):
                    points = int(Decimal(''.join(match[1].split()))*10)
                    if points > 0:
                        weights[category] = points
                    break
    original = bool(objective) and all(weights.get(expected.get(n)) for n in objective)
    assigned = {n:weights[expected[n]] if original else 10 for n in objective}
    keyed = sum(is_graded(q) for q in objective.values())
    written = {q['number']:writing_spec(content,q['number'])[2] for q in content['questions'] if q.get('type')=='written'}
    return {'weights':assigned,'maximum':sum(assigned.values()),'written':written,
            'final_maximum':sum(assigned.values())+sum(written.values())*10,'original':original,'keyed':keyed,
            'count':len(objective),'ready':bool(objective) and keyed==len(objective)}


def record_total(sitting, attempt, reviews=()):
    if sitting.score_units is None:
        return
    content = sitting.edition.content
    reviews = {item['number']:item['score'] for item in reviews}
    written = 0
    for q,answer in zip(content['questions'],attempt.answers):
        if q.get('type')!='written' or not answer or not answer.strip():
            continue  # Blank writing responses earn zero, not a pending score.
        maximum = writing_spec(content,q['number'])[2]
        points = reviews.get(q['number'])
        if type(points) is not int or not 0<=points<=maximum:
            return
        written += points*10
    final = db.session.get(TimedExamTotal,sitting.id)
    if final is None:
        final = TimedExamTotal(sitting_id=sitting.id)
        db.session.add(final)
    final.score_units = sitting.score_units+written


def restore_exam_totals():
    cursor = ''
    while True:
        batch = db.session.execute(db.select(TimedExam,CourseAttempt,WritingAssessment)
            .join(CourseAttempt,CourseAttempt.id==TimedExam.attempt_id)
            .outerjoin(WritingAssessment,WritingAssessment.attempt_id==CourseAttempt.id)
            .outerjoin(TimedExamTotal,TimedExamTotal.sitting_id==TimedExam.id)
            .where(TimedExamTotal.sitting_id.is_(None),TimedExam.id>cursor,TimedExam.score_units.is_not(None))
            .order_by(TimedExam.id).limit(100)).all()
        if not batch:
            break
        cursor = batch[-1][0].id
        for sitting, attempt, review in batch:
            record_total(sitting,attempt,(review.reviews or ()) if review else ())
        db.session.commit()


def close_exam(sitting, timestamp, public):
    """Called with the sitting locked; deadline values never use a client clock."""
    if sitting.attempt_id is not None:
        return sitting.attempt_id
    questions = sitting.edition.content['questions']
    answers = sitting.answers if sitting.answers is not None else [None if q.get('type','choice')=='choice' else '' for q in questions]
    graded = [mark(q,answer) for q,answer in zip(questions,answers)]
    attempt = CourseAttempt(learner_id=sitting.learner_id,edition_id=sitting.edition_id,nonce=sitting.id,
                            answers=answers,score=sum(m is True for m in graded) if any(is_graded(q) for q in questions) else None)
    db.session.add(attempt)
    db.session.flush()
    sitting.finished_ms = min(sitting.deadline_ms,max(sitting.started_ms,timestamp))
    sitting.elapsed_ms = sitting.finished_ms-sitting.started_ms
    sitting.timed_out = timestamp>=sitting.deadline_ms
    sitting.attempt_id = attempt.id
    sitting.answers = None
    scheme = score_scheme(sitting.edition.content)
    if scheme['ready']:
        sitting.score_units = sum(scheme['weights'].get(q['number'],0) for q,correct in zip(questions,graded) if correct is True)
        record_total(sitting,attempt)
    db.session.add(BankParticipation(attempt_id=attempt.id,public_at_submit=public,shared=False))
    return attempt.id


def close_elapsed(course_id, timestamp):
    expired = db.session.scalars(db.select(TimedExam).where(TimedExam.course_id==course_id,
        TimedExam.attempt_id.is_(None),TimedExam.deadline_ms<=timestamp).order_by(TimedExam.id)
        .limit(50).with_for_update()).all()
    for sitting in expired:
        close_exam(sitting,timestamp,True)
    if expired:
        db.session.commit()


def board_query(course_id, edition_id, learner_id):
    eligible = db.select(TimedExam.id,TimedExam.learner_id,TimedExam.started_ms,TimedExam.elapsed_ms,
                         TimedExam.attempt_id,TimedExamTotal.score_units
                         ).join(TimedExamTotal,TimedExamTotal.sitting_id==TimedExam.id).where(
                             TimedExam.course_id==course_id,TimedExam.edition_id==edition_id)
    candidates = eligible.add_columns(func.row_number().over(partition_by=TimedExam.learner_id,
                    order_by=(TimedExamTotal.score_units.desc(),TimedExam.id)).label('best')
                    ).where(TimedExam.listed.is_(True)).subquery()
    ranked = db.select(candidates,
                       func.rank().over(order_by=candidates.c.score_units.desc()).label('position')
                       ).where(candidates.c.best==1).subquery()
    mine = db.session.execute(db.select(ranked).where(ranked.c.learner_id==learner_id)).first()
    query = db.select(ranked,Learner).join(Learner,Learner.id==ranked.c.learner_id).options(
        selectinload(Learner.personal_profile)).order_by(ranked.c.position,ranked.c.learner_id)
    return query,mine


def duration_label(millis):
    seconds = max(0,millis//1000)
    minutes, seconds = divmod(seconds,60)
    hours, minutes = divmod(minutes,60)
    return f'{hours:02d}:{minutes:02d}:{seconds:02d}' if hours else f'{minutes:02d}:{seconds:02d}'


def china_time(millis):
    return datetime.fromtimestamp(millis/1000,timezone(timedelta(hours=8))).strftime('%Y-%m-%d %H:%M:%S')


def points_label(units):
    return f'{Decimal(units)/10:f}'
