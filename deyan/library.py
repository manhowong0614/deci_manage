import base64
import secrets
from datetime import timedelta
from pathlib import Path

from flask import Blueprint, Response, abort, current_app, g, jsonify, redirect, render_template, request, send_file, session, url_for
from itsdangerous import BadSignature, URLSafeTimedSerializer
from sqlalchemy.exc import IntegrityError
from werkzeug.security import check_password_hash, generate_password_hash

from ext import db
from deyan.courses import EXAM_STAGES, KINDS, PRACTICE_TRACKS, SCHOOL_AUDIO, SCHOOL_TRACKS, TRACKS, WRITTEN, archived_clips, live_statement, track_values, visible_courses
from deyan.bank_content import is_graded, mark
from deyan.archive_exercises import practice_blocks, practice_material, student_questions
from deyan.exam_import import continuation_openings, inline_exam_modes, inline_exam_rows, original_layout, split_continuation
from deyan.exam_source import visible_source
from deyan.exercise_notes import NOTE_COLORS, NOTE_FONTS, NOTE_SIZES, note_view, store_note
from deyan.models import BankEntry, BankParticipation, Course, CourseAttempt, CourseDraft, CourseEdition, ExerciseNote, ExerciseQuestionNote, Learner, LearningProfile, StudyPreference, TimedExam, TimedExamTotal, WritingAssessment, utcnow
from deyan.study import lock_learner_progress, previous_reading_errors, review_attempts, stage_for
from deyan.accounts import AUDIENCES, login_identifier
from deyan.identities import allow_attempt
from deyan.routes import authenticated
from deyan.timed_exams import board_query, china_time, close_elapsed, close_exam, duration_label, exam_paper, now_ms, points_label, record_total, score_scheme, timed_eligible
from deyan.writing_ai import assess, assessment_config, writing_tasks

library = Blueprint('library', __name__, url_prefix='/learn')


@library.errorhandler(403)
def forbidden(error):
    return render_template('library/error.html', message='这个学习账号没有查看权限。'), 403


@library.errorhandler(400)
@library.errorhandler(409)
@library.errorhandler(410)
def unavailable(error):
    return render_template('library/error.html', message=error.description), error.code


@library.post('/logout')
@authenticated
def logout():
    session.clear()
    return redirect(url_for('deyan.learn'))


@library.route('/profile', methods=['GET', 'POST'])
@authenticated
def profile():
    if request.method == 'POST':
        audience = request.form.get('audience')
        if audience not in AUDIENCES:
            abort(400, description='请选择学生、家长或老师身份。')
        # Lock the parent so two first-time edits cannot create duplicate profiles.
        learner = db.session.get(Learner, g.learner.id, with_for_update=True, populate_existing=True)
        if learner.profile:
            learner.profile.audience = audience
        else:
            learner.profile = LearningProfile(audience=audience)
        db.session.commit()
        if request.args.get('panel') == '1':
            return redirect(url_for('library.profile', panel=1, saved='role'))
        return redirect(url_for('study.mine'))
    return render_template('library/profile.html')


@library.post('/profile/sign-in')
@authenticated
def add_password_login():
    def problem(message, status=400):
        return render_template('library/profile.html', login_error=message), status
    if not allow_attempt('learning'):
        return problem('尝试次数较多，请稍后再试。', 429)
    identifier = login_identifier(request.form.get('identifier', ''))
    password = request.form.get('password', '')
    if not identifier or not 10 <= len(password) <= 128:
        return problem('请填写有效邮箱或手机号，以及 10–128 位密码。')
    user = db.session.get(Learner, g.learner.id, with_for_update=True, populate_existing=True)
    field, value = identifier
    if getattr(user, field):
        return problem('这个账号已有该类型的登录名。')
    if user.password_hash and not check_password_hash(user.password_hash, password):
        return problem('当前密码不正确。')
    if not user.password_hash:
        user.password_hash = generate_password_hash(password)
    setattr(user, field, value)
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return problem('这个登录名已被使用。', 409)
    return redirect(url_for('library.profile', saved='login', panel=1 if request.args.get('panel') == '1' else None))


