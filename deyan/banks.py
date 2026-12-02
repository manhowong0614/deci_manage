import hashlib
import io
import json
import re
from datetime import timedelta, timezone
from pathlib import Path
from unicodedata import normalize

import click
import qrcode
from flask import Blueprint, abort, flash, g, jsonify, redirect, render_template, request, send_file, url_for
from flask.cli import with_appcontext
from qrcode.image.svg import SvgPathFillImage
from sqlalchemy import case, delete, func, or_, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import contains_eager, joinedload
from sqlalchemy.orm.exc import StaleDataError
from werkzeug.datastructures import FileStorage

from deyan.admin import admin
from deyan.bank_content import CATEGORIES, LISTENING_AUDIO, RIGHTS, SECTIONS, SECTION_NAMES, answer_sheet, check_rights, form_rows, is_graded, upload_file
from deyan.courses import EXAM_STAGES, GRADES, KINDS, PACK_NAMES, PRACTICE_TRACKS, SCHOOL_TRACKS, STAGES, TRACKS, WORD_STAGES, empty_course, publish, recovered_topic_available, seed_courses, stage_for, track_values
from deyan.exam_import import build_content as exam_content, continuation_task, exam_answer_keys, figure_slots, original_layout, parse as parse_exam, writing_outline
from deyan.exam_rights import evidence, require_review, scan_attachment, scan_docx
from deyan.paper_training import paper_training_content
from deyan.paper_outline import paper_groups
from deyan.archive_exercises import ARCHIVE_INTERACTION_VERSION, interactive_archive, practice_material, recovery_improves, student_outline, student_questions
from deyan import catalog_search
from pypdf.errors import PyPdfError
from deyan.study import TOPIC_PREFIXES, preferred_stage, topic_name
from deyan.models import (BankComment, BankEntry, BankFile, BankParticipation, BankReview, BankReviewLike, BankReviewReply,
                          CatalogSearch, Course, CourseAttempt, CourseDraft, CourseEdition, ExerciseQuestionNote, Learner, Operator, TimedExam, TopicCover, utcnow)
from deyan.routes import authenticated
from deyan.timed_exams import exam_paper, timed_eligible
from deyan.vocab_import import PACK_SIZE as VOCAB_PACK_SIZE, parse_words, vocabulary_pack
from deyan.vocabulary import TEXTBOOK_VERSIONS, textbook_books, vocabulary_activity, vocabulary_counts, vocabulary_cover, vocabulary_status
from ext import db

bank = Blueprint('bank', __name__, url_prefix='/learn/banks')
EXAM_KINDS = ('阅读', '段落匹配', '完形填空', '语法', '听力', '写作')
EXAM_TOPICS = (*EXAM_KINDS[:4], '语法填空', *EXAM_KINDS[4:])
SENIOR_EXAM_TOPICS = (*EXAM_TOPICS[:-1], '读后续写', '应用文写作', '书面表达', '概要写作')
STUDIO_KINDS = (*EXAM_KINDS, '词汇', '翻译')
TOPIC_PREVIEW_LIMIT = 5
MONTHLY_LIMIT = 10
CATALOG_SORTS = {'recommended': '推荐排序', 'popular': '最多人学', 'latest': '最新上架'}
# Keep the stored difficulty labels so past and new reviews share the same filters.
REVIEW_DIFFICULTIES = {'题目偏易':'偏易', '难度适中':'适中', '题目偏难':'偏难'}
REVIEW_COMMON_TAGS = ('解析清晰', '题量适中')
REVIEW_TOPIC_TAGS = {
    '阅读理解': ('定位原文', '推断题'),
    '听力': ('语速适中', '细节捕捉'),
    '语法': ('语法辨析', '句型练习'),
    '语法填空': ('词形变化', '语法辨析'),
    '段落匹配': ('段落衔接', '线索识别'),
    '七选五': ('段落衔接', '线索识别'),
    '完形填空': ('上下文线索', '词义辨析'),
    '写作': ('范文有用', '结构讲解清楚'),
    '应用文': ('格式清楚', '范文有用', '结构讲解清楚'),
    '读后续写': ('情节衔接', '范文有用', '结构讲解清楚'),
    '词汇': ('用法辨析', '例句实用'),
    '翻译': ('表达地道', '译法讲解清楚'),
    '综合卷': ('题型覆盖全', '时间分配'),
}
REVIEW_TAG_LIMIT = 2
COMMENT_TIMEZONE = timezone(timedelta(hours=8))


@bank.before_request
@authenticated
def require_member():
    return None


@bank.app_context_processor
def bank_labels():
    return {'bank_categories':CATEGORIES, 'bank_rights':RIGHTS, 'bank_section':section_for,
            'pack_names':{**EXAM_STAGES,**PACK_NAMES}, 'pack_sections':SECTION_NAMES, 'comment_time':comment_time,
            'exam_original_url':exam_original_url, 'paper_cover_identity':paper_cover_identity}


COVER_FAMILIES = (
    (r'(新课标|新高考|新教材)\s*(III|3)(?!I)', 'plum', 'plum'),
    (r'(全国)\s*(III|3)(?!I)', 'ink', 'ink'),
    (r'(新课标|新高考|新教材)\s*(II|I|2|1)(?!I)', 'teal', 'blue'),
    (r'(全国)\s*(II|I|2|1)(?!I)', 'sand', 'plum'),
)
COVER_REGIONS = {
    '北京':'ink', '上海':'rose', '天津':'blue', '浙江':'teal', '江苏':'sand',
    '山东':'plum', '广东':'rose', '福建':'blue', '重庆':'teal', '四川':'sand',
    '湖南':'plum', '湖北':'ink', '安徽':'blue', '江西':'teal', '辽宁':'sand',
}


def paper_cover_identity(title, category):
    name = normalize('NFKC', title)
    year = re.search(r'(?<!\d)(?:19|20)\d{2}(?!\d)', name)
    category_label = CATEGORIES[category]
    if category == 'exam':
        for pattern, first, second in COVER_FAMILIES:
            if match := re.search(pattern, name):
                is_first = match[2] in ('I', '1')
                numeral = 'Ⅲ' if match[2] in ('III','3') else 'Ⅰ' if is_first else 'Ⅱ'
                return year[0] if year else '', match[1] + numeral + '卷', first if is_first else second
        if match := re.search(r'全国\s*([甲乙丙])', name):
            return year[0] if year else '', f'全国{match[1]}卷', {'甲':'sand','乙':'plum','丙':'ink'}[match[1]]
        if '(新课标)' in name:
            return year[0] if year else '', '新课标', 'teal'
        for region, tone in COVER_REGIONS.items():
            if region in name:
                season = next((s for s in ('春考','秋考') if s in name), '')
                return year[0] if year else '', region + (' · ' + season if season else '卷'), 'plum' if season=='春考' else tone
    display_title = re.sub(r'^高中英语原创模拟短卷\s*[·：]\s*', '', title)
    label = re.sub(r'^(?:19|20)\d{2}年?\s*', '', display_title).strip() or category_label
    tones = ('teal', 'blue', 'sand', 'plum', 'ink', 'rose')
    tone = tones[hashlib.sha256(name.encode()).digest()[0] % len(tones)]
    return year[0] if year else '', label, tone


def exam_original_url(content, entry):
    if not entry or content.get('vocabulary'):
        return None
    source_id = content.get('exam_source_id') or entry.course_id
    source = entry if source_id == entry.course_id else db.session.get(BankEntry, source_id)
    if source and source.course.published_id and (source.is_public or source is entry) and any(
            file.slot=='paper' for file in source.files):
        return url_for('bank.attachment',course_id=source_id,slot='paper')
    return None


def comment_time(timestamp):
    # The database stores UTC and some drivers return naive datetimes.
    if timestamp.tzinfo is None:
        timestamp = timestamp.replace(tzinfo=timezone.utc)
    return timestamp.astimezone(COMMENT_TIMEZONE)


def section_for(category):
    return 'specials' if category=='special' else 'papers'


def course_learner_counts(course_ids, *, since=None):
    drafts = db.select(CourseDraft.course_id, CourseDraft.learner_id).where(CourseDraft.course_id.in_(course_ids))
    attempts = db.select(CourseEdition.course_id, CourseAttempt.learner_id).join(
        CourseAttempt, CourseAttempt.edition_id == CourseEdition.id).where(CourseEdition.course_id.in_(course_ids))
    if since is not None:
        drafts = drafts.where(CourseDraft.updated_at >= since)
        attempts = attempts.where(CourseAttempt.created_at >= since)
    learners = drafts.union(attempts).subquery()
    return db.select(learners.c.course_id, func.count().label('learner_count')).group_by(learners.c.course_id)


def published_entries():
    track = CourseEdition.content['track'].as_string()
    return db.select(CourseEdition).join(Course, Course.published_id == CourseEdition.id).join(
        BankEntry, BankEntry.course_id == Course.id).where(
        CourseEdition.course_id == Course.id, or_(track.in_(SCHOOL_TRACKS), track.in_(PRACTICE_TRACKS) &
        CourseEdition.content['bank_format'].as_boolean().is_(True))).options(
        contains_eager(CourseEdition.course).contains_eager(Course.bank))


def stage_catalog(section, stage):
    track = (WORD_STAGES if section=='words' else EXAM_STAGES)[stage]
    kind = CourseEdition.content['kind'].as_string()
    result = published_entries().where(BankEntry.category.in_(('special',) if section=='words' else SECTIONS[section]),
                                   CourseEdition.content['track'].as_string().in_(track_values(track)),recovered_topic_available())
    if section=='words':
        return result.where(kind=='词汇')
    if section=='specials':
        return result.where(kind.in_(EXAM_KINDS))
    return result


def training_catalog(query):
    archive = CourseEdition.content['archive_only'].as_boolean()
    return query.where(or_(archive.is_(None), archive.is_(False)))


def rank_by_recent_learners(query):
    active = course_learner_counts(query.with_only_columns(Course.id), since=utcnow()-timedelta(days=30)).subquery()
    return query.join(active,active.c.course_id==Course.id).add_columns(active.c.learner_count).order_by(
        active.c.learner_count.desc(),CourseEdition.id.desc())


def related_by_popularity(query):
    """Show a full row when candidates exist, even before they receive their first attempt."""
    ids = query.with_only_columns(Course.id)
    recent = course_learner_counts(ids,since=utcnow()-timedelta(days=30)).subquery()
    all_time = course_learner_counts(ids).subquery()
    popularity = func.coalesce(recent.c.learner_count,0)
    return query.outerjoin(recent,recent.c.course_id==Course.id).outerjoin(all_time,all_time.c.course_id==Course.id) \
        .add_columns(popularity).order_by(popularity.desc(),func.coalesce(all_time.c.learner_count,0).desc(),CourseEdition.id.desc())


def related_topic(content):
    kind = content['kind']
    current = topic_name(content)
    title = CourseEdition.content['title'].as_string()
    stored = func.nullif(CourseEdition.content['paper_topic'].as_string(),'')
    default = {'阅读':'阅读理解','段落匹配':'七选五' if stage_for(content)=='senior' else '段落匹配'}.get(kind,kind)
    prefixes = TOPIC_PREFIXES.get(kind,())
    implied = case(*((title.startswith(prefix),prefix.removeprefix('高中')) for prefix in prefixes),else_=default) if prefixes else default
    aliases = ('应用文','应用文写作') if current in ('应用文','应用文写作') else (current,)
    return func.coalesce(stored,implied).in_(aliases)


