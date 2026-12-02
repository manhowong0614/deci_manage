from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs

import click
from flask import Blueprint, abort, g, redirect, render_template, request, url_for
from flask.cli import with_appcontext
from sqlalchemy import case, exists, func, literal, literal_column
from sqlalchemy.orm import aliased, contains_eager

from deyan.courses import EXAM_STAGES, GRADES, SCHOOL_TRACKS, STAGES, WORD_STAGES, live_statement, stage_for, track_values, visible_courses
from deyan.models import BankEntry, Course, CourseAttempt, CourseDraft, CourseEdition, ExerciseNote, ExerciseQuestionNote, Learner, StudyPreference, TimedExam, TimedExamTotal, Workspace, WritingAssessment
from deyan.exercise_notes import note_view
from deyan.public_locale import exam_title_en, learner_ui, public_locale
from deyan.timed_exams import now_ms, restore_exam_totals
from deyan.routes import authenticated
from ext import db


study = Blueprint('study', __name__, url_prefix='/learn')
LOCAL_OFFSET = timedelta(hours=8)
ACTIVITY_FIRST_PAGE = 6
ACTIVITY_BATCH = 10


def preferred_stage():
    if not g.get('learner'):
        return None
    if 'study_stage' not in g:
        pref = db.session.get(StudyPreference, g.learner.id)
        g.study_stage = pref.stage if pref else None
    return g.study_stage


def practice_name(content):
    title = content['title']
    if content.get('paper_topic'):
        return title.removeprefix(content['paper_topic'] + ' · ')
    for prefix in (*GRADES, '高中英语原创模拟短卷', '高中语法填空', '语法填空', '阅读理解', '七选五', '完形填空', '听力', '应用文', '读后续写'):
        for separator in (' · ', '：'):
            if title.startswith(prefix + separator):
                return title[len(prefix + separator):]
    return title


def display_practice_name(content, full=False):
    original = content['title'] if full else practice_name(content)
    if public_locale()!='en':
        return original
    base = practice_name(content)
    if title := exam_title_en(base):
        if full and original!=base:
            return f'{learner_ui(topic_name(content))} · {title}'
        return title
    return learner_ui(original)


TOPIC_PREFIXES = {
    '写作': ('应用文','读后续写','概要写作','书面表达','情景作文','开放作文'),
    '语法': ('高中语法填空','语法填空','单项填空','选词填空','语言运用'),
    '阅读': ('阅读表达',),
}


def topic_name(content):
    if content.get('paper_topic'):
        return content['paper_topic']
    for prefix in TOPIC_PREFIXES.get(content['kind'], ()):
        if content['title'].startswith(prefix):
            return prefix.removeprefix('高中')
    if content['kind'] == '综合卷':
        return '综合卷'
    if content['kind'] == '段落匹配' and stage_for(content) == 'senior':
        return '七选五'
    return '阅读理解' if content['kind'] == '阅读' else content['kind']


@study.app_context_processor
def template_helpers():
    return dict(preferred_stage=preferred_stage, school_stages=STAGES, school_grades=GRADES,
                exam_stages=EXAM_STAGES, word_stages=WORD_STAGES,
                stage_for=stage_for, practice_name=practice_name, display_practice_name=display_practice_name,
                topic_name=topic_name, study_theme=study_theme,
                practice_origin=practice_origin)