@library.get('/courses', strict_slashes=False)
def index():
    query = live_statement(g.learner.id if g.learner else None).where(
        ~Course.bank.has() | Course.bank.has(BankEntry.category=='special'))
    content = CourseEdition.content
    if track := request.args.get('track'):
        query = query.where(content['track'].as_string().in_(track_values(track)))
    if kind := request.args.get('kind'):
        query = query.where(content['kind'].as_string() == kind)
    term = request.args.get('q', '').strip()
    if term:
        query = query.where(content['title'].as_string().icontains(term, autoescape=True))
    page = db.paginate(query, per_page=12, max_per_page=12, error_out=False)
    return render_template('library/index.html', page=page, tracks=TRACKS, kinds=KINDS)


def current_edition(course_id):
    return db.first_or_404(live_statement(g.learner.id).where(Course.id == course_id))


def signer():
    return URLSafeTimedSerializer(current_app.secret_key, salt='published-course-attempt-v1')


def render_lesson(edition, ticket, **context):
    course_note = None if context.get('timed_mode') else db.session.get(ExerciseNote,(g.learner.id,edition.course_id))
    note_html, note_plain = note_view(course_note.body if course_note else '')
    openings = continuation_openings(edition.content)
    paper_layout = None
    paper_origin = None
    content = edition.content
    if content.get('paper_topic') or content.get('archive_interactive'):
        source = db.session.get(BankEntry,content.get('exam_source_id') or edition.course_id)
        if source and (source.course_id==edition.course_id or source.is_public):
            paper_origin = url_for('bank.attachment',course_id=source.course_id,slot='paper',
                                   view=1 if content.get('paper_mime')=='application/pdf' else None)
    if content.get('paper_based') and not content.get('archive_interactive') and content.get('paper_mime')!='application/pdf':
        paper = next((file for file in edition.course.bank.files if file.slot=='paper'),None)
        if paper is not None:
            try:
                paper_layout, _ = original_layout(paper.data)
                paper_layout = dict(paper_layout,blocks=practice_blocks(paper_layout['blocks']))
            except ValueError:
                pass
    cleaned_groups = practice_material(content)
    if edition.course.bank and not content.get('vocabulary'):
        material = content.get('material') or ''
        if content.get('paper_topic') or content.get('paper_based'):
            material = '\n'.join(b['text'] for b in practice_blocks({'text':ln} for ln in material.splitlines()))
        content = dict(content,questions=student_questions(content.get('questions',[])),material=material,
                       exam_material=cleaned_groups)
    return render_template('library/lesson.html',edition=edition,content=content,ticket=ticket,
                           paper_mode=exam_paper(edition.course.bank),paper_layout=paper_layout,paper_origin=paper_origin,
                           practice_material=cleaned_groups,
                           course_note=course_note,note_html=note_html,note_plain=note_plain,
                           note_fonts=NOTE_FONTS,note_colors=NOTE_COLORS,note_sizes=NOTE_SIZES,
                           openings=openings,split_continuation=split_continuation,visible_source=visible_source,
                           inline_rows=inline_exam_rows(content),**context)


@library.get('/courses/<int:course_id>')
@authenticated
def lesson(course_id):
    edition = current_edition(course_id)
    if timed_eligible(edition.course.bank,edition.content):
        sitting = db.session.scalar(active_exam(course_id))
        if sitting:
            return redirect(timed_url(sitting))
        return render_template('library/exam_ready.html',edition=edition,content=edition.content,
                               entry=edition.course.bank,minutes=current_app.config['TIMED_EXAM_SECONDS']//60,
                               duration=duration_label(current_app.config['TIMED_EXAM_SECONDS']*1000),
                               scheme=score_scheme(edition.content))
    draft = db.session.get(CourseDraft, (g.learner.id, course_id))
    ticket = signer().dumps([g.learner.id, course_id, edition.id, secrets.token_hex(16)])
    return render_lesson(edition,ticket,draft_revision=draft.revision if draft else '',
                         answers=draft.answers if draft and draft.edition_id == edition.id else None,
                         outdated=draft and draft.edition_id != edition.id)