def weekly_catalog(section, stage):
    public = stage_catalog(section,stage).where(BankEntry.is_public)
    if section=='papers':
        public = training_catalog(public)
    activity = course_learner_counts(public.with_only_columns(Course.id),since=utcnow()-timedelta(days=7)).subquery()
    return public.outerjoin(activity,activity.c.course_id==Course.id).order_by(
        func.coalesce(activity.c.learner_count,0).desc(),CourseEdition.published_at.desc(),CourseEdition.id.desc()).limit(4)


def monthly_catalog(section, stage):
    public = stage_catalog(section,stage).where(BankEntry.is_public)
    return rank_by_recent_learners(training_catalog(public) if section=='papers' else public)


def catalog_topic_counts(editions):
    source_ids = {e.content['exam_source_id'] for e in editions if e.content.get('paper_topic') and e.content.get('exam_source_id')}
    source_ids.update(e.course_id for e in editions if e.content.get('paper_based'))
    sources = {}
    if source_ids:
        for cid,data in db.session.execute(db.select(BankFile.course_id,BankFile.data).where(
                BankFile.course_id.in_(source_ids), BankFile.slot=='outline')):
            sources[cid] = json.loads(data)
    return {e.course_id: practice_question_count(e.content,sources.get(
        e.course_id if e.content.get('paper_based') else e.content.get('exam_source_id'),[])) for e in editions}


def practice_question_count(content, source_outline=()):
    if content.get('paper_based'):
        groups = source_outline or content.get('paper_outline',[])
    elif content.get('paper_topic'):
        groups = [row for row in source_outline if row.get('topic')==content['paper_topic']] or content.get('paper_outline',[])
    else:
        return len(content.get('questions',[])) or 1
    if not groups:
        return None
    counts = [row.get('count') or (row['last']-row['first']+1 if row.get('first') is not None and row.get('last') is not None else None)
              for row in groups]
    return sum(counts) if all(counts) else None


def grammar_completion(kind):
    label = CourseEdition.content['exam_material'][0]['label'].as_string()
    archive_topic = CourseEdition.content['paper_topic'].as_string()
    title = CourseEdition.content['title'].as_string()
    return (kind=='语法') & or_(label=='语法填空', archive_topic=='语法填空',
                               title.startswith('语法填空'), title.startswith('高中语法填空'))


def catalog_attempt_states(course_ids, learner_id):
    if not course_ids:
        return {}
    states = {}
    for model, id_column, state, extra in (
        (CourseAttempt, CourseEdition.course_id, 'done', (CourseEdition.id==CourseAttempt.edition_id,)),
        (CourseDraft, CourseDraft.course_id, 'started', ()),
        (TimedExam, TimedExam.course_id, 'started', (TimedExam.finished_ms.is_(None),)),
    ):
        query = db.select(id_column,model.answers).where(
            id_column.in_(course_ids),model.learner_id==learner_id,*extra)
        for course_id, answers in db.session.execute(query):
            if course_id not in states and any(a is not None and (not isinstance(a,str) or a.strip()) for a in (answers or [])):
                states[course_id] = state
    return states


def catalog_keyword_filter(keyword):
    title = CourseEdition.content['title'].as_string()
    if keyword.startswith('year:'):
        return title.icontains(keyword[5:],autoescape=True)
    if keyword in catalog_search.PAPER_LABELS:
        return BankEntry.category==keyword
    kind = CourseEdition.content['kind'].as_string()
    if keyword=='语法填空':
        return grammar_completion(kind)
    archived = CourseEdition.content['paper_topic'].as_string()
    label = CourseEdition.content['exam_material'][0]['label'].as_string()
    alternate = ('应用文','应用文写作') if keyword=='应用文写作' else (keyword,)
    return or_(kind==keyword, archived.in_(alternate), label.in_(alternate),
               *(title.startswith(name,autoescape=True) for name in alternate))


@bank.post('/<section>/search-popularity')
def catalog_search_popularity(section):
    stage = request.form.get('stage','')
    if section not in ('specials','papers') or stage not in EXAM_STAGES:
        abort(404)
    term = request.form.get('q','')[:120]
    if (keyword:=catalog_search.search_key(term,section)) and db.session.scalar(
            stage_catalog(section,stage).where(BankEntry.is_public,catalog_keyword_filter(keyword)).limit(1)):
        catalog_search.record_search(section,stage,term,g.learner.id)
    return '',204


@bank.get('/<section>/monthly')
def monthly(section):
    stage = request.args.get('stage') or preferred_stage() or 'senior'
    stages = WORD_STAGES if section=='words' else EXAM_STAGES
    if (section not in SECTIONS and section!='words') or stage not in stages:
        abort(404)
    if request.args.get('page',1,type=int)>1:
        abort(404)
    fragment = request.args.get('fragment')=='1'
    template = 'bank/_monthly_dialog_body.html' if fragment else 'bank/monthly.html'
    if section=='words':
        books = textbook_books(stage)
        editions = db.session.scalars(stage_catalog(section,stage).where(BankEntry.is_public)).all()
        since = utcnow()-timedelta(days=30)
        book_ids = [b['book_id'] for b in books]
        edition_ids = [str(e.id) for e in editions]
        recent_books = vocabulary_counts('book',book_ids,since=since)
        recent_editions = vocabulary_counts('course',edition_ids,since=since)
        active_books = vocabulary_counts('book',recent_books)
        active_editions = vocabulary_counts('course',recent_editions)
        rows = [dict(book=b, title=f"{b['edition_name']} · {b['title_zh']}", size=b['word_count'],
                     href=url_for('vocabulary.book',book_id=b['book_id']), recent=recent_books[b['book_id']],
                     learners=active_books[b['book_id']]) for b in books if b['book_id'] in recent_books]
        rows.extend(dict(edition=e,title=e.content['title'],size=len(e.content.get('vocabulary') or ()),
                         href=url_for('vocabulary.word_list',course_id=e.course_id),recent=recent_editions[str(e.id)],
                         learners=active_editions[str(e.id)]) for e in editions if str(e.id) in recent_editions)
        rows.sort(key=lambda row:(-row['recent'],row['title'],row['href']))
        return render_template(template,stage=stage,track=stages[stage],section=section,
                               active_nav=f'word-{stage}',vocab_monthly=rows[:MONTHLY_LIMIT],vocabulary_cover=vocabulary_cover)
    monthly_rows = db.session.execute(monthly_catalog(section,stage).limit(MONTHLY_LIMIT)).all()
    monthly_counts = dict(db.session.execute(course_learner_counts([e.course_id for e, _ in monthly_rows])).all()) if monthly_rows else {}
    return render_template(template,stage=stage,track=stages[stage],section=section,
                           active_nav=stage,monthly_rows=monthly_rows,monthly_counts=monthly_counts,rank_start=1,
                           topic_counts=catalog_topic_counts([e for e,_ in monthly_rows]))


def accessible(course_id, *, public_only=False, lock=False):
    query = db.select(BankEntry).where(BankEntry.course_id == course_id)
    entry = db.first_or_404(query.with_for_update() if lock else query)
    if not entry.is_public and (public_only or entry.owner_id != g.learner.id):
        abort(404)
    edition = db.session.get(CourseEdition,entry.course.published_id) if entry.course.published_id else None
    if not edition or edition.content['track'] not in (PRACTICE_TRACKS if edition.content.get('bank_format') else SCHOOL_TRACKS):
        abort(404)
    if edition.content.get('paper_topic'):
        source = db.session.get(BankEntry,edition.content['exam_source_id'])
        if not source or source.blocked:
            abort(404)
    return entry, edition


