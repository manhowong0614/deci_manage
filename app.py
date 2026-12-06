"""得言 application factory. No database access or DDL on import."""
import secrets
from pathlib import Path

import click
from flask import Flask, g, jsonify, render_template, request, session
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError
from werkzeug.middleware.proxy_fix import ProxyFix

from config import Config
from ext import db


def create_app(config=None):
    app = Flask(__name__, instance_relative_config=True)
    from deyan.identities import PortalSessions
    app.session_interface = PortalSessions()
    app.config.from_object(Config)
    if config:
        app.config.update(config)
    url = make_url(app.config['SQLALCHEMY_DATABASE_URI'])
    if url.get_backend_name() != 'sqlite' and url.database != 'deyan':
        raise RuntimeError('得言只允许连接 deyan 数据库。')
    if app.config.get('SQLALCHEMY_BINDS'):
        raise RuntimeError('得言不允许额外数据库绑定。')
    if not app.config.get('SECRET_KEY') or len(app.config['SECRET_KEY']) < 32 or app.config['SECRET_KEY'].startswith('replace-with'):
        raise RuntimeError('请先运行 python tools/setup_local.py 生成 DEYAN_SECRET_KEY。')
    Path(app.instance_path).mkdir(exist_ok=True)
    if url.get_backend_name() == 'sqlite':
        app.config['SQLALCHEMY_ENGINE_OPTIONS'] = {}
    db.init_app(app)
    if app.config.get('TRUST_PROXY_HOPS'):
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=app.config['TRUST_PROXY_HOPS'], x_proto=app.config['TRUST_PROXY_HOPS'])
    from deyan.models import Learner, Operator
    from deyan.admin import admin
    from deyan.banks import backfill_exam_specials, bank, import_exam_folder, init_banks, init_review_interactions, publish_exam_archives, upgrade_archive_exercises
    from deyan.study import study, init_study
    from deyan.library import library
    from deyan.personal import init_personal_profiles
    from deyan.courses import register_commands, seed_courses, track_label
    from deyan.accounts import AUDIENCES
    from deyan.login_schema import upgrade_login
    from deyan.exam_layouts import refresh_exam_layouts
    from deyan.schema_comments import schema_comments
    from deyan.topic_covers import cover_asset, init_catalog_data, sync_topic_covers
    from deyan.routes import bp
    from deyan.public_locale import learner_ui, topic_english, translate
    from deyan.wechat import wechat
    from deyan.vocabulary import init_vocabulary_training, vocabulary
    from deci import deci
    from deci.service import api
    from deci import challenge, dictionary, shop_goods  # register textbook and dictionary routes
    from deci.challenge_release import form_availability, publish_unit
    app.cli.add_command(form_availability)
    app.cli.add_command(publish_unit)
    from deci.api import init_deci, staff_token
    from deci.mini_program import configure_wechat
    app.cli.add_command(configure_wechat)
    app.cli.add_command(init_deci)
    app.cli.add_command(staff_token)
    app.register_blueprint(api)
    app.register_blueprint(deci)
    app.register_blueprint(bp)
    app.register_blueprint(admin)
    app.register_blueprint(library)
    app.register_blueprint(bank)
    app.register_blueprint(study)
    app.register_blueprint(wechat)
    app.register_blueprint(vocabulary)
    app.jinja_env.globals.update(ui=learner_ui,t=translate,topic_cover=cover_asset,topic_english=topic_english)
    app.cli.add_command(init_catalog_data)
    app.cli.add_command(sync_topic_covers)
    app.cli.add_command(upgrade_login)
    app.cli.add_command(init_banks)
    app.cli.add_command(import_exam_folder)
    app.cli.add_command(backfill_exam_specials)
    app.cli.add_command(upgrade_archive_exercises)
    app.cli.add_command(publish_exam_archives)
    app.cli.add_command(init_review_interactions)
    app.cli.add_command(init_study)
    app.cli.add_command(init_vocabulary_training)
    app.cli.add_command(init_personal_profiles)
    app.cli.add_command(refresh_exam_layouts)
    app.cli.add_command(schema_comments)
    register_commands(app)

    @app.before_request
    def load_identity_and_protect_writes():
        g.learner = None
        g.operator = None
        if request.blueprint == 'deci_api':
            return
        if request.endpoint in ('static', 'deci.static', 'library.audio', 'wechat.callback'):
            return
        session.setdefault('csrf', secrets.token_urlsafe(32))
        if request.blueprint == 'admin':
            if session.get('operator_id'):
                g.operator = db.session.get(Operator, session['operator_id'])
        elif session.get('learner_id'):
            g.learner = db.session.get(Learner, session['learner_id'])
        if request.method in ('POST', 'PUT', 'PATCH', 'DELETE'):
            token = request.headers.get('X-CSRF-Token') or request.form.get('csrf_token', '')
            if not secrets.compare_digest(str(token).encode(), session['csrf'].encode()):
                return jsonify(error='页面已过期，请刷新后重试。'), 400

    @app.context_processor
    def context():
        return {'learner': g.get('learner'), 'operator': g.get('operator'),
                'csrf_token': session.get('csrf', ''), 'site_name': '得言',
                'audiences': AUDIENCES, 'track_label': track_label}

    @app.after_request
    def headers(response):
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['X-Frame-Options'] = 'SAMEORIGIN'
        response.headers['Referrer-Policy'] = 'same-origin'
        if request.endpoint not in ('static', 'deci.static', 'library.audio'):
            response.headers['Cache-Control'] = 'no-store'
        return response

    @app.errorhandler(SQLAlchemyError)
    def database_failure(error):
        db.session.rollback()
        app.logger.error('Database unavailable: %s', type(error).__name__)
        if request.path.startswith('/api/'):
            return jsonify(error='学习记录暂时无法保存，请稍后重试。'), 503
        return render_template('deyan/error.html', message='学习空间暂时无法连接，请稍后重试。'), 503

    @app.errorhandler(404)
    def missing(error):
        if request.path.startswith("/deci/v1/"):
            return jsonify(code="NOT_FOUND", message="接口不存在。"), 404
        return render_template('deyan/error.html', message='这个页面不存在。'), 404

    @app.errorhandler(413)
    def too_large(error):
        if request.blueprint == "deci_api":
            return jsonify(code="CONTENT_TOO_LARGE", message="请求内容最多 8 MB。"), 413
        if request.endpoint in ('bank.upload','admin.bank_upload','admin.bank_import_exam','admin.bank_exam_publish',
                                'admin.bank_exam_original_pdf','admin.bank_import_vocabulary','admin.bank_listening_audio'):
            if request.endpoint in ('admin.bank_import_exam','admin.bank_import_vocabulary') and request.accept_mimetypes.best == 'application/json':
                return jsonify(error='整次上传最多 8 MB，每个附件最多 6 MB。请缩小附件后重新上传。'), 413
            template = 'studio/problem.html' if request.blueprint == 'admin' else 'library/error.html'
            return render_template(template, message='整次上传最多 8 MB，每个附件最多 6 MB。请缩小附件后重新上传。'), 413
        if request.endpoint == 'library.personal_profile':
            return render_template('library/error.html', profile_panel=request.args.get('panel') == '1',
                                   message='头像图片不能超过 1 MB。'), 413
        return jsonify(error='内容太大，请导出备份并清理过大的图片。'), 413

    @app.get('/health/live')
    def live():
        return jsonify(status='ok', application='deyan')

    @app.get('/health/ready')
    def ready():
        from deyan.models import BankEntry, Course, CourseDraft, ExerciseNote, ExerciseQuestionNote, PersonalProfile, StudyPreference, TimedExam, TimedExamTotal, VocabularyProgress, Workspace, WritingAssessment
        for model in (Workspace, Course):
            db.session.execute(db.select(model.id).limit(1))
        db.session.execute(db.select(BankEntry.course_id).limit(1))
        db.session.execute(db.select(StudyPreference.learner_id).limit(1))
        db.session.execute(db.select(PersonalProfile.learner_id).limit(1))
        db.session.execute(db.select(CourseDraft.learner_id).limit(1))
        db.session.execute(db.select(ExerciseNote.learner_id).limit(1))
        db.session.execute(db.select(ExerciseQuestionNote.learner_id).limit(1))
        db.session.execute(db.select(WritingAssessment.attempt_id).limit(1))
        db.session.execute(db.select(TimedExam.id).limit(1))
        db.session.execute(db.select(TimedExamTotal.sitting_id).limit(1))
        db.session.execute(db.select(VocabularyProgress.learner_id).limit(1))
        return jsonify(status='ok', database='deyan')

    @app.cli.command('init-db')
    def init_db():
        """Initialize the two portals and import the reference curriculum once."""
        db.create_all()
        click.echo(f'Deyan schema ready. Imported {seed_courses()} courses.')

    return app