def active_exam(course_id):
    return db.select(TimedExam).where(TimedExam.learner_id==g.learner.id,TimedExam.course_id==course_id,
                                    TimedExam.attempt_id.is_(None)).order_by(TimedExam.started_ms.desc()).limit(1)


def timed_url(sitting, question=None):
    return url_for('library.timed_lesson',course_id=sitting.course_id,sitting_id=sitting.id,
                   origin=request.args.get('origin'),_anchor=f'question-{question}' if question else None)


def timed_result_url(attempt_id):
    return url_for('library.result',attempt_id=attempt_id,origin=request.args.get('origin'))


def exam_access(course_id):
    edition = current_edition(course_id)
    if not timed_eligible(edition.course.bank,edition.content):
        abort(404)
    return edition


def owned_exam(course_id,sitting_id):
    return db.select(TimedExam).where(TimedExam.id==sitting_id,TimedExam.course_id==course_id,
                                    TimedExam.learner_id==g.learner.id)


@library.post('/courses/<int:course_id>/exam/start')
@authenticated
def start_timed_exam(course_id):
    lock_learner_progress(g.learner.id)
    edition = exam_access(course_id)
    sitting = db.session.scalar(active_exam(course_id).with_for_update())
    if sitting is not None:
        return redirect(timed_url(sitting))
    now = now_ms()
    sitting = TimedExam(id=secrets.token_hex(16),course_id=course_id,edition_id=edition.id,learner_id=g.learner.id,
                       started_ms=now,deadline_ms=now+current_app.config['TIMED_EXAM_SECONDS']*1000,
                       listed=not edition.content.get('paper_based') and edition.course.bank.category=='exam'
                       and edition.course.bank.is_public and request.form.get('listed')=='yes')
    db.session.add(sitting)
    db.session.commit()
    starting = request.form.get('question',type=int)
    return redirect(timed_url(sitting,starting if starting and 1<=starting<=len(edition.content['questions']) else None))


@library.get('/courses/<int:course_id>/exam/<sitting_id>')
@authenticated
def timed_lesson(course_id,sitting_id):
    current = exam_access(course_id)
    query = owned_exam(course_id,sitting_id)
    sitting = db.first_or_404(query)
    now = now_ms()
    if sitting.attempt_id is not None:
        return redirect(timed_result_url(sitting.attempt_id))
    if now>=sitting.deadline_ms:
        sitting = db.first_or_404(query.with_for_update().execution_options(populate_existing=True))
        result = close_exam(sitting,now,current.course.bank.is_public)
        db.session.commit()
        return redirect(timed_result_url(result))
    return render_lesson(sitting.edition,'',sitting=sitting,timed_mode=True,answers=sitting.answers,outdated=False,draft_revision='',
                         remaining_ms=max(0,sitting.deadline_ms-now_ms()),duration_label=duration_label)


def timed_reply(sitting, timestamp, result=None):
    wants_json = request.accept_mimetypes.best=='application/json'
    if result is not None:
        target = timed_result_url(result)
        return jsonify(result=target) if wants_json else redirect(target)
    if wants_json:
        return jsonify(revision=sitting.revision,remaining_ms=max(0,sitting.deadline_ms-timestamp))
    return redirect(timed_url(sitting))