@bank.get('/<section>')
def index(section):
    words = section == 'words'
    if section not in SECTIONS and not words:
        abort(404)
    if section=='papers' and request.args.get('view')=='originals':
        params = request.args.to_dict()
        params.pop('view',None)
        params.pop('page',None)
        return redirect(url_for('bank.index',section=section,**params))
    stage = request.args.get('stage') or preferred_stage() or 'senior'
    stages = WORD_STAGES if words else EXAM_STAGES
    if stage not in stages:
        abort(404)
    if section=='specials' and request.args.get('type') in ('词汇','翻译'):
        params = request.args.to_dict()
        previous_type = params.pop('type')
        params.pop('page',None)
        return redirect(url_for('bank.index',section='words' if previous_type=='词汇' else section,**params))
    scope = request.args.get('scope','public')
    word_edition = request.args.get('edition','') if words and stage=='senior' else ''
    if word_edition and word_edition not in TEXTBOOK_VERSIONS:
        abort(404)
    kind = CourseEdition.content['kind'].as_string()
    senior_specials = stage=='senior' and section=='specials'
    topics = SECTIONS['papers'] if section=='papers' else SENIOR_EXAM_TOPICS if senior_specials else EXAM_TOPICS
    topic = BankEntry.category if section=='papers' else kind
    if section=='specials':
        topic = case((grammar_completion(kind),'语法填空'),else_=kind)
    if senior_specials:
        # Existing editions keep their stored writing kind for grading and editing.
        # Use the original material label first and titles for older writing packs.
        label = CourseEdition.content['exam_material'][0]['label'].as_string()
        title = CourseEdition.content['title'].as_string()
        continuation = case((label=='读后续写', True), (label.in_(('应用文', '应用文写作')), False),
                            else_=or_(*(title.startswith(prefix) for prefix in ('读后续写','高考读后续写','高中读后续写'))))
        archive_topic = CourseEdition.content['paper_topic'].as_string()
        topic = case((kind=='写作',case((continuation,'读后续写'),(archive_topic=='概要写作','概要写作'),
                                       (archive_topic.in_(('书面表达','情景作文','开放作文')),'书面表达'),
                                       else_='应用文写作')),else_=topic)
    # New catalogues keep the existing published-content boundary. Archived
    # college editions must not become visible merely by introducing new labels.
    query = stage_catalog(section,stage)
    if section=='papers':
        query = training_catalog(query)
    if word_edition:
        query = query.where(CourseEdition.content['textbook_version'].as_string()==word_edition)
    if scope == 'mine':
        query = query.where(BankEntry.owner_id==g.learner.id)
    else:
        query = query.where(BankEntry.is_public)
        if scope=='platform':
            query = query.where(BankEntry.owner_id.is_(None))
        elif scope=='members':
            query = query.where(BankEntry.owner_id.is_not(None))
        elif scope!='public':
            abort(404)
    selected = '' if words else request.args.get('type','')
    if senior_specials and selected=='应用文':
        selected = '应用文写作'
    if selected:
        # Legacy category bookmarks remain useful alongside the narrower subtypes.
        field = kind if section=='specials' and (selected=='语法' or (senior_specials and selected=='写作')) else topic
        query = query.where(field==selected)
    grade = request.args.get('grade', '')
    if grade and stage == 'junior':
        if grade not in GRADES:
            abort(404)
        stored_grade = CourseEdition.content['grade'].as_string()
        query = query.where(or_(stored_grade == grade, (
            (stored_grade.is_(None) | (stored_grade == '')) & CourseEdition.content['title'].as_string().startswith(grade))))
    term = request.args.get('q','').strip()[:120]
    if term:
        by_title = CourseEdition.content['title'].as_string().icontains(term,autoescape=True)
        keyword = catalog_search.search_key(term,section)
        query = query.where(or_(by_title,catalog_keyword_filter(keyword)) if keyword else by_title)
    sort = request.args.get('sort', 'recommended')
    if sort not in CATALOG_SORTS:
        abort(404)
    if sort == 'popular':
        totals = (vocabulary_activity('course') if words else course_learner_counts(query.with_only_columns(Course.id))).subquery()
        match = totals.c.resource_key == db.cast(CourseEdition.id,db.String) if words else totals.c.course_id == Course.id
        query = query.outerjoin(totals,match).order_by(
            func.coalesce(totals.c.learner_count, 0).desc())
    if sort in ('latest', 'popular'):
        query = query.order_by(CourseEdition.published_at.desc())
    elif scope != 'mine' and not words:
        first = ('junior-7-timetable' if stage=='junior' else 'school-bank-grammar') if section=='specials' else 'school-bank-repair'
        query = query.order_by(case((Course.seed_key == first, 0), else_=1))
        if section=='papers':
            query = query.order_by(case((CourseEdition.content['paper_based'].as_boolean().is_(True),1),else_=0))
        if section == 'specials':
            query = query.order_by(case({kind: i for i, kind in enumerate(EXAM_KINDS)},
                                        value=CourseEdition.content['kind'].as_string(), else_=len(EXAM_KINDS)))
    query = query.order_by(CourseEdition.id.desc())
    groups = []
    # Preserve old bookmarks to numbered, unfiltered result pages.
    grouped = section=='specials' and not term and not selected and request.args.get('page',1,type=int)<=1
    if grouped:
        sizes = dict(db.session.execute(
            query.with_only_columns(topic,func.count(),maintain_column_froms=True).order_by(None).group_by(topic)).all())
        for group in topics:
            if group in sizes:
                items = db.session.scalars(query.where(topic==group).limit(TOPIC_PREVIEW_LIMIT)).all()
                groups.append((group, sizes[group], items))
        total, page = sum(sizes.values()), None
        course_ids = [entry.course_id for _,_,items in groups for entry in items]
    else:
        page = db.paginate(query,per_page=15,error_out=False)
        total = page.total
        course_ids = [edition.course_id for edition in page.items]
    weekly_items = []
    editorial_overview = not (term or grade) and sort=='recommended' and (section=='papers' or not selected)
    if not words and scope=='public' and editorial_overview and (grouped or page.page==1):
        weekly_items = db.session.scalars(weekly_catalog(section,stage)).all()
    course_ids = list(set(course_ids).union(e.course_id for e in weekly_items))
    shown = [e for _,_,items in groups for e in items] if grouped else page.items
    if words:
        active = vocabulary_counts('course',[str(e.id) for e in shown])
        counts = {e.course_id:active.get(str(e.id),0) for e in shown}
    else:
        counts = dict(db.session.execute(course_learner_counts(course_ids)).all()) if course_ids else {}
    suggestions = []
    if not words and scope!='mine':
        fallback = ('阅读','段落匹配','完形填空') if section=='specials' else ('exam','mock','year:2025')
        suggestions = catalog_search.hints(section,stage,fallback)
    vocabulary_titles = textbook_books(stage) if words and scope in ('public','platform') else []
    vocabulary_titles = [b for b in vocabulary_titles if not word_edition or b['version']==word_edition]
    books = textbook_books(stage,term) if term and vocabulary_titles else vocabulary_titles
    books = [b for b in books if not word_edition or b['version']==word_edition]
    book_counts = vocabulary_counts('book',[b['book_id'] for b in books])
    if words and sort=='popular':
        books = sorted(books,key=lambda b:-book_counts.get(b['book_id'],0))
    if words and not term and scope!='mine':
        labels = [f"{b['edition_name']} {b['title_zh']}" for b in vocabulary_titles]
        labels.extend(e.content['title'] for e in shown)
        suggestions = [dict(text=label,popular=False) for label in list(dict.fromkeys(labels))[:3]]
    states = vocabulary_status('course', {str(e.id):e.course_id for e in shown}) if words else catalog_attempt_states(course_ids,g.learner.id)
    book_progress = vocabulary_status('book', {b['book_id']:b['book_id'] for b in books})
    return render_template('bank/index.html',page=page,section=section,stage=stage,track=stages[stage],
                           grouped=grouped,groups=groups,catalog_total=total,
                           school_catalog=stage in STAGES, word_catalog=words,
                           active_nav=f'word-{stage}' if words else 'my-bank' if scope=='mine' else stage,
                           scope=scope,kinds=topics,selected=selected,learner_counts=counts,sort=sort,sort_options=CATALOG_SORTS,
                           weekly_items=weekly_items,search_hints=suggestions,topic_counts=catalog_topic_counts([*shown,*weekly_items]),
                           vocabulary_books=books,book_progress=book_progress,book_counts=book_counts,
                           practice_status=states,vocabulary_cover=vocabulary_cover,
                           word_edition=word_edition, textbook_versions=TEXTBOOK_VERSIONS if words and stage=='senior' else {})


def create_item(platform):
    section = request.args.get('section','papers')
    if section not in SECTIONS:
        abort(404)
    if section == 'specials' and not platform:
        abort(403)
    fixed_stage = request.args.get('stage') if platform else None
    if fixed_stage is not None and fixed_stage not in STAGES:
        abort(404)
    def form(error='', code=200):
        rows = []
        if not platform:
            try:
                rows = form_rows(request.form)
            except ValueError:
                pass
        default_track = STAGES.get(request.args.get('stage') or preferred_stage(), STAGES['senior'])
        rendered_stage = fixed_stage or stage_for({'track': request.form.get('track', default_track)})
        return render_template('bank/admin_upload.html' if platform else 'bank/upload.html',platform=platform,section=section,rows=rows,error=error,
                               tracks=TRACKS,kinds=KINDS,default_track=default_track,fixed_track=STAGES.get(fixed_stage),
                               admin_stage=rendered_stage,admin_section=section), code
    if request.method=='GET':
        return form()
    data = request.form
    category = data.get('category','')
    visibility = 'public' if platform else data.get('visibility','private')
    rights, source = data.get('rights','personal'), data.get('source','').strip()
    try:
        if category not in SECTIONS[section] or visibility not in ('public','private'):
            raise ValueError('请选择当前题库的资料类别和可见范围。')
        check_rights(category, rights, source, visibility=='public', data.get('confirm')=='yes', platform)
        track = data.get('track','')
        kind = data.get('kind','') if category=='special' else '综合卷'
        if track not in TRACKS or (category=='special' and kind not in KINDS):
            raise ValueError('请选择有效学段和专项题型。')
        if fixed_stage and track != STAGES[fixed_stage]:
            raise ValueError('请选择与当前课程包一致的学段。')
        grade = data.get('grade', '') if track == '初中英语' else ''
        if grade and grade not in GRADES:
            raise ValueError('请选择有效年级。')
        files = [f for slot in ('paper','audio') if (f:=upload_file(request.files.get(slot),slot))]
        paper = next((file for file in files if file.slot=='paper'),None)
        exam_review = None
        if platform:
            if paper is None:
                raise ValueError('请上传原题文档。')
            if any(data.get(name) for name in ('intro','material','reference','choice_key')) or data.getlist('item_row'):
                raise ValueError('平台资料请将题目放入文档后上传。')
            soundtrack = any(file.slot=='audio' for file in files)
            exam_review = require_review(scan_attachment(paper),data,audio=soundtrack)
        material = data.get('material','').strip()
        if not material and not files:
            raise ValueError('请上传原题文件、听力音频，或填写题目材料。')
        questions = answer_sheet(data)
        title = data.get('title','').strip() or (paper.name.rsplit('.',1)[0] if platform else '')
        content = dict(empty_course(), title=title, track=track, kind=kind,
                       intro=data.get('intro','').strip(), material=material, reference=data.get('reference','').strip(),
                       questions=questions, grade=grade, bank_format=True, graded_count=sum(is_graded(q) for q in questions))
        if exam_review is not None:
            content['rights_review'] = exam_review
        course = Course(draft=content,latest_number=0)
        db.session.add(course)
        edition = publish(course, g.operator.id if platform else None)
        entry = BankEntry(course=course, owner_id=None if platform else g.learner.id, category=category,
                          visibility=visibility,rights=rights,source=source,files=files)
        db.session.add(entry)
        course_id = edition.course_id
        db.session.commit()
    except ValueError as exc:
        db.session.rollback()
        return form(str(exc),400)
    if platform:
        flash('题目已发布给全体学习用户。')
        return redirect(url_for('admin.bank_index',stage=stage_for(content),section=section))
    return redirect(url_for('bank.detail',course_id=course_id))


@bank.route('/upload', methods=['GET','POST'])
def upload():
    return create_item(False)


@admin.route('/banks/upload', methods=['GET','POST'])
def bank_upload():
    return create_item(True)


@bank.get('/items/<int:course_id>')
def detail(course_id):
    entry, edition = accessible(course_id)
    stage = stage_for(edition.content)
    if edition.content.get('archive_only'):
        paper = next((asset for asset in entry.files if asset.slot=='paper'), None)
        if paper is None:
            abort(404)
        return render_template('bank/original_detail.html', entry=entry, content=edition.content,
                               stage=stage, has_pdf=paper.mime=='application/pdf',
                               layout=archived_docx_layout(paper) if paper.mime!='application/pdf' else None)
    kind = CourseEdition.content['kind'].as_string()
    related_query = published_entries().where(
        BankEntry.is_public, Course.id != course_id, BankEntry.category == entry.category, kind == edition.content['kind'],
        CourseEdition.content['track'].as_string().in_(track_values(EXAM_STAGES[stage])), recovered_topic_available()
    )
    if entry.category!='special':
        related_query = training_catalog(related_query)
    else:
        related_query = related_query.where(related_topic(edition.content))
    related = db.session.execute(related_by_popularity(related_query).limit(10)).all()
    related_counts = catalog_topic_counts([item for item,_ in related])
    related_states = (vocabulary_status('course',{str(item.id):item.course_id for item,_ in related})
                      if edition.content['kind']=='词汇'
                      else catalog_attempt_states([item.course_id for item,_ in related],g.learner.id))
    counts = dict(db.session.execute(course_learner_counts([course_id])).all())
    shared = None
    review_data = {}
    if entry.is_public:
        review_data = course_reviews(course_id, edition.content)
        shared = db.paginate(db.select(CourseAttempt).options(joinedload(CourseAttempt.author)).join(BankParticipation).where(
            CourseAttempt.edition_id==edition.id, BankParticipation.public_at_submit.is_(True),
            BankParticipation.shared.is_(True)).order_by(CourseAttempt.id.desc()),
            page=max(1,request.args.get('sheets',1,type=int)),per_page=10,error_out=False)
    paper_origin = None
    outline = edition.content.get('paper_outline', [])
    if edition.content.get('paper_based') and not outline:
        asset = next((f for f in entry.files if f.slot=='outline'),None)
        if asset:
            outline = json.loads(asset.data)
    if edition.content.get('paper_topic') and (source := db.session.get(BankEntry, edition.content['exam_source_id'])) and source.is_public:
        paper_origin = url_for('bank.attachment',course_id=source.course_id,slot='paper',
                               view=1 if edition.content.get('paper_mime')=='application/pdf' else None)
        if asset := next((f for f in source.files if f.slot=='outline'),None):
            topic = edition.content['paper_topic']
            outline = [row for row in json.loads(asset.data) if row.get('topic')==topic] or outline
    content = edition.content
    if not content.get('vocabulary'):
        content = dict(content,questions=student_questions(content.get('questions',[])),exam_material=practice_material(content))
    return render_template('bank/detail.html',entry=entry,edition=edition,content=content,
                           stage=stage,shared=shared,related=related,related_counts=related_counts,related_states=related_states,counts=counts,
                           continuation_task=continuation_task,writing_outline=writing_outline,
                           timed_paper=timed_eligible(entry,edition.content),paper_mode=exam_paper(entry),
                           paper_outline=student_outline(outline),paper_origin=paper_origin,
                           practice_count=practice_question_count(edition.content,outline),**review_data)