def practice_origin(content, entry):
    origin = request.args.get('origin', '')
    pages = {
        'today': ('得 · 成长', url_for('deyan.learn')),
        'mine': ('得 · 成长', url_for('deyan.learn')),
        'review': ('错题本', url_for('library.history', review=1)),
        'history': ('作答记录', url_for('library.history')),
        'my-sheets': ('我的答卷', url_for('library.my_sheets')),
    }
    if origin in pages:
        return pages[origin]
    path, _, query = origin.partition('?')
    for section in ('specials','papers'):
        if path==url_for('bank.monthly',section=section):
            filters = {k: v[0] for k,v in parse_qs(query).items() if k in ('stage','page')}
            return '月度热榜',url_for('bank.monthly',section=section,**filters)
    for section, label in [('papers', '试卷列表'), ('specials', '专项列表'), ('words', '词汇库')]:
        if path == url_for('bank.index', section=section):
            filters = {k: v[0] for k, v in parse_qs(query).items() if k in ('stage', 'scope', 'grade', 'type', 'q', 'page', 'sort', 'view')}
            return label, url_for('bank.index', section=section, **filters)
    if not entry:
        return '课程库', url_for('library.index')
    section = ('words' if content['kind']=='词汇' else 'specials') if entry.category == 'special' else 'papers'
    return ({'words':'词汇库','specials':'专项列表','papers':'试卷列表'}[section],
            url_for('bank.index', section=section, stage=stage_for(content), scope=None if entry.is_public else 'mine',
                    view='originals' if content.get('archive_only') else None))


def study_theme():
    value = db.session.scalar(db.select(Workspace.payload['theme'].as_string()).where(Workspace.learner_id == g.learner.id))
    return 'dark' if value == 'dark' else 'light'


def lock_learner_progress(learner_id):
    # End the read-only identity lookup before serializing account writes. Under
    # MySQL repeatable read the first snapshot must see earlier completed writes.
    db.session.rollback()
    db.session.execute(db.select(Learner.id).where(Learner.id == learner_id).with_for_update())


@study.post('/stage')
@authenticated
def select_stage():
    stage = request.form.get('stage')
    if stage not in STAGES:
        abort(400)
    learner_id = g.learner.id
    lock_learner_progress(learner_id)
    pref = db.session.get(StudyPreference, learner_id)
    if pref:
        pref.stage = stage
    else:
        db.session.add(StudyPreference(learner_id=learner_id, stage=stage))
    db.session.commit()
    destination = request.form.get('destination', 'today')
    if destination in ('papers', 'specials'):
        scope = request.form.get('scope', 'public')
        return redirect(url_for('bank.index', section=destination, stage=stage,
                                scope=scope if scope in ('platform', 'members', 'mine') else None))
    return redirect(url_for('study.mine' if destination == 'mine' else 'deyan.learn'))


def draft_list(learner_id, stage=None):
    query = db.select(CourseDraft).join(Course, Course.id == CourseDraft.course_id).join(
        CourseEdition, CourseEdition.id == CourseDraft.edition_id).where(
        CourseDraft.learner_id == learner_id, Course.published_id == CourseDraft.edition_id,
        CourseEdition.content['track'].as_string().in_(SCHOOL_TRACKS), visible_courses(learner_id))
    if stage:
        query = query.where(CourseEdition.content['track'].as_string().in_(track_values(STAGES[stage])))
    return query.options(contains_eager(CourseDraft.edition)).order_by(CourseDraft.updated_at.desc(), CourseDraft.course_id)


def review_attempts(learner_id):
    length = func.json_array_length if db.engine.dialect.name == 'sqlite' else func.json_length
    later = aliased(CourseAttempt)
    superseded = exists().where(later.learner_id == learner_id, later.edition_id == CourseAttempt.edition_id,
                                later.id > CourseAttempt.id)
    return db.select(CourseAttempt).join(CourseEdition).where(
        CourseAttempt.learner_id == learner_id, ~superseded, CourseEdition.content['track'].as_string().in_(SCHOOL_TRACKS),
        CourseAttempt.score < func.coalesce(CourseEdition.content['graded_count'].as_integer(),
                                            length(CourseEdition.content['questions'])))


def previous_writing(learner_id):
    docs = db.session.scalar(db.select(Workspace.payload['gaokao']['docs']).where(Workspace.learner_id == learner_id))
    result = []
    for key, label in [('writing', '高考应用文写作'), ('continuation', '高考读后续写')]:
        doc = docs.get(key) if isinstance(docs, dict) else None
        if not isinstance(doc, dict):
            continue
        has_text = bool(doc.get('draft')) or any(
            isinstance(doc.get(field), list) and any(doc[field]) for field in ('outline', 'paragraphs'))
        if has_text or doc.get('versions'):
            result.append(dict(label=label, url=url_for('deyan.study', _anchor='/gaokao/'+key),
                               unfinished=has_text and not doc.get('versions')))
    return result