@library.post('/courses/<int:course_id>/exam/<sitting_id>/<action>')
@authenticated
def timed_action(course_id,sitting_id,action):
    if action not in ('save','finish','expire'):
        abort(404)
    timestamp = now_ms()
    current = exam_access(course_id)
    sitting = db.first_or_404(owned_exam(course_id,sitting_id).with_for_update().execution_options(populate_existing=True))
    if sitting.attempt_id is not None:
        return timed_reply(sitting,timestamp,sitting.attempt_id)
    public = current.course.bank.is_public
    if timestamp>=sitting.deadline_ms:
        attempt = close_exam(sitting,timestamp,public)
        db.session.commit()
        return timed_reply(sitting,timestamp,attempt)
    if action=='expire':
        return timed_reply(sitting,now_ms())
    if request.form.get('exam_revision',type=int)!=sitting.revision:
        if request.accept_mimetypes.best=='application/json':
            return jsonify(error='另一页面已更新答卷，请刷新后继续。',reload=True),409
        abort(409,description='另一页面已更新答卷，请刷新后继续。')
    answers,_,_ = read_answers(sitting.edition.content,partial=True,timed=True)
    if sitting.answers!=answers:
        sitting.answers = answers
        sitting.revision += 1
    if action=='finish':
        result = close_exam(sitting,timestamp,public)
        db.session.commit()
        return timed_reply(sitting,timestamp,result)
    db.session.commit()
    return timed_reply(sitting,now_ms())


@library.get('/courses/<int:course_id>/leaderboard')
@authenticated
def exam_leaderboard(course_id):
    edition = exam_access(course_id)
    entry = edition.course.bank
    if entry.category!='exam' or not entry.is_public or edition.content.get('paper_based'):
        abort(404)
    if selected := request.args.get('edition',type=int):
        edition = db.first_or_404(db.select(CourseEdition).where(CourseEdition.id==selected,CourseEdition.course_id==course_id))
        if not timed_eligible(entry,edition.content):
            abort(404)
    scheme = score_scheme(edition.content)
    close_elapsed(course_id,now_ms())
    page = max(1,min(10000,request.args.get('page',1,type=int)))
    query,mine = board_query(course_id,edition.id,g.learner.id) if scheme['ready'] else (None,None)
    rows = db.session.execute(query.offset((page-1)*10).limit(11)).all() if query is not None else []
    template = 'library/_exam_leaderboard_panel.html' if request.args.get('panel')=='1' else 'library/exam_leaderboard.html'
    return render_template(template,edition=edition,content=edition.content,entry=entry,
                           scheme=scheme,mine=mine,
                           rows=rows[:10],page=page,has_more=len(rows)>10 and page<10000,
                           duration_label=duration_label,china_time=china_time,points_label=points_label)


@library.post('/records/<int:attempt_id>/leaderboard')
@authenticated
def exam_listing(attempt_id):
    attempt = own_attempt(attempt_id)
    entry = attempt.edition.course.bank
    if not entry or entry.category!='exam' or not entry.is_public:
        abort(404)
    sitting = db.first_or_404(db.select(TimedExam).where(TimedExam.attempt_id==attempt.id,
                        TimedExam.learner_id==g.learner.id).with_for_update())
    sitting.listed = request.form.get('listed')=='yes'
    db.session.commit()
    return redirect(url_for('library.result',attempt_id=attempt_id,origin=request.args.get('origin'),_anchor='exam-ranking'))


@library.route('/courses/<int:course_id>/note',methods=['GET','POST'])
@authenticated
def save_note(course_id):
    edition = current_edition(course_id)
    return exercise_note(edition)


@library.route('/courses/<int:course_id>/notes/<int:number>',methods=['GET','POST'])
@authenticated
def question_note(course_id, number):
    edition = current_edition(course_id)
    if number not in {q.get('number',i) for i,q in enumerate(edition.content['questions'],1)}:
        abort(404)
    return exercise_note(edition,number)