@bank.get('/items/<int:course_id>/share-qr.svg')
def share_qr(course_id):
    accessible(course_id, public_only=True)
    share_url = url_for('bank.detail', course_id=course_id, _external=True)
    code = qrcode.QRCode(box_size=10, border=4)
    code.add_data(share_url)
    image = io.BytesIO()
    code.make_image(image_factory=SvgPathFillImage).save(image)
    image.seek(0)
    return send_file(image, mimetype='image/svg+xml', download_name='deyan-course-qr.svg',
                     as_attachment=request.args.get('download') == '1')


def review_learning_tags(content):
    return REVIEW_COMMON_TAGS + REVIEW_TOPIC_TAGS.get(topic_name(content), ())


def course_reviews(course_id, content):
    condition = BankReview.course_id == course_id
    rows = db.session.execute(db.select(BankReview.stars, BankReview.tag, func.count()).where(condition)
                              .group_by(BankReview.stars, BankReview.tag))
    distribution = dict.fromkeys(range(1, 6), 0)
    tags = {}
    for stars, raw_tags, number in rows:
        distribution[stars] += number
        # Count the tags actually saved, including labels retired from the editor.
        for tag in set(raw_tags.split('|')) - {''}:
            tags[tag] = tags.get(tag, 0) + number
    total = sum(distribution.values())
    selected_tag = request.args.get('tag', '')
    if selected_tag not in tags:
        selected_tag = ''
    query = db.select(BankReview).options(joinedload(BankReview.author).joinedload(Learner.personal_profile)).where(condition)
    if selected_tag:
        # Match a whole tag, including legacy rows containing just one tag.
        query = query.where((db.literal('|') + BankReview.tag + db.literal('|')).contains(
            f'|{selected_tag}|', autoescape=True))
    reviews = db.paginate(query.order_by(BankReview.updated_at.desc(), BankReview.learner_id),
                          page=max(1,request.args.get('reviews',1,type=int)), per_page=8, error_out=False)
    author_ids = [review.learner_id for review in reviews.items]
    likes = replies = {}
    thread = request.args.get('thread', type=int)
    thread_page = None
    if author_ids:
        likes = {author: (count, bool(liked)) for author, count, liked in db.session.execute(
            db.select(BankReviewLike.review_author_id, func.count(),
                      func.max(case((BankReviewLike.learner_id == g.learner.id, 1), else_=0)))
            .where(BankReviewLike.course_id == course_id, BankReviewLike.review_author_id.in_(author_ids))
            .group_by(BankReviewLike.review_author_id)
        )}
        replies = dict(db.session.execute(db.select(BankReviewReply.review_author_id, func.count())
            .where(BankReviewReply.course_id == course_id, BankReviewReply.review_author_id.in_(author_ids))
            .group_by(BankReviewReply.review_author_id)).all())
        if thread in author_ids:
            thread_page = db.paginate(db.select(BankReviewReply).options(joinedload(BankReviewReply.author).joinedload(Learner.personal_profile))
                .where(BankReviewReply.course_id == course_id, BankReviewReply.review_author_id == thread)
                .order_by(BankReviewReply.id.desc()), page=max(1, request.args.get('replies', 1, type=int)),
                per_page=6, error_out=False)
    return dict(reviews=reviews, review_tags=review_learning_tags(content),
                review_difficulties=REVIEW_DIFFICULTIES, review_tag_limit=REVIEW_TAG_LIMIT,
                review_categories=sorted(tags.items(), key=lambda item: (-item[1], item[0])), selected_review_tag=selected_tag,
                review_likes=likes, review_replies=replies, review_thread=thread, thread_page=thread_page,
                distribution=distribution, review_total=total,
                average=sum(stars*n for stars,n in distribution.items())/total if total else None,
                my_review=db.session.get(BankReview, (course_id, g.learner.id)))


@bank.post('/items/<int:course_id>/review')
def review(course_id):
    _, edition = accessible(course_id, public_only=True, lock=True)
    stars = request.form.get('stars', type=int)
    difficulties = request.form.getlist('difficulty')
    difficulty = difficulties[0] if difficulties else ''
    tags = set(request.form.getlist('tag')) - {''}
    available_tags = review_learning_tags(edition.content)
    body = request.form.get('text', '').strip()
    if stars not in range(1, 6) or not 1 <= len(body) <= 800:
        abort(400, description='请选择 1–5 星并填写 1–800 字的评论。')
    if len(difficulties) > 1 or (difficulty and difficulty not in REVIEW_DIFFICULTIES):
        abort(400, description='题目难度最多选择一项。')
    if len(tags) > REVIEW_TAG_LIMIT or not tags.issubset(available_tags):
        abort(400, description=f'最多选择 {REVIEW_TAG_LIMIT} 个当前题型的学习感受标签。')
    if db.session.get(BankReview, (course_id, g.learner.id), with_for_update=True):
        abort(409, description='评论已发表。你可以删除自己的评论后重新发表。')
    labels = ([difficulty] if difficulty else []) + [tag for tag in available_tags if tag in tags]
    db.session.add(BankReview(course_id=course_id, learner_id=g.learner.id, stars=stars,
                              tag='|'.join(labels), text=body))
    db.session.commit()
    return redirect(url_for('bank.detail', course_id=course_id, origin=request.args.get('origin'), _anchor='reviews'))


def public_review(course_id, author_id):
    accessible(course_id, public_only=True, lock=True)
    return db.get_or_404(BankReview, (course_id, author_id), with_for_update=True)


@bank.post('/items/<int:course_id>/review/<int:author_id>/remove')
def remove_review(course_id, author_id):
    if author_id != g.learner.id:
        abort(404)
    record = public_review(course_id, author_id)
    # The composite comment key can be reused by a later post. Delete the
    # previous comment's interactions before removing it.
    for model in (BankReviewLike, BankReviewReply):
        db.session.execute(delete(model).where(model.course_id == course_id, model.review_author_id == author_id))
    db.session.delete(record)
    db.session.commit()
    return redirect(url_for('bank.detail', course_id=course_id, origin=request.args.get('origin'),
                            tag=request.args.get('tag') or None, _anchor='reviews'))


def review_return(course_id, author_id, *, open_thread=False):
    return redirect(url_for('bank.detail', course_id=course_id, origin=request.args.get('origin'),
        tag=request.args.get('tag') or None, reviews=request.args.get('reviews', type=int),
        thread=author_id if open_thread else request.args.get('thread', type=int),
        _anchor=f'comment-{author_id}'))


@bank.post('/items/<int:course_id>/review/<int:author_id>/like')
def review_like(course_id, author_id):
    public_review(course_id, author_id)
    state = request.form.get('liked')
    if state not in ('0', '1'):
        abort(400)
    key = dict(course_id=course_id, review_author_id=author_id, learner_id=g.learner.id)
    like = db.session.get(BankReviewLike, key, with_for_update=True)
    liked = state == '1'
    if liked and not like:
        db.session.add(BankReviewLike(**key))
    elif not liked and like:
        db.session.delete(like)
    db.session.commit()
    if request.accept_mimetypes.best == 'application/json':
        count = db.session.scalar(db.select(func.count()).select_from(BankReviewLike)
            .where(BankReviewLike.course_id == course_id, BankReviewLike.review_author_id == author_id))
        return jsonify(liked=liked, count=count)
    return review_return(course_id, author_id)


@bank.post('/items/<int:course_id>/review/<int:author_id>/reply')
def review_reply(course_id, author_id):
    public_review(course_id, author_id)
    body = request.form.get('text', '').strip()
    if not 1 <= len(body) <= 800:
        abort(400, description='回复需为 1–800 字。')
    db.session.add(BankReviewReply(course_id=course_id, review_author_id=author_id,
                                 learner_id=g.learner.id, text=body))
    db.session.commit()
    return review_return(course_id, author_id, open_thread=True)


@bank.post('/items/<int:course_id>/review/<int:author_id>/reply/<int:reply_id>/remove')
def remove_review_reply(course_id, author_id, reply_id):
    public_review(course_id, author_id)
    reply = db.first_or_404(db.select(BankReviewReply).where(
        BankReviewReply.id == reply_id, BankReviewReply.course_id == course_id,
        BankReviewReply.review_author_id == author_id, BankReviewReply.learner_id == g.learner.id))
    db.session.delete(reply)
    db.session.commit()
    return review_return(course_id, author_id, open_thread=True)


@bank.get('/items/<int:course_id>/files/<slot>')
def attachment(course_id,slot):
    if slot in ('layoutpdf','outline'):
        abort(404)
    accessible(course_id)
    return deliver_file(course_id, slot)


def archived_docx_layout(paper):
    try:
        return original_layout(paper.data)[0]
    except ValueError:
        return None


@bank.get('/items/<int:course_id>/original-figures/<slot>')
def original_figure(course_id, slot):
    entry, edition = accessible(course_id)
    if not (edition.content.get('archive_only') or edition.content.get('paper_based')):
        abort(404)
    paper = docx_attachment(entry)
    if paper is None:
        abort(404)
    try:
        _, assets = original_layout(paper.data)
    except ValueError:
        abort(404)
    if slot not in assets:
        abort(404)
    mime, data = assets[slot]
    return send_file(io.BytesIO(data), mimetype=mime, conditional=True)


def deliver_file(course_id,slot):
    asset = db.first_or_404(db.select(BankFile).where(BankFile.course_id==course_id,BankFile.slot==slot))
    inline = (slot in LISTENING_AUDIO or asset.mime in ('image/png', 'image/jpeg')
              or (request.args.get('view') == '1' and asset.mime in ('application/pdf','text/plain')))
    response = send_file(io.BytesIO(asset.data), mimetype=asset.mime, as_attachment=not inline,
                         download_name=asset.name, conditional=True)
    response.headers['Content-Security-Policy'] = (
        "default-src 'none'; frame-ancestors 'self'" if asset.mime=='application/pdf' and inline
        else "sandbox; default-src 'none'"
    )
    return response


@bank.post('/items/<int:course_id>/visibility')
def visibility(course_id):
    entry, _ = accessible(course_id,lock=True)
    if entry.owner_id != g.learner.id:
        abort(403)
    if request.form.get('version',type=int)!=entry.version:
        abort(409,description='可见范围已更新，请刷新后再试。')
    value = request.form.get('visibility')
    if value not in ('public','private'):
        abort(400)
    if value=='public':
        rights,source = request.form.get('rights',''),request.form.get('source','').strip()
        try:
            check_rights(entry.category,rights,source,True,request.form.get('confirm')=='yes')
        except ValueError as exc:
            abort(400,description=str(exc))
        entry.rights,entry.source = rights,source
    elif entry.visibility=='public':
        revoke_shares(course_id)
    entry.visibility=value
    db.session.commit()
    return redirect(url_for('bank.detail',course_id=course_id))


def revoke_shares(course_id):
    attempts = db.select(CourseAttempt.id).join(CourseEdition).where(CourseEdition.course_id==course_id)
    db.session.execute(update(BankParticipation).where(BankParticipation.attempt_id.in_(attempts),
        BankParticipation.shared.is_(True)).values(shared=False),execution_options={'synchronize_session':False})


