"""Editorial drafts and immutable editions used for learning and marking."""
import hashlib
import json
import secrets
from datetime import timedelta
from functools import lru_cache
from pathlib import Path

import click
from flask import current_app
from sqlalchemy import or_

from ext import db
from deyan.bank_content import MAX_QUESTIONS, is_graded
from deyan.models import BankEntry, Course, CourseEdition, OperatorInvite, utcnow

TRACKS = ('初中英语', '高中英语')
STAGES = {'junior': TRACKS[0], 'senior': TRACKS[1]}
EXAM_STAGES = {**STAGES, 'cet4': '大学英语四级', 'cet6': '大学英语六级', 'postgraduate': '考研英语'}
WORD_STAGES = {**EXAM_STAGES, 'scenarios': '场景英语'}
PACK_NAMES = {'junior': '初中课程包', 'senior': '高中课程包'}
GRADES = ('七年级', '八年级', '九年级')
SCHOOL_TRACKS = (*TRACKS, '高考英语')
PRACTICE_TRACKS = (*SCHOOL_TRACKS, *(name for key,name in EXAM_STAGES.items() if key not in STAGES))
SCHOOL_AUDIO = {25: '校园读书会 · 活动通知'}
KINDS = ('阅读', '词汇', '听力', '语法', '完形填空', '段落匹配', '写作', '翻译')
WRITTEN = ('写作', '翻译')
SEED = Path(__file__).with_name('seeds') / 'courses.json'


def track_label(track):
    return '高中英语' if track == '高考英语' else track


def track_values(track):
    return ('高中英语', '高考英语') if track_label(track) == '高中英语' else (track,)


def stage_for(content):
    track = track_label(content['track'])
    return next((key for key,name in EXAM_STAGES.items() if name==track),'senior')


def empty_course():
    return dict(title='', track=TRACKS[0], kind=KINDS[0], intro='', material='', reference='',
                questions=[], audio_ids=[])


def read_draft(form):
    """Keep the submitted positions paired even if questions were deleted or reordered."""
    data = {name: form.get(name, '').strip() for name in
            ('title', 'track', 'kind', 'intro', 'material', 'reference')}
    questions = []
    for row in form.getlist('question_row'):
        if not row.isdecimal() or len(row) > 6:
            raise ValueError('题目编号无效，请刷新后再试。')
        prefix = 'q_' + row + '_'
        choices = [line.strip() for line in form.get(prefix+'choices', '').splitlines() if line.strip()]
        fields = {k: form.get(prefix+k, '').strip() for k in ('stem', 'explanation')}
        correct = form.get(prefix+'answer', '')
        fields.update(options=choices, answer=int(correct)-1 if correct.isascii() and correct.isdecimal() and len(correct)<3 else -1)
        questions.append(fields)
    return dict(data, questions=questions, audio_ids=form.getlist('audio_ids'))


def validate(data, *, publishing=False):
    if not data['title'] or len(data['title']) > 120:
        raise ValueError('请填写课程名称，最多 120 字。')
    if data['track'] not in (PRACTICE_TRACKS if data.get('bank_format') else SCHOOL_TRACKS) or (data['kind'] not in KINDS and not (data.get('bank_format') and data['kind']=='综合卷')):
        raise ValueError('请选择有效的学段和题型。')
    if len(data['intro']) > 600 or max(len(data['material']), len(data['reference'])) > 40000:
        raise ValueError('导语限 600 字，材料和参考文本各限 40000 字。')
    if data.get('bank_format'):
        if data.get('archive_only') and data['kind']=='综合卷' and not data['questions'] and data['graded_count']==0:
            return
        if not 1 <= len(data['questions']) <= MAX_QUESTIONS or data['graded_count'] != sum(is_graded(q) for q in data['questions']):
            raise ValueError('请核对答题卡。')
        return
    if len(data['questions']) > 40:
        raise ValueError('每课最多可包含 40 道题。')
    if any(str(x) not in {str(i) for i in SCHOOL_AUDIO} for x in data['audio_ids']):
        raise ValueError('听力片段编号无效。')
    if not publishing:
        return
    if data['kind'] in WRITTEN:
        if not data['material'] or not data['reference'] or data['questions']:
            raise ValueError('写作和翻译课程需要任务材料及参考文本，请移除选择题。')
        return
    if not data['questions']:
        raise ValueError('请至少添加一道选择题，再发布课程。')
    for i, q in enumerate(data['questions'], 1):
        if not q['stem'] or not 2 <= len(q['options']) <= 26 or not 0 <= q['answer'] < len(q['options']):
            raise ValueError(f'第 {i} 题需要题干、2–26 个选项，以及有效的正确选项序号。')