def exercise_note(edition, number=None):
    course_id = edition.course_id
    learner_id = g.learner.id
    if number is None:
        model, key = ExerciseNote, (learner_id,course_id)
    else:
        source = edition.content.get('exam_source_id')
        source = source or (course_id if (edition.course.seed_key or '').startswith('exam-import-') else None)
        scope = f'exam:{source}' if source else f'edition:{edition.id}'
        model, key = ExerciseQuestionNote, (learner_id,scope,number)
    entry = edition.course.bank
    can_share = bool(number is not None and entry and entry.is_public)
    if request.method=='GET':
        note = db.session.get(model,key)
        html,plain = note_view(note.body if note else '')
        peers, next_page = [], None
        if can_share:
            page = max(1,min(10000,request.args.get('page',1,type=int)))
            public_notes = db.session.execute(db.select(ExerciseQuestionNote.body,Learner.nickname)
                .join(BankEntry,BankEntry.course_id==ExerciseQuestionNote.shared_via)
                .join(Learner,Learner.id==ExerciseQuestionNote.learner_id)
                .where(ExerciseQuestionNote.scope==scope,ExerciseQuestionNote.number==number,
                       ExerciseQuestionNote.learner_id!=learner_id,BankEntry.is_public)
                .order_by(ExerciseQuestionNote.updated_at.desc(),ExerciseQuestionNote.learner_id).offset((page-1)*12).limit(13)).all()
            peers = [{'name':name,'html':str(note_view(body)[0])} for body,name in public_notes[:12]]
            next_page = page+1 if len(public_notes)>12 and page<10000 else None
        shared = bool(can_share and note and note.shared_via and
                      (shared_entry:=db.session.get(BankEntry,note.shared_via)) and shared_entry.is_public)
        return jsonify(html=str(html),plain=plain,revision=note.revision if note else '',
                       can_share=can_share,shared=shared,peers=peers,next_page=next_page)
    body = request.form.get('body','')
    wants_json = request.accept_mimetypes.best=='application/json'
    def invalid(message,status):
        if wants_json:
            return jsonify(error=message),status
        abort(status,description=message)
    try:
        body = store_note(body,request.form.get('body_format')=='html')
    except ValueError as error:
        return invalid(str(error),400)
    sharing = request.form.get('share')=='yes'
    if sharing and not can_share:
        return invalid('这份笔记不能公开。',400)
    lock_learner_progress(learner_id)
    note = db.session.get(model,key)
    if request.form.get('revision','')!=(note.revision if note else ''):
        return invalid('另一页面已保存这份笔记。请先复制当前内容，再重新打开页面。',409)
    if note is None:
        note = model(learner_id=learner_id,course_id=course_id) if number is None else model(learner_id=learner_id,scope=scope,number=number)
        db.session.add(note)
    note.body = body
    note.revision = secrets.token_hex(16)
    if number is not None:
        note.shared_via = course_id if sharing and body else None
    db.session.commit()
    if wants_json:
        return jsonify(revision=note.revision,shared=sharing and bool(body))
    return redirect(url_for('library.lesson',course_id=course_id,origin=request.args.get('origin'),_anchor='exercise-notes'))


@library.get('/courses/<int:course_id>/teaching')
@authenticated
def teaching(course_id):
    if g.learner.audience != 'teacher':
        abort(403)
    edition = current_edition(course_id)
    return render_template('library/teaching.html', edition=edition, content=edition.content)


@library.get('/courses/<int:course_id>/family')
@authenticated
def family(course_id):
    if g.learner.audience != 'parent':
        abort(403)
    edition = current_edition(course_id)
    return render_template('library/family.html', edition=edition, content=edition.content)


