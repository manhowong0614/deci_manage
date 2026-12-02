import secrets
from datetime import datetime, timezone

from flask import Blueprint, abort, flash, g, redirect, render_template, request, session, url_for
from sqlalchemy import case, func, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm.exc import StaleDataError
from werkzeug.security import check_password_hash, generate_password_hash

from ext import db
from deyan.courses import (KINDS, SCHOOL_AUDIO, SCHOOL_TRACKS, STAGES, TRACKS, empty_course, invite_digest,
                           publish, read_draft, stage_for, track_label, track_values, validate)
from deyan.identities import allow_attempt, valid_credentials
from deyan.bank_content import check_rights
from deyan.models import BankEntry, Course, CourseAttempt, CourseEdition, Operator, OperatorInvite
from deyan.accounts import DUMMY_PASSWORD

admin = Blueprint('admin', __name__, url_prefix='/admin')


@admin.before_request
def require_operator():
    if request.endpoint not in {'admin.login', 'admin.activate'} and not g.operator:
        if request.method != 'GET':
            abort(403)
        return redirect(url_for('admin.login'))


def sign_in(operator):
    session.clear()
    session['operator_id'] = operator.id
    session['csrf'] = secrets.token_urlsafe(32)
    return redirect(url_for('admin.dashboard'))


@admin.route('/login', methods=['GET', 'POST'])
def login():
    if g.operator:
        return redirect(url_for('admin.dashboard'))
    if request.method == 'GET':
        return render_template('studio/login.html')
    if not allow_attempt('operator-login'):
        return render_template('studio/login.html', error='尝试次数较多，请 15 分钟后再试。'), 429
    email = request.form.get('email', '').strip().lower()
    password = request.form.get('password', '')
    operator = db.session.scalar(db.select(Operator).where(Operator.email == email))
    if valid_credentials(email, password) and check_password_hash(operator.password_hash if operator else DUMMY_PASSWORD, password) and operator:
        return sign_in(operator)
    return render_template('studio/login.html', error='运营账号或密码不正确。'), 400


@admin.route('/activate', methods=['GET', 'POST'])
def activate():
    if g.operator:
        return redirect(url_for('admin.dashboard'))
    if request.method == 'GET':
        return render_template('studio/login.html', activating=True)
    if not allow_attempt('operator-activate'):
        return render_template('studio/login.html', activating=True, error='尝试次数较多，请稍后再试。'), 429
    email = request.form.get('email', '').strip().lower()
    password = request.form.get('password', '')
    if not valid_credentials(email, password):
        return render_template('studio/login.html', activating=True, error='请填写有效邮箱和 10–128 位密码。'), 400
    digest = invite_digest(request.form.get('code', ''))
    claimed = db.session.execute(update(OperatorInvite).where(
        OperatorInvite.digest == digest, OperatorInvite.used.is_(False),
        OperatorInvite.expires_at > datetime.now(timezone.utc).replace(tzinfo=None),
    ).values(used=True))
    if claimed.rowcount != 1:
        db.session.rollback()
        return render_template('studio/login.html', activating=True, error='邀请码无效、已使用或已过期。'), 400
    operator = Operator(email=email, password_hash=generate_password_hash(password))
    db.session.add(operator)
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return render_template('studio/login.html', activating=True, error='此邮箱已有运营账号。'), 400
    return sign_in(operator)


@admin.post('/logout')
def logout():
    session.clear()
    return redirect(url_for('admin.login'))


def label(course):
    if course.published_id:
        if course.bank and course.bank.blocked:
            return '已下架'
        return '有未发布修改' if course.pending else '已发布'
    return '已下架' if course.latest_number else '草稿'


def editorial_courses():
    return (Course.draft['track'].as_string().in_(SCHOOL_TRACKS)
            & ~Course.bank.has(BankEntry.owner_id.is_not(None))
            & Course.draft['bank_format'].as_boolean().is_not(True))