@bank.post('/items/<int:course_id>/comments')
def comment(course_id):
    accessible(course_id,public_only=True,lock=True)
    text = request.form.get('text','').strip()
    if not 1 <= len(text) <= 800:
        abort(400,description='评论需为 1–800 字。')
    db.session.add(BankComment(course_id=course_id,learner_id=g.learner.id,text=text))
    db.session.commit()
    return redirect(url_for('bank.detail',course_id=course_id,origin=request.args.get('origin'),_anchor='discussion'))


@bank.post('/items/<int:course_id>/comments/<int:comment_id>/remove')
def remove_comment(course_id,comment_id):
    accessible(course_id,public_only=True,lock=True)
    item=db.first_or_404(db.select(BankComment).where(BankComment.id==comment_id,BankComment.course_id==course_id,
                                                     BankComment.learner_id==g.learner.id))
    db.session.delete(item)
    db.session.commit()
    return redirect(url_for('bank.detail',course_id=course_id,origin=request.args.get('origin'),_anchor='discussion'))


@bank.post('/answers/<int:attempt_id>/sharing')
def share_answer(attempt_id):
    attempt = db.first_or_404(db.select(CourseAttempt).where(CourseAttempt.id==attempt_id,
                                                              CourseAttempt.learner_id==g.learner.id))
    value = request.form.get('shared')
    if value not in ('yes','no'):
        abort(400)
    if value=='yes':
        accessible(attempt.edition.course_id,public_only=True,lock=True)
    participation=db.first_or_404(db.select(BankParticipation).where(
        BankParticipation.attempt_id==attempt_id,BankParticipation.public_at_submit.is_(True)).with_for_update())
    participation.shared=value=='yes'
    db.session.commit()
    return redirect(url_for('library.result',attempt_id=attempt_id,origin=request.args.get('origin')))


@bank.get('/items/<int:course_id>/answers/<int:attempt_id>')
def shared_answer(course_id,attempt_id):
    accessible(course_id,public_only=True)
    attempt = db.first_or_404(db.select(CourseAttempt).join(CourseEdition).join(BankParticipation,
        BankParticipation.attempt_id==CourseAttempt.id).where(CourseAttempt.id==attempt_id,CourseEdition.course_id==course_id,
        BankParticipation.shared.is_(True),BankParticipation.public_at_submit.is_(True)))
    return render_template('bank/answer.html',attempt=attempt,content=attempt.edition.content)


@admin.get('/', strict_slashes=False)
def dashboard():
    track = CourseEdition.content['track'].as_string()
    rows = db.session.execute(db.select(track, BankEntry.category, func.count())
        .select_from(Course).join(CourseEdition, CourseEdition.id == Course.published_id)
        .join(BankEntry, BankEntry.course_id == Course.id)
        .where(BankEntry.is_public, track.in_(PRACTICE_TRACKS), BankEntry.category.in_(CATEGORIES))
        .group_by(track, BankEntry.category))
    counts = {stage: dict.fromkeys(SECTIONS, 0) for stage in EXAM_STAGES}
    for name, category, count in rows:
        counts[stage_for({'track': name})][section_for(category)] += count
    return render_template('studio/dashboard.html',counts=counts)


BANK_STATES = {'published':'学习端可见', 'withdrawn':'已下架', 'all':'全部状态'}
BANK_SOURCES = {'all':'全部来源', 'platform':'平台资料', 'members':'用户分享'}


@admin.get('/banks')
def bank_index():
    stage = request.args.get('stage','senior')
    section = request.args.get('section','specials')
    state = request.args.get('state','published')
    source = request.args.get('source','all')
    filter_type = request.args.get('type','')
    if stage not in EXAM_STAGES or section not in SECTIONS or state not in BANK_STATES or source not in BANK_SOURCES:
        abort(404)
    types = STUDIO_KINDS if section == 'specials' else SECTIONS[section]
    if filter_type and filter_type not in types:
        abort(404)
    query = published_entries().where(BankEntry.visibility=='public', BankEntry.category.in_(SECTIONS[section]),
                                      CourseEdition.content['track'].as_string().in_(track_values(EXAM_STAGES[stage])))
    if state != 'all':
        query = query.where(BankEntry.blocked.is_(state == 'withdrawn'))
    if source != 'all':
        query = query.where(BankEntry.owner_id.is_(None) if source == 'platform' else BankEntry.owner_id.is_not(None))
    if filter_type:
        query = query.where((CourseEdition.content['kind'].as_string() if section == 'specials' else BankEntry.category) == filter_type)
    if term := request.args.get('q','').strip():
        query = query.where(CourseEdition.content['title'].as_string().icontains(term, autoescape=True))
    page = db.paginate(query.order_by(CourseEdition.id.desc()), per_page=15, error_out=False)
    drafts_page = max(1,request.args.get('drafts_page',1,type=int))
    if section=='papers':
        draft_query = exam_drafts().where(Course.draft['track'].as_string().in_(track_values(EXAM_STAGES[stage])))
        draft_search = request.args.get('draft_q','').strip()[:110]
        draft_status = request.args.get('draft_status','')
        if draft_search:
            draft_query = draft_query.where(Course.draft['title'].as_string().icontains(draft_search, autoescape=True))
        archive = Course.draft['exam_import']['archive'].as_boolean()
        if draft_status == 'original':
            draft_query = draft_query.where(archive.is_(True))
        elif draft_status == 'structured':
            draft_query = draft_query.where(or_(archive.is_(None), archive.is_(False)))
        drafts = db.paginate(draft_query.order_by(Course.draft['title'].as_string().desc(),Course.id.desc()),
                             page=drafts_page,per_page=15,error_out=False)
        draft_endpoint = 'admin.bank_exam_preview'
    elif section=='specials' and stage in STAGES:
        drafts = db.paginate(vocabulary_drafts(stage).order_by(Course.id.desc()),page=drafts_page,per_page=10,error_out=False)
        draft_endpoint = 'admin.bank_vocab_preview'
    else:
        drafts, draft_endpoint = None, None
    return render_template('bank/admin.html',page=page,import_drafts=drafts,admin_stage=stage,admin_section=section,
                           draft_endpoint=draft_endpoint,states=BANK_STATES,state=state,sources=BANK_SOURCES,source=source,
                           types=types,filter_type=filter_type)


def exam_import_page(error='', status=200, stage='senior'):
    if error and request.accept_mimetypes.best == 'application/json':
        return jsonify(error=error), status
    return render_template('bank/import_exam.html',error=error,admin_stage=stage,admin_section='papers'), status


def exam_import_ready(course_id, *, existing=False, endpoint='admin.bank_exam_preview'):
    preview = url_for(endpoint,course_id=course_id)
    if request.accept_mimetypes.best == 'application/json':
        return jsonify(preview=preview), 200 if existing else 201
    return redirect(preview)


def exam_import_bank():
    return redirect(url_for('admin.bank_index', stage='senior', section='papers'))


def exam_drafts():
    return db.select(Course).where(
        Course.seed_key.startswith('exam-import-'),
        Course.draft['exam_import']['operator_id'].as_integer() == g.operator.id)


def exam_draft(course_id, lock=False):
    query = exam_drafts().where(Course.id == course_id)
    return db.first_or_404(query.with_for_update() if lock else query)


def exam_fingerprint(paper):
    return 'exam-import-' + hashlib.sha256(paper.data).hexdigest()


def exam_title(paper):
    return re.sub(r'\s*[（(](?:空白卷|原卷|无答案)[）)]\s*$', '', Path(paper.name).stem).strip()


def stage_exam_draft(paper, category, title, operator_id, *, audio=None, allow_archive=False, track=STAGES['senior']):
    if not title or len(title) > 110:
        raise ValueError('试卷名称须为 1–110 字。')
    files = [paper] + ([audio] if audio else [])
    parts, images, warnings = [], {}, []
    parse_error = ''
    if paper.mime == 'application/pdf' or track!=STAGES['senior']:
        parse_error = '按原稿保留整卷，同时识别可分离的题型。'
    else:
        try:
            parts, images, warnings = parse_exam(paper.data)
        except ValueError as exc:
            parse_error = str(exc)
    if parse_error and not allow_archive:
        raise ValueError(parse_error)
    batch = {'parts':parts,'operator_id':operator_id,'warnings':warnings,
             'archive':bool(parse_error),'parse_error':parse_error,'format':Path(paper.name).suffix[1:].upper(),
             'copyright':scan_attachment(paper)}
    if parts:
        content = exam_content(title, parts, {}, missing_audio=not audio)
        del content['exam_material'], content['questions']
        files.extend(BankFile(slot=slot, mime=mime, data=data,
                              name=f'{slot}.{"png" if mime == "image/png" else "jpg"}')
                     for slot, (mime, data) in images.items())
        batch['upload_outline'] = [dict(label=g['label'],first=g['questions'][0]['number'],
                                        last=g['questions'][-1]['number'],count=len(g['questions']))
                                  for p in parts for g in p['groups']]
    else:
        content = {'title':title,'track':track}
        groups = recovered_groups(paper)
        batch['archive_topics'] = list(dict.fromkeys(g.topic for g in groups if g.kind))
        batch['upload_outline'] = [g.summary() for g in groups]
    content['exam_import'] = batch
    course = Course(seed_key=exam_fingerprint(paper), draft=content)
    course.bank = BankEntry(category=category, visibility='private', rights='personal', source='', files=files)
    return course


@click.command('import-exam-folder')
@click.argument('folder', type=click.Path(exists=True, file_okay=False, path_type=Path))
@click.option('--operator-id', type=int, help='Draft owner when multiple operators exist.')
@click.option('--apply', is_flag=True, help='Save drafts. The default is a dry run.')
@with_appcontext
def import_exam_folder(folder, operator_id, apply):
    if operator_id is None:
        operators = db.session.scalars(db.select(Operator.id).limit(2)).all()
        if len(operators) != 1:
            raise click.ClickException('Specify an existing operator with --operator-id.')
        operator_id = operators[0]
    elif db.session.get(Operator, operator_id) is None:
        raise click.ClickException('Operator does not exist.')

    totals = dict(structured=0, pdf=0, docx_original=0, existing=0)
    paths = sorted(path for path in folder.rglob('*') if path.is_file() and path.suffix.lower() in ('.pdf','.docx'))
    if not paths:
        raise click.ClickException('No PDF or DOCX files found.')
    seen = set()
    for path in paths:
        try:
            with path.open('rb') as stream:
                paper = upload_file(FileStorage(stream, filename=path.name), 'paper')
            fingerprint = exam_fingerprint(paper)
            if fingerprint in seen:
                totals['existing'] += 1
                continue
            seen.add(fingerprint)
            with db.session.no_autoflush:
                existing = db.session.scalar(db.select(Course).where(Course.seed_key == fingerprint))
            if existing:
                asset = next((asset for asset in existing.bank.files if asset.slot == 'paper'), None) if existing.bank else None
                if asset is None or asset.data != paper.data:
                    raise ValueError('Existing source file is missing or differs.')
                totals['existing'] += 1
                continue
            course = stage_exam_draft(paper, 'exam', exam_title(paper), operator_id, allow_archive=True)
            if apply:
                db.session.add(course)
        except (ValueError, OSError) as exc:
            db.session.rollback()
            raise click.ClickException(f'{path.name}: {exc}') from exc
        batch = course.draft['exam_import']
        if batch['parts']:
            totals['structured'] += 1
            click.echo(f'{path.name}: {len(batch["parts"])} sections')
        elif batch['format'] == 'PDF':
            totals['pdf'] += 1
        else:
            totals['docx_original'] += 1
            click.echo(f'{path.name}: {batch["parse_error"]}')
    if apply:
        db.session.commit()
    else:
        db.session.rollback()
    click.echo(f'{"Saved" if apply else "Dry run"}: {len(paths)} files, ' + ', '.join(f'{key}={value}' for key,value in totals.items()))