@library.post('/courses/<int:course_id>/submit')
@library.post('/courses/<int:course_id>/draft', endpoint='save_draft')
@authenticated
def submit(course_id):
    saving = request.endpoint == 'library.save_draft'
    ticket = request.form.get('ticket', '')
    try:
        user_id, signed_course, edition_id, nonce = signer().loads(ticket, max_age=86400)
    except BadSignature:
        abort(400, description='练习已过期，请重新打开课程。')
    if (user_id, signed_course) != (g.learner.id, course_id):
        abort(403)
    lock_learner_progress(user_id)
    def previous():
        return db.session.scalar(db.select(CourseAttempt).where(
            CourseAttempt.nonce == nonce, CourseAttempt.learner_id == user_id))
    existing = previous()
    if existing:
        return redirect(url_for('library.result', attempt_id=existing.id, origin=request.args.get('origin')))
    entry = db.session.scalar(db.select(BankEntry).where(BankEntry.course_id==course_id).with_for_update(read=True))
    if entry and not entry.is_public and entry.owner_id != user_id:
        abort(404)
    course = db.session.get(Course, course_id, with_for_update={'read':True})
    if not course or not course.published_id:
        abort(410, description='这门课已下架。')
    if saving and course.published_id != edition_id:
        abort(409, description='题目已更新，请打开新版重新作答。')
    edition = db.get_or_404(CourseEdition, edition_id)
    if edition.course_id != course_id:
        abort(400)
    content = edition.content
    if content['track'] not in (PRACTICE_TRACKS if entry and content.get('bank_format') else SCHOOL_TRACKS):
        abort(410, description='这门课已下架。')
    if timed_eligible(entry,content):
        abort(409,description='这份真题已启用限时作答，请重新打开试卷。')
    draft = db.session.get(CourseDraft, (user_id, course_id))
    revision = request.form.get('draft_revision')
    answers, score, error = read_answers(content, partial=saving)
    saved_page = 'deyan.learn' if request.args.get('origin') == 'today' else 'study.mine'
    if saving and draft and draft.edition_id == edition.id and draft.answers == answers and not error:
        return redirect(url_for(saved_page, saved=1))
    if (saving or revision is not None) and (revision or '') != (draft.revision if draft else ''):
        abort(409, description='另一页面已更新这份草稿。请重新打开练习以载入最新答案。')
    if error:
        return render_lesson(edition,ticket,error=error,answers=answers,draft_revision=revision or ''), 400
    if stage_for(content) in ('junior','senior') and not db.session.get(StudyPreference, user_id):
        db.session.add(StudyPreference(learner_id=user_id, stage=stage_for(content)))
    if saving:
        if not draft:
            draft = CourseDraft(learner_id=user_id, course_id=course_id)
            db.session.add(draft)
        draft.edition_id, draft.answers, draft.revision = edition.id, answers, secrets.token_hex(16)
        db.session.commit()
        return redirect(url_for(saved_page, saved=1))
    attempt = CourseAttempt(learner_id=user_id, edition_id=edition.id, nonce=nonce, answers=answers, score=score)
    db.session.add(attempt)
    if draft and revision == draft.revision:
        db.session.delete(draft)
    try:
        db.session.flush()
        if entry:
            db.session.add(BankParticipation(attempt_id=attempt.id,public_at_submit=entry.is_public,
                                            shared=entry.is_public and request.form.get('share')=='yes'))
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        attempt = previous()
        if not attempt:
            raise
    return redirect(url_for('library.result', attempt_id=attempt.id, origin=request.args.get('origin')))


def read_answers(content, partial, timed=False):
    answers = []
    score = None
    written = request.form.get('response', '').strip()
    error = ''
    if not content['questions'] and content['kind'] in WRITTEN:
        if not 1 <= len(written) <= 10000:
            error = '请填写 1–10000 字的作答。'
        answers.append(written)
    else:
        score = 0 if any(is_graded(q) for q in content['questions']) else None
        modes = inline_exam_modes(content)
        openings = continuation_openings(content)
        for i, question in enumerate(content['questions']):
            if question.get('type','choice')=='choice':
                name = f'answer_{i}'
                raw = request.form.get(name,'').strip()
                letter_mode = modes.get(question.get('number'))=='letter'
                selected = ord(raw.upper()) - ord('A') if letter_mode and len(raw)==1 and raw in 'ABCDEFGabcdefg' else request.form.get(name,type=int)
                if selected is None and partial and not raw:
                    answers.append(None)
                    continue
                if selected is None or not 0 <= selected < len(question['options']):
                    if timed:
                        answers.append(None)
                        continue
                    error = (f'第 {question["number"]} 题请填写 A–{"ABCDEFG"[len(question["options"])-1]}。'
                             if letter_mode and raw else '请完成每一道题后再提交。')
            else:
                starts = openings.get(question.get('number'))
                if starts and (f'answer_{i}_p1' in request.form or f'answer_{i}_p2' in request.form):
                    parts = [request.form.get(f'answer_{i}_p{n}','').strip() for n in (1,2)]
                    if timed:
                        parts = [part[:5000] for part in parts]
                    if any(len(p)>5000 for p in parts) or (not partial and not all(parts)):
                        error = f'第 {question["number"]} 题请续写两段，每段最多 5000 字。'
                    selected = '\n\n'.join(f'{start} {part}'.strip() for start,part in zip(starts,parts)) if any(parts) else ''
                    answers.append(selected)
                    continue
                selected = request.form.get(f'answer_{i}', '').strip()
                limit = 400 if question['type']=='blank' else 10000
                if timed:
                    selected = selected[:limit]
                if len(selected) > limit or (not partial and not selected and not (question.get('archive_group') or content.get('paper_topic'))):
                    error = f'第 {i+1} 题需要填写 1–{limit} 字。'
            answers.append(selected)
            if score is not None and mark(question,selected) is True:
                score += 1
    if partial and not timed and not any(a is not None and a != '' for a in answers):
        error = '先填一题，就可以保存草稿。'
    if content.get('paper_topic') and not partial and not any(answers):
        error = '请至少填写一部分作答。'
    return answers, score, error