@lru_cache(maxsize=1)
def archived_clips():
    path = Path(__file__).with_name('archive') / 'deyan-listening-clips.json'
    return json.loads(path.read_text(encoding='utf-8'))


def publish(course, operator_id=None):
    validate(course.draft, publishing=True)
    course.latest_number += 1
    course.pending = False
    # Claim the current edit version before assigning the next edition number.
    db.session.flush()
    edition = CourseEdition(course_id=course.id, number=course.latest_number,
                            content=course.draft, operator_id=operator_id)
    db.session.add(edition)
    db.session.flush()
    course.published_id = edition.id
    return edition


def visible_courses(learner_id):
    if learner_id is None:
        allowed = BankEntry.is_public & BankEntry.owner_id.is_(None)
    else:
        allowed = BankEntry.is_public | (BankEntry.owner_id == learner_id)
    return or_(~Course.bank.has(), Course.bank.has(allowed))


def recovered_topic_available():
    topic = CourseEdition.content['paper_topic'].as_string()
    source_id = CourseEdition.content['exam_source_id'].as_integer()
    blocked_source = db.select(BankEntry.course_id).where(
        BankEntry.course_id==source_id,BankEntry.blocked.is_(True)).correlate(CourseEdition).exists()
    return or_(topic.is_(None),~blocked_source)


def live_statement(learner_id=None):
    archive = CourseEdition.content['archive_only'].as_boolean()
    track = CourseEdition.content['track'].as_string()
    return db.select(CourseEdition).join(
        Course, (Course.published_id == CourseEdition.id) & (Course.id == CourseEdition.course_id)
    ).where(or_(track.in_(SCHOOL_TRACKS), track.in_(PRACTICE_TRACKS) & Course.bank.has() &
                  CourseEdition.content['bank_format'].as_boolean().is_(True)),visible_courses(learner_id),
            recovered_topic_available(),
            db.or_(archive.is_(None), archive.is_(False))).order_by(
        CourseEdition.published_at.desc(), CourseEdition.id.desc())


def seed_courses():
    records = json.loads(SEED.read_text(encoding='utf-8'))
    records.extend(json.loads(SEED.with_name('junior.json').read_text(encoding='utf-8')))
    records.extend(json.loads(SEED.with_name('senior_practice.json').read_text(encoding='utf-8')))
    present = {c.seed_key:c for c in db.session.scalars(db.select(Course).where(Course.seed_key.is_not(None)))}
    count = 0
    for row in records:
        if row['content']['track'] not in SCHOOL_TRACKS:
            continue
        content = dict(row['content'], track=track_label(row['content']['track']))
        course = present.get(row['key'])
        if course is None:
            course = Course(seed_key=row['key'], draft=content, latest_number=0)
            db.session.add(course)
            edition = publish(course)
            count += 1
        else:
            edition = db.session.get(CourseEdition, course.published_id) if course.published_id else None
        if edition and not course.bank and dict(edition.content, track=track_label(edition.content['track'])) == content:
            db.session.add(BankEntry(course=course, category='special', visibility='public', rights='original',
                                     source='得言原创教学材料'))
    for row in json.loads(SEED.with_name('bank_papers.json').read_text(encoding='utf-8')):
        if row['key'] in present:
            continue
        content = dict(empty_course(), **row['content'])
        content.update(bank_format=True, graded_count=sum(is_graded(q) for q in content['questions']))
        course = Course(seed_key=row['key'], draft=content, latest_number=0)
        db.session.add(course)
        publish(course)
        db.session.add(BankEntry(course=course, category=row['category'], visibility='public', rights='original',
                                 source='得言原创命题'))
        count += 1
    db.session.commit()
    return count


def invite_digest(code):
    return hashlib.sha256(code.strip().encode()).hexdigest()


def register_commands(app):
    @app.cli.command('seed-courses')
    def seed():
        """Import the reference curriculum once; preserve editorial changes."""
        click.echo(f'Imported {seed_courses()} courses.')

    @app.cli.command('invite-operator')
    def invite():
        """Create a single-use, 24-hour invitation in the local instance directory."""
        code = secrets.token_urlsafe(32)
        record = OperatorInvite(digest=invite_digest(code), expires_at=utcnow()+timedelta(hours=24))
        path = Path(current_app.instance_path) / 'operator-invite.txt'
        # Reissuing from this installation invalidates the previous invitation.
        if path.is_file():
            previous = db.session.get(OperatorInvite, invite_digest(path.read_text(encoding='utf-8')))
            if previous:
                previous.used = True
        db.session.add(record)
        db.session.commit()
        path.write_text(code+'\n', encoding='utf-8')
        click.echo(f'Invitation saved to {path}. Open /admin/activate to set your email and password.')