def vocabulary_drafts(stage=None):
    query = db.select(Course).where(
        Course.seed_key.startswith('vocab-doc-'),Course.latest_number==0,
        Course.draft['vocab_import']['operator_id'].as_integer()==g.operator.id)
    return query.where(Course.draft['track'].as_string()==STAGES[stage]) if stage else query


def vocabulary_draft(course_id, *, lock=False):
    query = vocabulary_drafts().where(Course.id==course_id)
    return db.first_or_404(query.with_for_update() if lock else query)


@admin.route('/banks/import-vocabulary', methods=['GET','POST'])
def bank_import_vocabulary():
    stage = request.args.get('stage','senior')
    if stage not in STAGES:
        abort(404)
    def form(error='', status=200):
        if error and request.accept_mimetypes.best=='application/json':
            return jsonify(error=error),status
        return render_template('bank/import_vocabulary.html',error=error,admin_stage=stage,admin_section='specials',
                               textbook_versions=TEXTBOOK_VERSIONS if stage=='senior' else {}),status
    if request.method=='GET':
        return form()
    try:
        file = upload_file(request.files.get('paper'),'paper')
        if not file or not file.name.lower().endswith(('.docx','.txt')):
            raise ValueError('请选择 DOCX 或 UTF-8 TXT 词汇文档。')
        title = request.form.get('title','').strip() or file.name.rsplit('.',1)[0]
        if not title or len(title)>100:
            raise ValueError('词汇包名称须为 1–100 字。')
        version = request.form.get('textbook_version','') if stage=='senior' else ''
        if version and version not in TEXTBOOK_VERSIONS:
            raise ValueError('请选择有效的教材版本。')
        fingerprint = f'vocab-doc-{stage}-' + hashlib.sha256(file.data).hexdigest()
        if existing := db.session.scalar(db.select(Course).where(Course.seed_key==fingerprint)):
            if existing.latest_number==0 and existing.draft['vocab_import']['operator_id']==g.operator.id:
                return exam_import_ready(existing.id,existing=True,endpoint='admin.bank_vocab_preview')
            raise ValueError('这份文件已在此学段导入，请到词汇专项查看。')
        entries = parse_words(file.data,file.name)
        data = dict(empty_course(),title=title,track=STAGES[stage],kind='词汇',bank_format=True,
                    vocab_import={'stage':stage,'operator_id':g.operator.id,'entries':entries,'copyright':scan_attachment(file),
                                  'textbook_version':version})
        course = Course(seed_key=fingerprint,draft=data)
        db.session.add(BankEntry(course=course,category='special',visibility='private',rights='personal',source='',files=[file]))
        db.session.commit()
    except ValueError as error:
        db.session.rollback()
        return form(str(error),400)
    except IntegrityError:
        db.session.rollback()
        if not db.session.scalar(db.select(Course.id).where(Course.seed_key==fingerprint)):
            raise
        return form('此文档已有导入记录。',409)
    return exam_import_ready(course.id,endpoint='admin.bank_vocab_preview')


def render_vocabulary_preview(course, error='', status=200):
    batch = course.draft['vocab_import']
    count = (len(batch['entries']) + VOCAB_PACK_SIZE - 1)//VOCAB_PACK_SIZE
    return render_template('bank/import_vocabulary_preview.html',course=course,batch=batch,count=count,
                           error=error,admin_stage=batch['stage'],admin_section='specials'),status


@admin.get('/banks/import-vocabulary/<int:course_id>')
def bank_vocab_preview(course_id):
    return render_vocabulary_preview(vocabulary_draft(course_id))


@admin.post('/banks/import-vocabulary/<int:course_id>/discard')
def bank_vocab_discard(course_id):
    course = vocabulary_draft(course_id,lock=True)
    stage = course.draft['vocab_import']['stage']
    db.session.execute(delete(BankFile).where(BankFile.course_id==course_id))
    db.session.execute(delete(BankEntry).where(BankEntry.course_id==course_id))
    db.session.delete(course)
    db.session.commit()
    flash('已删除未发布的词汇草稿。')
    return redirect(url_for('admin.bank_index',stage=stage,section='specials',type='词汇'))


@admin.post('/banks/import-vocabulary/<int:course_id>/publish')
def bank_vocab_publish(course_id):
    first = vocabulary_draft(course_id,lock=True)
    batch = first.draft['vocab_import']
    data = request.form
    rights,source = data.get('rights',''),data.get('source','').strip()
    try:
        check_rights('special',rights,source,True,data.get('confirm')=='yes',platform=True)
        proof = require_review(batch['copyright'],data,audio=False)
    except ValueError as error:
        return render_vocabulary_preview(first,str(error),400)
    entries = batch['entries']
    stage = batch['stage']
    packs = [entries[i:i+VOCAB_PACK_SIZE] for i in range(0,len(entries),VOCAB_PACK_SIZE)]
    title = first.draft['title']
    for i,words in enumerate(packs,1):
        name = f'{title} · 第 {i} 组' if len(packs)>1 else title
        content = {**vocabulary_pack(name,stage,words),'rights_review':proof,'vocabulary_source_id':first.id}
        if version := batch.get('textbook_version'):
            content['textbook_version'] = version
        if i==1:
            first.draft = content
            first.bank.rights,first.bank.source,first.bank.visibility = rights,source,'public'
            course = first
        else:
            course = Course(draft=content,latest_number=0)
            db.session.add(BankEntry(course=course,category='special',visibility='public',rights=rights,source=source))
        publish(course,g.operator.id)
    db.session.commit()
    flash(f'已发布 {len(entries)} 个词条，共 {len(packs)} 个词汇包。','success')
    return redirect(url_for('admin.bank_index',stage=stage,section='specials',type='词汇'))


@admin.route('/banks/import-exam', methods=['GET', 'POST'])
def bank_import_exam():
    stage = request.form.get('stage') or request.args.get('stage','senior')
    if stage not in EXAM_STAGES:
        abort(404)
    if request.method == 'GET':
        return exam_import_page(stage=stage)
    try:
        paper = upload_file(request.files.get('paper'), 'paper')
        if not paper or Path(paper.name).suffix.lower() not in ('.docx','.pdf'):
            raise ValueError('请选择 DOCX 或 PDF 原卷。')
        category = request.form.get('category', '')
        if category not in SECTIONS['papers']:
            raise ValueError('请选择历年真题或模拟卷。')
        title = request.form.get('title', '').strip() or exam_title(paper)
        fingerprint = exam_fingerprint(paper)
        existing = db.session.scalar(db.select(Course).where(Course.seed_key == fingerprint))
        if existing:
            if existing.draft.get('exam_import', {}).get('operator_id') == g.operator.id:
                flash('这份文件已有导入草稿，已打开原草稿。')
                return exam_import_ready(existing.id,existing=True)
            raise ValueError('同一份文件已导入题库或正在审核，请勿重复导入。')
        audio = upload_file(request.files.get('audio'), 'audio')
        course = stage_exam_draft(paper, category, title, g.operator.id, audio=audio,
                                 allow_archive=paper.mime=='application/pdf' or stage!='senior' or request.form.get('archive_fallback')=='yes',
                                 track=EXAM_STAGES[stage])
        db.session.add(course)
        db.session.commit()
    except ValueError as exc:
        db.session.rollback()
        return exam_import_page(str(exc),400,stage)
    except IntegrityError as exc:
        db.session.rollback()
        if not db.session.scalar(db.select(Course.id).where(Course.seed_key == fingerprint)):
            raise exc
        return exam_import_page('同一份文件已导入，请返回题库查看。',409,stage)
    return exam_import_ready(course.id)


def render_exam_preview(course, *, error='', status=200):
    batch = course.draft['exam_import']
    source = next((file for file in course.bank.files if file.slot=='paper'),None)
    scan = batch.get('copyright') or scan_attachment(source)
    template = 'bank/import_exam_archive.html' if batch.get('archive') else 'bank/import_exam_preview.html'
    return render_template(template, course=course, entry=course.bank, source=source,
                           batch=batch, copyright=scan, error=error, admin_stage=stage_for(course.draft), admin_section='papers'), status


@admin.get('/banks/import-exam/<int:course_id>')
def bank_exam_preview(course_id):
    return render_exam_preview(exam_draft(course_id))


@admin.get('/banks/import-exam/<int:course_id>/files/<slot>')
def bank_exam_draft_file(course_id, slot):
    exam_draft(course_id)
    return deliver_file(course_id, slot)


def docx_attachment(entry):
    return next((asset for asset in entry.files if asset.slot=='paper' and asset.name.lower().endswith('.docx')),None)


def source_pdf_upload(upload):
    asset = upload_file(upload,'paper')
    if asset is not None:
        if asset.mime!='application/pdf':
            raise ValueError('原版排印附件须为 PDF。')
        asset.slot = 'layoutpdf'
    return asset


def exam_original_entry(course_id):
    course = db.get_or_404(Course,course_id)
    if not (course.seed_key or '').startswith('exam-import-') or not course.bank:
        abort(404)
    if not course.published_id:
        return exam_draft(course_id).bank
    entry, _ = public_admin_item(course_id)
    return entry


@admin.get('/banks/exam-original/<int:course_id>')
def bank_exam_original(course_id):
    entry = exam_original_entry(course_id)
    paper = docx_attachment(entry)
    if not paper:
        abort(404)
    pdf = any(file.slot=='layoutpdf' for file in entry.files)
    try:
        layout, _ = original_layout(paper.data)
        error = ''
    except ValueError as exc:
        layout, error = None, str(exc)
    return render_template('bank/exam_original.html',entry=entry,layout=layout,has_pdf=pdf,
                           error=error,admin_stage='senior',admin_section='papers')


@admin.get('/banks/exam-original/<int:course_id>/files/<slot>')
def bank_exam_original_file(course_id,slot):
    entry = exam_original_entry(course_id)
    if slot in ('paper','layoutpdf'):
        return deliver_file(course_id,slot)
    source = docx_attachment(entry)
    if not source:
        abort(404)
    try:
        _, assets = original_layout(source.data)
    except ValueError:
        abort(404)
    if slot not in assets:
        abort(404)
    mime,data = assets[slot]
    return send_file(io.BytesIO(data),mimetype=mime,conditional=True)


@admin.post('/banks/exam-original/<int:course_id>/pdf')
def bank_exam_original_pdf(course_id):
    entry = exam_original_entry(course_id)
    db.session.execute(db.select(BankEntry.course_id).where(BankEntry.course_id==course_id).with_for_update()).scalar_one()
    try:
        pdf = source_pdf_upload(request.files.get('layout_pdf'))
        if not pdf or request.form.get('same_version')!='yes':
            raise ValueError('请上传从同一原卷导出的 PDF，并确认版本一致。')
    except ValueError as exc:
        flash(str(exc),'error')
        return redirect(url_for('admin.bank_exam_original',course_id=course_id))
    if existing := next((file for file in entry.files if file.slot=='layoutpdf'),None):
        existing.name,existing.mime,existing.data = pdf.name,pdf.mime,pdf.data
    else:
        entry.files.append(pdf)
    db.session.commit()
    flash('已添加同版 PDF，预览按 PDF 原页显示。','success')
    return redirect(url_for('admin.bank_exam_original',course_id=course_id))