@library.get('/records')
@authenticated
def history():
    query = db.select(CourseAttempt).where(CourseAttempt.learner_id == g.learner.id).order_by(CourseAttempt.id.desc())
    review = request.args.get('review') == '1'
    if review:
        query = review_attempts(g.learner.id).order_by(CourseAttempt.id.desc())
    page = db.paginate(query, per_page=15, max_per_page=15, error_out=False)
    concealed = {a.id for a in page.items if material_hidden(a.edition.course.bank)}
    return render_template('library/history.html', page=page, review=review,concealed=concealed,
                           previous_errors=previous_reading_errors(g.learner.id) if review else 0)


@library.get('/my-sheets')
@authenticated
def my_sheets():
    stage = request.args.get('stage','')
    if stage and stage not in EXAM_STAGES:
        abort(404)
    q = request.args.get('q','').strip()[:120]
    sort = request.args.get('sort','latest')
    attempt = db.select(CourseAttempt).join(CourseEdition,CourseEdition.id==CourseAttempt.edition_id)
    attempt = attempt.where(CourseAttempt.learner_id==g.learner.id)
    if q or stage:
        attempt = attempt.join(Course,Course.id==CourseEdition.course_id).where(visible_courses(g.learner.id))
    if stage:
        attempt = attempt.where(CourseEdition.content['track'].as_string().in_(track_values(EXAM_STAGES[stage])))
    if q:
        attempt = attempt.where(CourseEdition.content['title'].as_string().icontains(q,autoescape=True))
    order = CourseAttempt.id.asc() if sort=='oldest' else CourseAttempt.id.desc()
    page = db.paginate(attempt.order_by(order),per_page=16,max_per_page=16,error_out=False)
    rows = []
    for record in page.items:
        content = record.edition.content
        total = len(content.get('questions',())) or 1
        answered = sum(value is not None and (not isinstance(value,str) or bool(value.strip()))
                       for value in record.answers[:total])
        rows.append((record,answered,total,material_hidden(record.edition.course.bank)))
    return render_template('library/my_sheets.html',page=page,rows=rows,stage_filter=stage,q=q,sort=sort,active_nav='my-sheets')


def material_hidden(entry):
    return entry and not entry.is_public and entry.owner_id != g.learner.id


@library.get('/records/<int:attempt_id>')
@authenticated
def result(attempt_id):
    return render_result(own_attempt(attempt_id))


def own_attempt(attempt_id):
    return db.first_or_404(db.select(CourseAttempt).where(
        CourseAttempt.id == attempt_id, CourseAttempt.learner_id == g.learner.id))