def previous_reading_errors(learner_id):
    attempts = db.session.scalar(db.select(Workspace.payload['gaokao']['reading']['attempts']).where(
        Workspace.learner_id == learner_id))
    if isinstance(attempts, list) and attempts and isinstance(attempts[-1], dict):
        wrong = attempts[-1].get('wrong')
        return len(wrong) if isinstance(wrong, list) else 0
    return 0


def suggested_exercise(learner_id, stage):
    attempted = exists().where(CourseAttempt.edition_id == CourseEdition.id, CourseAttempt.learner_id == learner_id)
    preferred = 'junior-7-timetable' if stage == 'junior' else 'school-bank-grammar'
    query = live_statement(learner_id).join(BankEntry, BankEntry.course_id == Course.id).where(
        BankEntry.category == 'special', BankEntry.is_public,
        CourseEdition.content['track'].as_string().in_(track_values(STAGES[stage])))
    return db.session.scalar(query.order_by(None).order_by(
        case((attempted, 1), else_=0), case((Course.seed_key == preferred, 0), else_=1),
        case((BankEntry.owner_id.is_(None), 0), else_=1), Course.id).limit(1))


def learning_events(learner_id, kind):
    track = CourseEdition.content['track'].as_string().in_(SCHOOL_TRACKS)
    drafts = db.select(literal('draft').label('kind'), CourseDraft.course_id.label('id'),
                       CourseDraft.edition_id.label('edition'), CourseDraft.updated_at.label('event_at'),
                       literal(1).label('visible'), literal(None).label('score')
                       ).join(Course,Course.id==CourseDraft.course_id).join(CourseEdition,CourseEdition.id==CourseDraft.edition_id
        ).where(CourseDraft.learner_id==learner_id,Course.published_id==CourseDraft.edition_id,track,visible_courses(learner_id))
    attempts = db.select(literal('attempt').label('kind'),CourseAttempt.id.label('id'),
                         CourseAttempt.edition_id.label('edition'),CourseAttempt.created_at.label('event_at'),
                         case((visible_courses(learner_id),1),else_=0).label('visible'),CourseAttempt.score.label('score')
                         ).join(CourseEdition,CourseEdition.id==CourseAttempt.edition_id
        ).join(Course,Course.id==CourseEdition.course_id).where(CourseAttempt.learner_id==learner_id,track)
    return (drafts if kind=='draft' else attempts if kind=='attempt' else drafts.union_all(attempts)).subquery()