@admin.post('/banks/import-exam/<int:course_id>/discard')
def bank_exam_discard(course_id):
    course = exam_draft(course_id, lock=True)
    if course.latest_number or course.draft['exam_import'].get('published_specials'):
        abort(409)
    db.session.execute(delete(BankFile).where(BankFile.course_id == course_id))
    db.session.execute(delete(BankEntry).where(BankEntry.course_id == course_id))
    db.session.delete(course)
    db.session.commit()
    flash('已删除未发布的导入草稿。')
    return exam_import_bank()


def copy_bank_file(file):
    return BankFile(slot=file.slot, name=file.name, mime=file.mime, data=file.data)


def listening_uploads(slots):
    return [asset for slot in slots if (asset:=upload_file(request.files.get(slot),slot))]


def replace_bank_file(entry, asset):
    previous = next((file for file in entry.files if file.slot==asset.slot),None)
    if previous:
        previous.name,previous.mime,previous.data = asset.name,asset.mime,asset.data
    else:
        entry.files.append(asset)


def recovered_groups(paper):
    try:
        return paper_groups(paper)
    except (ValueError,OSError,PyPdfError):
        return []


def save_archive_outline(course, groups):
    if groups:
        data = json.dumps([dict(group.summary(),topic=group.topic) for group in groups],ensure_ascii=False).encode('utf-8')
        replace_bank_file(course.bank,BankFile(slot='outline',name='outline.json',mime='application/json',data=data))


def publish_archive_specials(course, groups, operator_id, rights, source, review, paper):
    topics = {}
    for group in groups:
        if group.kind:
            topics.setdefault(group.topic,[]).append(group)
    created = 0
    for topic,rows in topics.items():
        # Keep the identifier independent of the parser ordering and student attempts.
        key = f'archive-topic-{course.id}-' + hashlib.sha256(topic.encode()).hexdigest()[:16]
        if db.session.scalar(db.select(Course.id).where(Course.seed_key==key)) is not None:
            continue
        content = dict(empty_course(),title=f'{topic} · {course.draft["title"]}'[:120],
                       track=course.draft['track'],kind=rows[0].kind,bank_format=True,graded_count=0,
                       paper_topic=topic,paper_mime=paper.mime,exam_source_id=course.id,rights_review=review,
                       paper_outline=[group.summary() for group in rows],
                       material='\n\n'.join(group.original for group in rows)[:40000],
                       questions=[dict(type='written',stem=group.label,
                                       number=group.first or i,reference='',explanation='') for i,group in enumerate(rows,1)])
        special = Course(draft=content,latest_number=0,seed_key=key)
        special.draft = interactive_archive(content,rows)
        files = [copy_bank_file(f) for f in course.bank.files if f.slot in LISTENING_AUDIO] if rows[0].kind=='听力' else []
        db.session.add(BankEntry(course=special,category='special',visibility='public',
                                 rights=rights,source=source,files=files))
        publish(special,operator_id)
        created += 1
    return created


def publish_exam_archive(course, operator_id, rights, source, review, paper, groups=()):
    course.draft = interactive_archive(paper_training_content(course.draft['title'],course.draft['track'],paper,review),groups)
    publish(course, operator_id)
    course.bank.visibility, course.bank.rights, course.bank.source = 'public', rights, source
    save_archive_outline(course,groups)


@click.command('upgrade-archive-exercises')
@click.option('--apply',is_flag=True,help='Publish new versions. Existing attempts retain the old versions.')
@click.option('--course',type=int,help='Limit to a whole-paper source ID.')
@click.option('--repair',is_flag=True,help='Recover additional questions without losing already verified questions.')
@with_appcontext
def upgrade_archive_exercises(apply,course,repair):
    """Give legacy whole papers and their topic splits a shared interactive question model."""
    editions = db.session.scalars(db.select(CourseEdition).join(Course,Course.published_id==CourseEdition.id)
        .join(BankEntry,BankEntry.course_id==Course.id).where(BankEntry.is_public,
            BankEntry.owner_id.is_(None),BankEntry.category.in_((*SECTIONS['papers'],'special')))).all()
    sources = {e.course_id:e for e in editions if e.content.get('paper_based') and (course is None or e.course_id==course)}
    specials = {}
    for e in editions:
        cid = e.content.get('exam_source_id')
        if cid in sources and e.content.get('paper_topic'):
            specials.setdefault(cid,[]).append(e)
    total,planned,skipped,questions,added,protected = len(sources),0,0,0,0,0
    drafts = set(db.session.scalars(db.select(CourseDraft.edition_id).distinct())) if repair else set()
    noted = set(db.session.scalars(db.select(ExerciseQuestionNote.scope).distinct())) if repair else set()
    for cid,source in sources.items():
        paper = db.session.scalar(db.select(BankFile).where(BankFile.course_id==cid,BankFile.slot=='paper'))
        if not paper:
            continue
        groups = recovered_groups(paper)
        for e in (source,*specials.get(cid,[])):
            if e.content.get('archive_interactive')==ARCHIVE_INTERACTION_VERSION and not repair:
                continue
            filtered = groups if e is source else [group for group in groups if group.topic==e.content['paper_topic']]
            revised = interactive_archive(e.content,filtered)
            if revised is e.content:
                skipped += 1
                continue
            if repair and (any(is_graded(q) for q in e.content.get('questions',[])) or not recovery_improves(e.content,revised)):
                skipped += 1
                continue
            if repair and (e.id in drafts or f'exam:{cid}' in noted or f'edition:{e.id}' in noted):
                skipped += 1
                protected += 1
                continue
            target = db.session.get(Course,e.course_id,with_for_update=apply)
            if target.published_id!=e.id or target.pending:
                skipped += 1
                continue
            planned += 1
            verified = sum(not q.get('archive_group') for q in revised['questions'])
            questions += verified
            previous_count = sum(not q.get('archive_group') for q in e.content['questions']) if e.content.get('exam_material') else 0
            added += verified-previous_count
            if course is not None or repair:
                click.echo(f'{e.course_id}: {e.content.get("paper_topic","whole")} items={len(revised["questions"])}')
            if apply:
                target.draft = revised
                publish(target,e.operator_id)
    if apply:
        db.session.commit()
    click.echo(f'papers={total} upgraded={planned if apply else 0} eligible={planned} unchanged={skipped} verified_items={questions}')
    if repair:
        click.echo(f'newly_recovered_question_slots={added} protected_editions={protected}')


@click.command('backfill-exam-specials')
@click.argument('folder',type=click.Path(exists=True,file_okay=False,path_type=Path))
@click.option('--apply',is_flag=True,help='Publish the identified splits. Otherwise report the plan.')
@with_appcontext
def backfill_exam_specials(folder, apply):
    keys = {('exam-import-' + hashlib.sha256(p.read_bytes()).hexdigest()) for p in folder.rglob('*')
            if p.is_file() and p.suffix.lower() in ('.pdf','.docx')}
    if not keys:
        raise click.ClickException('No PDF or DOCX files found.')
    query = db.select(Course).join(BankEntry, BankEntry.course_id==Course.id).where(
        Course.seed_key.in_(keys),Course.published_id.is_not(None),BankEntry.is_public,
        BankEntry.category.in_(SECTIONS['papers'])).order_by(Course.id)
    if apply:
        query = query.with_for_update()
    courses = db.session.scalars(query).all()
    structured = split = created = 0
    unreadable = []
    for course in courses:
        edition = db.session.get(CourseEdition,course.published_id)
        if not edition.content.get('paper_based'):
            structured += 1
            continue
        entry = course.bank
        paper = next((file for file in entry.files if file.slot=='paper'),None)
        groups = recovered_groups(paper) if paper else []
        if not any(group.kind for group in groups):
            unreadable.append(edition.content['title'])
        else:
            split += 1
        if apply and groups:
            save_archive_outline(course,groups)
            created += publish_archive_specials(course,groups,edition.operator_id,entry.rights,entry.source,
                                                edition.content.get('rights_review',{}),paper)
        if not apply:
            click.echo(f'{course.id} {edition.content["title"]}: {", ".join(dict.fromkeys(g.topic for g in groups if g.kind)) or "未识别"}')
    if apply:
        db.session.commit()
    click.echo(f'papers={len(courses)} structured={structured} split={split} created={created} unreadable={len(unreadable)}')
    for title in unreadable:
        click.echo('未拆分：'+title)


@click.command('publish-exam-archives')
@click.argument('folder', type=click.Path(exists=True, file_okay=False, path_type=Path))
@click.option('--operator-id', type=int, required=True)
@click.option('--skip-rights-check', is_flag=True, required=True, help='Record these releases as unreviewed.')
@with_appcontext
def publish_exam_archives(folder, operator_id, skip_rights_check):
    if not skip_rights_check or db.session.get(Operator, operator_id) is None:
        raise click.ClickException('An operator and the explicit --skip-rights-check option are required.')
    fingerprints = {}
    for path in sorted(folder.rglob('*')):
        if path.is_file() and path.suffix.lower() in ('.pdf','.docx'):
            fingerprints['exam-import-' + hashlib.sha256(path.read_bytes()).hexdigest()] = path.name
    if not fingerprints:
        raise click.ClickException('No PDF or DOCX files found.')
    courses = db.session.scalars(db.select(Course).where(Course.seed_key.in_(fingerprints)).order_by(Course.id).with_for_update()).all()
    if len(courses) != len(fingerprints):
        raise click.ClickException('Some of these files have not been imported.')
    pending = []
    for course in courses:
        entry = course.bank
        archive = bool(course.draft.get('archive_only') and entry and entry.is_public)
        if course.published_id and entry and entry.is_public and not archive:
            continue
        batch = course.draft.get('exam_import', {})
        paper = next((asset for asset in entry.files if asset.slot=='paper'), None) if entry else None
        draft = not course.latest_number and batch.get('archive') and batch.get('operator_id')==operator_id
        if not (archive or draft) or not paper or exam_fingerprint(paper) != course.seed_key:
            raise click.ClickException(f'{fingerprints[course.seed_key]} is not an eligible archived paper.')
        pending.append((course,paper,archive))
    for course,paper,archive in pending:
        rights = course.bank.rights if archive else 'unreviewed'
        source = course.bank.source if archive else ''
        review = course.draft.get('rights_review') if archive else {'status':'unreviewed'}
        groups = recovered_groups(paper)
        publish_exam_archive(course, operator_id, rights, source, review,paper,groups)
        publish_archive_specials(course,groups,operator_id,rights,source,review,paper)
    db.session.commit()
    click.echo(f'Published {len(pending)} paper-based trainings; {len(courses)-len(pending)} already playable.')