def render_result(attempt, *, ai_error='', status=200):
    entry = attempt.edition.course.bank
    if material_hidden(entry):
        return render_template('bank/own_answers.html',attempt=attempt)
    active = db.session.scalar(live_statement(g.learner.id).where(Course.id == attempt.edition.course_id))
    participation = db.session.get(BankParticipation,attempt.id) if entry else None
    mistakes = [i for i, (q, value) in enumerate(zip(attempt.edition.content['questions'], attempt.answers))
                if mark(q, value) is False]
    tasks = writing_tasks(attempt.edition.content,attempt.answers)
    feedback = db.session.get(WritingAssessment,attempt.id) if tasks else None
    sitting = db.session.scalar(db.select(TimedExam).where(TimedExam.attempt_id==attempt.id))
    final_score = db.session.get(TimedExamTotal,sitting.id) if sitting else None
    return render_template('library/result.html', attempt=attempt, content=attempt.edition.content, active=active,
                           entry=entry,participation=participation,mistakes=mistakes,
                           show_ai=bool(tasks),ai_ready=bool(assessment_config(current_app.config)),
                           ai_feedback=feedback.reviews if feedback else None,ai_error=ai_error,
                           sitting=sitting,exam_scheme=score_scheme(attempt.edition.content) if sitting else None,
                           final_score=final_score,
                           duration_label=duration_label,china_time=china_time,points_label=points_label),status


@library.post('/records/<int:attempt_id>/writing-assessment')
@authenticated
def assess_writing(attempt_id):
    attempt = own_attempt(attempt_id)
    if material_hidden(attempt.edition.course.bank):
        abort(404)
    tasks = writing_tasks(attempt.edition.content,attempt.answers)
    if not tasks:
        abort(404)
    settings = assessment_config(current_app.config)
    def to_feedback():
        return redirect(url_for('library.result',attempt_id=attempt_id,origin=request.args.get('origin'),_anchor='writing-ai'))
    if not settings or request.form.get('consent')!='yes':
        return render_result(attempt,ai_error='写作评阅尚未启用。' if not settings else '请先同意发送本题内容和作答。',status=400)
    lock_learner_progress(g.learner.id)
    claim = db.session.get(WritingAssessment,attempt_id,with_for_update=True)
    if claim and claim.reviews:
        return to_feedback()
    now = utcnow()
    if claim and claim.updated_at.replace(tzinfo=None)>(now-timedelta(seconds=90)).replace(tzinfo=None):
        return render_result(attempt,ai_error='这份答卷正在评阅，请稍后刷新查看。',status=409)
    if claim is None:
        claim = WritingAssessment(attempt_id=attempt_id)
        db.session.add(claim)
    claim.updated_at = now
    db.session.commit()
    try:
        reviews = assess(settings,tasks)
    except (OSError,ValueError):
        db.session.delete(claim)
        db.session.commit()
        return render_result(attempt,ai_error='AI 评阅暂未返回可用结果，已保留答卷，可稍后重试。',status=502)
    claim.reviews = reviews
    sitting = db.session.scalar(db.select(TimedExam).where(TimedExam.attempt_id==attempt.id).with_for_update())
    if sitting:
        record_total(sitting,attempt,reviews)
    db.session.commit()
    return to_feedback()


@library.get('/audio/<int:clip_id>.mp3')
def audio(clip_id):
    if clip_id not in SCHOOL_AUDIO:
        abort(404)
    return send_file(Path(__file__).with_name('media') / 'school-book-club.mp3', mimetype='audio/mpeg', max_age=86400)


@library.get('/records/<int:attempt_id>/audio/<int:clip_id>.mp3')
@authenticated
def record_audio(attempt_id, clip_id):
    attempt = db.first_or_404(db.select(CourseAttempt).where(
        CourseAttempt.id == attempt_id, CourseAttempt.learner_id == g.learner.id))
    if material_hidden(attempt.edition.course.bank) or str(clip_id) not in map(str, attempt.edition.content['audio_ids']):
        abort(404)
    if clip_id in SCHOOL_AUDIO:
        return audio(clip_id)
    assets = archived_clips()
    if clip_id >= len(assets):
        abort(404)
    return Response(base64.b64decode(assets[clip_id]), mimetype='audio/mpeg',
                    headers={'Cache-Control': 'private, no-store'})