def activity_age(value, now):
    minutes = max(0, int((now-value).total_seconds() // 60))
    if minutes < 1:
        return '刚刚'
    if minutes < 60:
        return f'{minutes} 分钟前'
    if minutes < 1440:
        return f'{minutes // 60} 小时前'
    if minutes < 43200:
        return f'{minutes // 1440} 天前'
    return ''


def activity_feed(learner_id, kind, page, now):
    feed = learning_events(learner_id, kind)
    size = ACTIVITY_FIRST_PAGE if page==1 else ACTIVITY_BATCH
    offset = 0 if page==1 else ACTIVITY_FIRST_PAGE+(page-2)*ACTIVITY_BATCH
    rows = db.session.execute(db.select(feed).order_by(feed.c.event_at.desc(),feed.c.kind,feed.c.id.desc())
                              .offset(offset).limit(size+1)).all()
    ids = {row.edition for row in rows[:size] if row.visible}
    contents = dict(db.session.execute(db.select(CourseEdition.id,CourseEdition.content).where(CourseEdition.id.in_(ids))).all()) if ids else {}
    events = []
    for index,row in enumerate(rows[:size]):
        content = contents.get(row.edition)
        time = row.event_at + LOCAL_OFFSET
        following = rows[index+1].event_at + LOCAL_OFFSET if index+1<len(rows) else None
        events.append(dict(kind=row.kind,id=row.id,content=content,score=row.score if content else None,
                           age=activity_age(row.event_at,now),stamp=time.strftime('%Y/%m/%d %H:%M'),
                           iso=time.isoformat(timespec='seconds')+'+08:00',
                           interval=(time.date()-following.date()).days if following else None))
    return events,len(rows)>size and page<1000


def learning_overview(learner_id, now):
    feed = learning_events(learner_id,'all')
    stats = db.session.execute(db.select(
        func.count().label('total'),func.coalesce(func.sum(case((feed.c.kind=='attempt',1),else_=0)),0).label('submitted'),
        func.max(feed.c.event_at).label('latest')).select_from(feed)).one()
    today = (now+LOCAL_OFFSET).date()
    first = today-timedelta(days=364)
    first_monday = first-timedelta(days=first.weekday())
    local_time = (func.datetime(feed.c.event_at,'+8 hours') if db.engine.dialect.name=='sqlite'
                  else func.timestampadd(literal_column('HOUR'),8,feed.c.event_at))
    event_day = func.date(local_time)
    rows = db.session.execute(db.select(event_day,feed.c.kind,func.count()).where(
        feed.c.event_at>=datetime.combine(first,datetime.min.time())-LOCAL_OFFSET,
        feed.c.event_at<=now).group_by(event_day,feed.c.kind)).all()
    activity = {(str(day),kind):count for day,kind,count in rows}
    weeks, months = [], []
    recent_days=previous_days=recent_attempts=previous_attempts=calendar_total=0
    month = None
    for week in range((today-first_monday).days//7+1):
        days = []
        for weekday in range(7):
            day = first_monday+timedelta(days=week*7+weekday)
            if not first<=day<=today:
                days.append(None)
                continue
            if month != day.month:
                month = day.month
                # A short leading partial month would crowd the label in the next column.
                if not (day==first and day.day>22) and (not months or months[-1][0] != week+2):
                    months.append((week+2,month))
            finished = activity.get((day.isoformat(),'attempt'),0)
            drafts = activity.get((day.isoformat(),'draft'),0)
            total = finished+drafts
            calendar_total += total
            ago = (today-day).days
            if ago<30:
                recent_days += bool(total)
                recent_attempts += finished
            elif ago<60:
                previous_days += bool(total)
                previous_attempts += finished
            days.append(dict(kind='attempt' if finished else 'draft' if drafts else 'quiet',today=day==today,
                             title=f'{day:%Y/%m/%d} · 交卷 {finished} 次 · 草稿 {drafts} 份',count=total))
        weeks.append(days)
    since = max(0,int((now-stats.latest).total_seconds()//60)) if stats.latest else None
    return dict(total=stats.total,submitted=int(stats.submitted),drafts=stats.total-int(stats.submitted),
                latest=(stats.latest+LOCAL_OFFSET).strftime('%Y/%m/%d %H:%M') if stats.latest else None,
                age=activity_age(stats.latest,now) if stats.latest else None,since=since,
                recent_days=recent_days,previous_days=previous_days,recent_attempts=recent_attempts,
                previous_attempts=previous_attempts,calendar_total=calendar_total,weeks=weeks,months=months)


def activity_context(learner_id, now):
    activity = request.args.get('activity','all')
    if activity not in ('all','draft','attempt'):
        activity = 'all'
    page = max(1,min(1000,request.args.get('activity_page',1,type=int)))
    events,more = activity_feed(learner_id,activity,page,now)
    return dict(events=events,activity=activity,page=page,more=more,batch=ACTIVITY_BATCH)


@study.get('/activity')
@authenticated
def activity_fragment():
    return render_template('study/_learning_activity.html',
                           **activity_context(g.learner.id,datetime.now(timezone.utc).replace(tzinfo=None)))


def learning_page():
    learner_id = g.learner.id
    stage = preferred_stage()
    draft = db.session.scalar(draft_list(learner_id,stage).limit(1)) if stage else None
    writing = previous_writing(learner_id)
    previous = next((doc for doc in writing if doc['unfinished']),None) if stage=='senior' and not draft else None
    timed = db.session.scalar(db.select(TimedExam).join(Course,Course.id==TimedExam.course_id)
        .where(TimedExam.learner_id==learner_id,TimedExam.attempt_id.is_(None),TimedExam.deadline_ms>now_ms(),
               Course.published_id.is_not(None),visible_courses(learner_id)).order_by(TimedExam.started_ms.desc()).limit(1))
    edition = draft.edition if draft else (suggested_exercise(learner_id,stage) if stage and not previous and not timed else None)
    review = db.session.scalar(review_attempts(learner_id).join(Course,Course.id==CourseEdition.course_id).where(
        visible_courses(learner_id),CourseEdition.content['track'].as_string().in_(track_values(STAGES[stage]))
        ).order_by(CourseAttempt.id.desc()).limit(1)) if stage else None
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    return render_template('study/mine.html',active_nav='mine',stage=stage,draft=draft,edition=edition,
                           timed=timed,previous=previous,writing=writing,review=review,
                           overview=learning_overview(learner_id,now),**activity_context(learner_id,now))


@study.get('/mine')
@authenticated
def mine():
    return learning_page()


@study.get('/notes')
@authenticated
def notebook():
    learner_id = g.learner.id
    totals = db.select(literal('course').label('kind'),ExerciseNote.course_id.label('course_id'),
                       literal('').label('scope'),literal(0).label('question'),
                       ExerciseNote.updated_at.label('changed_at'),ExerciseNote.body.label('body')
                       ).where(ExerciseNote.learner_id==learner_id,ExerciseNote.body!='')
    items = db.select(literal('question').label('kind'),literal(0).label('course_id'),
                      ExerciseQuestionNote.scope.label('scope'),ExerciseQuestionNote.number.label('question'),
                      ExerciseQuestionNote.updated_at.label('changed_at'),ExerciseQuestionNote.body.label('body')
                      ).where(ExerciseQuestionNote.learner_id==learner_id,ExerciseQuestionNote.body!='')
    combined = totals.union_all(items).subquery()
    page = max(1,min(1000,request.args.get('page',1,type=int)))
    rows = db.session.execute(db.select(combined).order_by(combined.c.changed_at.desc(),combined.c.kind.desc(),
        combined.c.course_id.desc(),combined.c.scope,combined.c.question.desc()).offset((page-1)*12).limit(13)).all()
    course_ids,edition_ids = set(),set()
    parsed = []
    for row in rows[:12]:
        scope,_,key = row.scope.partition(':')
        target = row.course_id if row.kind=='course' else (int(key) if key.isdecimal() else 0)
        (edition_ids if scope=='edition' else course_ids).add(target)
        parsed.append((row,scope,target))
    titles = dict(db.session.execute(db.select(Course.id,Course.draft['title'].as_string()).where(Course.id.in_(course_ids))).all()) if course_ids else {}
    editions = dict(db.session.execute(db.select(CourseEdition.id,CourseEdition.content['title'].as_string())
                                       .where(CourseEdition.id.in_(edition_ids))).all()) if edition_ids else {}
    notes = []
    for row,scope,target in parsed:
        html,plain = note_view(row.body)
        title = (editions if scope=='edition' else titles).get(target) or '已归档练习'
        snippet = ' '.join(plain.split())
        notes.append(dict(key=f'{row.kind}:{row.course_id}:{row.scope}:{row.question}',
                          title=title,question=row.question,html=html,snippet=snippet[:130]+('…' if len(snippet)>130 else ''),
                          time=(row.changed_at+timedelta(hours=8)).strftime('%Y-%m-%d %H:%M')))
    return render_template('study/notebook.html',active_nav='notes',notes=notes,page=page,more=len(rows)>12 and page<1000)


@click.command('init-study')
@with_appcontext
def init_study():
    with db.engine.begin() as connection:
        for table in (StudyPreference.__table__, CourseDraft.__table__, ExerciseNote.__table__, ExerciseQuestionNote.__table__, WritingAssessment.__table__, TimedExam.__table__, TimedExamTotal.__table__):
            table.create(connection, checkfirst=True)
    restore_exam_totals()
    click.echo('Study preferences, drafts, notes, writing assessments and timed exam totals ready.')