@admin.post('/banks/import-exam/<int:course_id>/publish')
def bank_exam_publish(course_id):
    course = exam_draft(course_id, lock=True)
    entry = course.bank
    batch = course.draft['exam_import']
    target = request.form.get('publish_target', 'both')
    publish_whole = target in ('whole','both') and not course.published_id
    publish_specials = target in ('specials','both') and not batch.get('published_specials')
    if not (publish_whole or publish_specials):
        abort(409)
    data = batch.get('publish_fields') or request.form
    rights, source = data.get('rights', ''), data.get('source', '').strip()
    parts = batch['parts']
    title = course.draft['title']
    try:
        check_rights(entry.category, rights, source, True, data.get('confirm') == 'yes', platform=True)
        if not parts:
            paper = next((asset for asset in entry.files if asset.slot=='paper'), None)
            if paper is None:
                raise ValueError('缺少试卷原件。')
            groups = recovered_groups(paper)
            can_split = any(g.kind for g in groups)
            if not publish_whole and not (publish_specials and can_split):
                raise ValueError('未识别到可独立作答的专项，仍可保留整卷。')
            has_audio = any(file.slot in LISTENING_AUDIO for file in entry.files)
            review = require_review(scan_attachment(paper), data, audio=has_audio,splitting=publish_specials and can_split)
            if publish_whole:
                publish_exam_archive(course, g.operator.id, rights, source, review,paper,groups)
            created = publish_archive_specials(course,groups,g.operator.id,rights,source,review,paper) if publish_specials and can_split else 0
            done = bool(batch.get('published_specials') or created or not can_split)
            if course.published_id and done:
                course.draft = {k:v for k,v in course.draft.items() if k!='exam_import'}
            else:
                course.draft = dict(course.draft,exam_import=dict(batch,published_specials=done))
            db.session.commit()
            flash((f'已发布整卷及 {created} 个题型专项。' if created else '整卷已进入真题模拟库。') if publish_whole
                  else f'{created} 个题型已进入专项库。','success')
            return redirect(url_for('admin.bank_preview' if course.published_id and done else 'admin.bank_exam_preview',course_id=course.id))
        audio = [] if batch.get('publish_fields') else listening_uploads(LISTENING_AUDIO)
        has_audio = bool(audio) or any(file.slot in LISTENING_AUDIO for file in entry.files)
        master = docx_attachment(entry)
        if master is None:
            raise ValueError('缺少原始 DOCX，请重新导入。')
        review = require_review(scan_docx(master.data),data,audio=has_audio,splitting=publish_specials)
        whole = exam_content(title, parts, data, missing_audio=not has_audio)
        specials = [exam_content(title, [part], data, special=True, missing_audio=not has_audio)
                    for part in parts] if publish_specials else []
    except ValueError as exc:
        return render_exam_preview(course, error=str(exc), status=400)

    for asset in audio:
        replace_bank_file(entry,asset)
    if publish_whole:
        course.draft = dict(whole, exam_source_id=course.id, rights_review=review)
        publish(course, g.operator.id)
        entry.visibility, entry.rights, entry.source = 'public', rights, source
    for content in specials:
        content['exam_source_id'] = course.id
        slots = figure_slots(content['exam_material'])
        files = [copy_bank_file(file) for file in entry.files
                 if file.slot in slots or (file.slot in LISTENING_AUDIO and content['kind'] == '听力')]
        special = Course(draft=content, latest_number=0)
        db.session.add(BankEntry(course=special, category='special', visibility='public',
                                 rights=rights, source=source, files=files))
        publish(special, g.operator.id)
    specials_done = bool(publish_specials or batch.get('published_specials'))
    if course.published_id and specials_done:
        course.draft = {key:value for key,value in course.draft.items() if key!='exam_import'}
    else:
        settings = {key:value for key,value in data.items() if key.startswith('key_') or key in (
            'rights','source','confirm','rights_reviewed','rights_evidence','audio_evidence')}
        course.draft = dict(course.draft, exam_import=dict(batch, published_specials=specials_done, publish_fields=settings))
    db.session.commit()
    flash('整卷和题型专项发布完成。' if course.published_id and specials_done else
          '整卷已进入真题模拟库。' if publish_whole else f'{len(specials)} 个题型已进入专项库。','success')
    if not (course.published_id and specials_done):
        return redirect(url_for('admin.bank_exam_preview',course_id=course.id))
    return exam_import_bank()


def public_admin_item(course_id):
    edition = db.first_or_404(published_entries().where(BankEntry.course_id==course_id,BankEntry.visibility=='public'))
    return edition.course.bank,edition


def exam_key_source(entry, content):
    if content.get('archive_only') or content.get('paper_based') or content.get('paper_topic'):
        return None
    return content.get('exam_source_id') or (entry.course_id if (entry.course.seed_key or '').startswith('exam-import-') else None)


@admin.route('/banks/<int:course_id>/answer-key',methods=['GET','POST'])
def bank_answer_key(course_id):
    if request.method=='POST':
        db.first_or_404(db.select(BankEntry).where(BankEntry.course_id==course_id,
                         BankEntry.visibility=='public').with_for_update())
    entry, edition = public_admin_item(course_id)
    if not (entry.course.seed_key or '').startswith('exam-import-') or not entry.course.draft.get('exam_material'):
        abort(404)
    def form(error='', status=200):
        return render_template('bank/answer_key.html',entry=entry,content=edition.content,edition=edition,error=error,
                               admin_stage=stage_for(edition.content),admin_section='papers'),status
    if request.method=='GET':
        return form()
    if request.form.get('edition_id',type=int)!=edition.id:
        return form('答案已被更新，请重新核对后保存。',409)
    try:
        questions = exam_answer_keys(edition.content['questions'],request.form,replace=True)
    except ValueError as error:
        return form(str(error),400)
    keyed = {q['number']:q for q in questions}
    linked = db.session.scalars(published_entries().where(Course.id!=course_id,
        CourseEdition.content['exam_source_id'].as_integer()==course_id,BankEntry.owner_id.is_(None),
        BankEntry.category=='special').order_by(Course.id)).all()
    updated = 0
    for current in (edition,*linked):
        updates = []
        for old in current.content['questions']:
            key = keyed.get(old['number'])
            field = {'choice':'answer','blank':'accepted','written':'reference'}[old['type']]
            updates.append(dict(old,**{field:key[field]}) if key else old)
        if updates==current.content['questions']:
            continue
        course = db.session.get(Course,current.course_id,with_for_update=True)
        batch = course.draft.get('exam_import')
        course.draft = dict(current.content,questions=updates,graded_count=sum(is_graded(q) for q in updates))
        replacement = publish(course,g.operator.id)
        if batch:
            settings = dict(batch.get('publish_fields',{}))
            for q in updates:
                key = q.get('answer') if q['type']=='choice' else ' | '.join(q['accepted']) if q['type']=='blank' else q['reference']
                settings[f'key_{q["number"]}'] = '' if key is None else chr(65+key) if isinstance(key,int) else key
            course.draft = dict(course.draft,exam_import=dict(batch,publish_fields=settings))
        # Only keys changed. Keep in-progress answers when moving to the new edition.
        db.session.execute(update(CourseDraft).where(CourseDraft.course_id==course.id,CourseDraft.edition_id==current.id)
                           .values(edition_id=replacement.id))
        updated += 1
    db.session.commit()
    flash(f'标准答案已保存，更新了 {updated} 份整卷或专项。' if updated else '标准答案没有变化。','success')
    return redirect(url_for('admin.bank_answer_key',course_id=course_id))


@admin.get('/banks/<int:course_id>')
def bank_preview(course_id):
    return render_bank_preview(*public_admin_item(course_id))


def render_bank_preview(entry, edition, *, audio_error='', status=200):
    is_original = bool((entry.course.seed_key or '').startswith('exam-import-') and docx_attachment(entry))
    review = edition.content.get('rights_review')
    copyright = (review or {}).get('document') or (scan_docx(docx_attachment(entry).data) if is_original else None)
    return render_template('bank/preview.html',entry=entry,content=edition.content,audio_error=audio_error,
                           key_source=exam_key_source(entry,edition.content),
                           objective_count=sum(q.get('type','choice')!='written' for q in edition.content['questions']),
                           listening_audio=LISTENING_AUDIO,
                           is_original=is_original and not (edition.content.get('archive_only') or edition.content.get('paper_based')),copyright=copyright,rights_review=review,
                           admin_stage=stage_for(edition.content),admin_section=section_for(entry.category)),status


@admin.post('/banks/<int:course_id>/listening-audio')
def bank_listening_audio(course_id):
    db.first_or_404(db.select(BankEntry).where(BankEntry.course_id==course_id,
                     BankEntry.visibility=='public').with_for_update())
    entry, edition = public_admin_item(course_id)
    if not (entry.course.seed_key or '').startswith('exam-import-') or not docx_attachment(entry):
        abort(404)
    try:
        assets = listening_uploads(('audio1','audio2'))
        if not assets:
            raise ValueError('请选择至少一节 MP3。')
        if request.form.get('rights_reviewed')!='yes':
            raise ValueError('请确认这些录音获准公开使用。')
        proof = evidence(request.form.get('audio_evidence',''),'听力音频授权依据')
    except ValueError as exc:
        return render_bank_preview(entry,edition,audio_error=str(exc),status=400)
    specials = db.session.scalars(published_entries().where(
        CourseEdition.content['exam_source_id'].as_integer()==course_id,
        CourseEdition.content['kind'].as_string()=='听力',
        BankEntry.owner_id.is_(None),BankEntry.category=='special')).all()
    for asset in assets:
        for special in specials:
            replace_bank_file(special.course.bank,copy_bank_file(asset))
        replace_bank_file(entry,asset)
    review = dict(edition.content.get('rights_review',{}))
    review['section_audio_evidence'] = {**review.get('section_audio_evidence',{}),**{asset.slot:proof for asset in assets}}
    edition.content = dict(edition.content,rights_review=review)
    entry.course.draft = dict(entry.course.draft,rights_review=review)
    db.session.commit()
    flash('分节听力音频已更新，整卷和听力专项已同步。','success')
    return redirect(url_for('admin.bank_preview',course_id=course_id,audio=1,_anchor='listening-audio'))


@admin.get('/banks/<int:course_id>/files/<slot>')
def bank_file(course_id,slot):
    public_admin_item(course_id)
    return deliver_file(course_id,slot)


@admin.post('/banks/<int:course_id>/availability')
def bank_availability(course_id):
    _, edition = public_admin_item(course_id)
    stage, section = stage_for(edition.content), section_for(edition.course.bank.category)
    entry=db.first_or_404(db.select(BankEntry).where(BankEntry.course_id==course_id,
                          BankEntry.visibility=='public').with_for_update().execution_options(populate_existing=True))
    if request.form.get('version',type=int)!=entry.version:
        raise StaleDataError()
    value=request.form.get('action')
    if value not in ('withdraw','restore'):
        abort(400)
    entry.blocked=value=='withdraw'
    if entry.blocked:
        revoke_shares(course_id)
    db.session.commit()
    flash('已从学习端下架。' if value=='withdraw' else '已恢复在学习端公开。')
    state = request.form.get('state')
    source = request.form.get('source')
    filter_type = request.form.get('type')
    return redirect(url_for('admin.bank_index',stage=stage,section=section,state=state if state in BANK_STATES else None,
                            source=source if source in BANK_SOURCES else None,q=request.form.get('q') or None,
                            type=filter_type if filter_type in (EXAM_KINDS if section == 'specials' else SECTIONS[section]) else None))


@bank.errorhandler(400)
@bank.errorhandler(409)
def invalid(error):
    return render_template('library/error.html',message=error.description),error.code


@click.command('init-banks')
@with_appcontext
def init_banks():
    with db.engine.begin() as conn:
        for table in (BankEntry.__table__, BankFile.__table__, TopicCover.__table__, CatalogSearch.__table__, BankComment.__table__, BankParticipation.__table__,
                      BankReview.__table__, BankReviewLike.__table__, BankReviewReply.__table__):
            table.create(conn,checkfirst=True)
    click.echo(f'Question banks ready. Imported {seed_courses()} new resources.')


@click.command('init-review-interactions')
@with_appcontext
def init_review_interactions():
    """Add the two comment interaction tables to an existing installation."""
    with db.engine.begin() as conn:
        for table in (BankReviewLike.__table__, BankReviewReply.__table__):
            table.create(conn, checkfirst=True)
    click.echo('Course comment likes and replies are ready.')