@admin.get('/courses')
def courses():
    stage = request.args.get('stage','senior')
    if stage not in STAGES:
        abort(404)
    school = editorial_courses() & Course.draft['track'].as_string().in_(track_values(STAGES[stage]))
    live_course = Course.published_id.is_not(None) & ~Course.bank.has(BankEntry.blocked.is_(True))
    count, live, pending = db.session.execute(db.select(
        func.count(Course.id), func.count(case((live_course, 1))), func.count(case((Course.pending, 1))),
    ).where(school)).one()
    totals = {'courses': count, 'live': live, 'pending': pending,
              'attempts': db.session.scalar(db.select(func.count()).select_from(CourseAttempt).join(
                  CourseEdition).join(Course,Course.id==CourseEdition.course_id).where(school))}
    term = request.args.get('q', '').strip().casefold()
    state = request.args.get('state', '')
    query = db.select(Course).where(school).order_by(Course.updated_at.desc(), Course.id.desc())
    if term:
        query = query.where(Course.draft['title'].as_string().icontains(term, autoescape=True))
    states = {'草稿': Course.latest_number == 0,
              '已下架': ~live_course & (Course.latest_number > 0),
              '有未发布修改': live_course & Course.pending.is_(True),
              '已发布': live_course & Course.pending.is_(False)}
    if state in states:
        query = query.where(states[state])
    page = db.paginate(query, per_page=12, max_per_page=12, error_out=False)
    return render_template('studio/courses.html', rows=page.items, page=page, totals=totals, label=label,
                           admin_stage=stage, admin_section='specials')


def editor(course, content, message='', status=200, *, fixed_stage=None):
    return render_template('studio/edit.html', course=course, content=dict(content, track=track_label(content['track'])),
                           tracks=TRACKS, kinds=KINDS, error=message, label=label, school_audio=SCHOOL_AUDIO,
                           fixed_track=STAGES.get(fixed_stage), admin_stage=fixed_stage or stage_for(content),
                           admin_section='specials'), status


def school_course(course_id):
    return db.first_or_404(db.select(Course).where(
        Course.id == course_id, editorial_courses()))


def check_version(course):
    if request.form.get('version', type=int) != course.version:
        raise StaleDataError()


@admin.errorhandler(StaleDataError)
def conflict(error):
    db.session.rollback()
    return render_template('studio/problem.html', message='这门课已在另一页面更新。请返回课程列表，打开最新版再修改。'), 409


@admin.route('/courses/new', methods=['GET', 'POST'])
@admin.route('/courses/<int:course_id>/edit', methods=['GET', 'POST'])
def edit(course_id=None):
    course = school_course(course_id) if course_id else None
    fixed_stage = request.args.get('stage') if not course else None
    if fixed_stage is not None and fixed_stage not in STAGES:
        abort(404)
    content = course.draft if course else empty_course()
    if fixed_stage:
        content['track'] = STAGES[fixed_stage]
    if request.method == 'GET':
        return editor(course, content, fixed_stage=fixed_stage)
    if course:
        check_version(course)
    try:
        content = read_draft(request.form)
        if fixed_stage and content['track'] != STAGES[fixed_stage]:
            raise ValueError('请选择与当前课程包一致的学段。')
        validate(content)
    except ValueError as error:
        return editor(course, content, str(error), 400, fixed_stage=fixed_stage)
    if course is None:
        course = Course(draft=content)
        db.session.add(course)
    elif course.draft != content:
        course.draft = content
        course.pending = True
    db.session.commit()
    return redirect(url_for('admin.preview', course_id=course.id))


@admin.get('/courses/<int:course_id>/preview')
def preview(course_id):
    course = school_course(course_id)
    return course_preview(course)


def course_preview(course, error=''):
    current = db.session.get(CourseEdition, course.published_id) if course.published_id else None
    return render_template('studio/preview.html', course=course, content=course.draft, label=label, live_edition=current,
                           admin_stage=stage_for(course.draft), admin_section='specials', error=error)


@admin.post('/courses/<int:course_id>/publish')
def release(course_id):
    course = school_course(course_id)
    check_version(course)
    if course.pending or not course.published_id:
        try:
            rights = request.form.get('rights','')
            source = request.form.get('source','').strip()
            check_rights('special',rights,source,True,request.form.get('confirm')=='yes',platform=True)
            publish(course, g.operator.id)
            if course.bank:
                course.bank.rights, course.bank.source = rights, source
            else:
                db.session.add(BankEntry(course=course,category='special',visibility='public',rights=rights,source=source))
        except ValueError as error:
            return course_preview(course, str(error)), 400
        db.session.commit()
    flash('已保存新版本，课程仍处于下架状态。' if course.bank and course.bank.blocked else '课程已发布到学习端。')
    return redirect(url_for('admin.preview', course_id=course.id))


@admin.post('/courses/<int:course_id>/withdraw')
def withdraw(course_id):
    course = school_course(course_id)
    check_version(course)
    course.published_id = None
    db.session.commit()
    flash('已从学习端下架，已提交的学习记录仍可查看。')
    return redirect(url_for('admin.preview', course_id=course.id))
