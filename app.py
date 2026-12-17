"""Deci application factory. Imports never connect to or modify the database."""

import secrets
from pathlib import Path

from flask import Flask, g, jsonify, redirect, request, session, url_for
from sqlalchemy.exc import SQLAlchemyError
from werkzeug.middleware.proxy_fix import ProxyFix

from config import Config, application_database_url, database_url, service_settings
from ext import db


def create_app(config=None):
    app = Flask(__name__, instance_relative_config=True, static_folder=None)
    app.config.from_object(Config)
    app.config.update(service_settings())
    if config:
        app.config.update(config)
    if app.testing and "DECI_REDIS_URL" not in (config or {}):
        app.config["DECI_REDIS_URL"] = ""
    if not app.config.get("SQLALCHEMY_DATABASE_URI"):
        app.config["SQLALCHEMY_DATABASE_URI"] = database_url()
    secret = app.config.get("SECRET_KEY", "")
    if not secret or len(secret) < 32 or secret.startswith("replace-with"):
        raise RuntimeError("请配置 [MAIN] secret_key 或 DECI_SECRET_KEY，至少需要 32 个字符。")
    if app.config.get("SQLALCHEMY_BINDS"):
        raise RuntimeError("得词不允许额外数据库绑定。")
    Path(app.instance_path).mkdir(exist_ok=True)
    sql_url = application_database_url(app.config["SQLALCHEMY_DATABASE_URI"])
    if sql_url.get_backend_name() == "sqlite":
        app.config["SQLALCHEMY_ENGINE_OPTIONS"] = {}
    db.init_app(app)
    from deci.read_cache import init_cache
    init_cache(app, sql_url)
    hops = app.config.get("TRUST_PROXY_HOPS", 0)
    if hops:
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=hops, x_proto=hops)

    from deci.teaching_release import install_gate
    install_gate(app)
    register_features(app)
    register_request_handlers(app)
    register_system_routes(app)
    return app


def register_features(app):
    """Load route modules before registering their shared blueprints."""
    from deci import deci, challenge, daily, dictionary, station, friend_duel, lottery, exchange, shop_goods, spaced_review, inbox, orchard, referrals, desk_pk  # noqa: F401 - route registration
    from deci.service import api
    from deci.api import init_deci, staff_token
    from deci.challenge import list_answer_reviews, review_answer
    from deci.image_assets import atlas_images, image_url
    from deci.daily_settlement import (
        publish as daily_publish,
        cancel as daily_cancel,
        finalize_command as daily_finalize,
    )
    from deci.daily_content import prepare_daily, release_daily
    from deci.identity import create_operator
    from deci.challenge_release import form_availability, publish_unit
    from deci.challenge_mastery_content import extend_command as extend_mastery
    from deci.textbook_map import configure_map
    from deci.challenge_textbooks import build as build_textbooks, release as release_textbooks
    from deci.h04_audio import (
        plan_command as h04_plan,
        assemble_command as h04_assemble,
        publish_command as h04_publish,
    )
    from deci.h01_audio import release_h01
    from deci.h05_audio import plan_h05, release_h05
    from deci.challenge_inflections import release_inflections
    from deci.seven_games import plan_seven, release_seven
    from deci.training_audit import audit_training, audit_unit_practice
    from deci.product_audit import audit_product
    from deci.audio_level_depth import plan_audio_depth, release_audio_depth
    from deci.h01_level_depth import plan_h01_depth, release_h01_depth
    from deci.h03_level_depth import plan_h03_depth, release_h03_depth
    from deci.visual_level_depth import plan_visual_depth, release_visual_depth
    from deci.lexical_level_depth import release_lexical_levels
    from deci.reviewed_form_depth import release_reviewed_reading
    from deci.context_level_depth import release_reviewed_contexts
    from deci.attested_paraphrases import release_attested_paraphrases
    from deci.training_batch import install_training_batch, publish_full_training, stage_full_training
    from deci.morphology_depth import plan_morphology
    from deci.editorial_tail import writing_finish_plan, writing_finish_release
    from deci.cognate_level_depth import release_cognate_levels
    from deci.phrase_inflection import release_phrasal_levels
    from deci.mini_program import configure_wechat
    from deci.profile_features import support_inbox
    from deci.learning_reminders import send_reminders
    from deci.course_lab import (import_command as import_course_lab, import_mysql_command as import_course_mysql,
                                 preview as course_lab_preview)
    from deci.course_mysql import init_mysql_command as init_course_mysql
    from deci.phonics_store import command as course_phonics
    from deci.writing_games import writing
    from deci import textbook_games  # noqa: F401 - registers textbook practice routes
    from deci.course_book import import_book_command
    from deci.course_beijing import import_beijing
    from deci.course_book_import import import_mysql_textbook
    from deci.course_pep_grade9 import import_grade9_command
    from deci.course_pep_high1 import import_high1_command
    from deci import course_practice  # noqa: F401 - registers the local preview routes
    from deci import course_maze  # noqa: F401 - registers the local recognition maze
    from deci import course_sorting  # noqa: F401 - registers the local word sorting game
    from deci import course_route, course_missions  # noqa: F401 - registers account-owned textbook checkpoints
    from deci import course_content  # noqa: F401 - registers the textbook reader
    from deci import phonics_catalog  # noqa: F401 - free textbook training and private progress
    from deci import family, family_orders, teaching, member_benefits  # noqa: F401 - family services
    from deci import course_review  # noqa: F401 - optional review separated from route settlement
    from deci import companion_growth  # noqa: F401 - permanent learning milestones
    from deci.admin import admin, views as admin_views  # noqa: F401 - admin route registration

    app.register_blueprint(api)
    app.register_blueprint(course_lab_preview)
    app.register_blueprint(writing)
    app.register_blueprint(deci)
    app.register_blueprint(admin)
    app.jinja_env.globals.update(image_url=image_url, atlas_images=atlas_images)
    for command in (
        init_deci,
        staff_token,
        create_operator,
        form_availability,
        publish_unit,
        extend_mastery,
        configure_map,
        build_textbooks,
        release_textbooks,
        h04_plan,
        h04_assemble,
        h04_publish,
        release_h01,
        plan_h05,
        release_h05,
        release_inflections,
        plan_seven,
        release_seven,
        audit_training,
        audit_unit_practice,
        audit_product,
        plan_audio_depth,
        release_audio_depth,
        plan_h01_depth,
        release_h01_depth,
        plan_h03_depth,
        release_h03_depth,
        plan_visual_depth,
        release_visual_depth,
        release_lexical_levels,
        release_reviewed_reading,
        release_reviewed_contexts,
        release_attested_paraphrases,
        install_training_batch,
        publish_full_training,
        stage_full_training,
        plan_morphology,
        writing_finish_plan,
        writing_finish_release,
        release_cognate_levels,
        release_phrasal_levels,
        configure_wechat,
        list_answer_reviews,
        review_answer,
        daily_publish,
        release_daily,
        prepare_daily,
        daily_cancel,
        daily_finalize,
        support_inbox,
        send_reminders,
        import_course_lab,
        init_course_mysql,
        course_phonics,
        import_course_mysql,
        import_mysql_textbook,
        import_beijing,
        import_book_command,
        import_grade9_command,
        import_high1_command,
    ):
        app.cli.add_command(command)
    app.cli.add_command(init_deci, "init-db")


def register_request_handlers(app):
    from deci.identity import Learner

    public_media = {"deci.static", "deci.textbook_audio"}

    @app.before_request
    def load_browser_identity():
        g.learner = None
        if request.blueprint != "deci" or request.endpoint in public_media or request.endpoint == "deci.admin_art":
            return
        session.setdefault("csrf", secrets.token_urlsafe(32))
        if session.get("learner_id"):
            g.learner = db.session.get(Learner, session["learner_id"])

    @app.context_processor
    def browser_context():
        return {"csrf_token": session.get("csrf", "")}

    @app.after_request
    def response_headers(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "SAMEORIGIN"
        response.headers["Referrer-Policy"] = "same-origin"
        if request.endpoint not in public_media or (
            request.endpoint == "deci.textbook_audio" and response.status_code >= 400
        ):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.errorhandler(SQLAlchemyError)
    def database_failure(error):
        db.session.rollback()
        app.logger.error("Database unavailable: %s", type(error).__name__)
        return jsonify(code="DATABASE_UNAVAILABLE", message="学习服务暂时不可用。"), 503

    @app.errorhandler(404)
    def missing(error):
        return jsonify(code="NOT_FOUND", message="页面或接口不存在。"), 404

    @app.errorhandler(413)
    def too_large(error):
        return jsonify(code="CONTENT_TOO_LARGE", message="请求内容最多 8 MB。"), 413


def register_system_routes(app):
    from deci.identity import Learner, Operator
    from deci.mini_program import MiniProgramConfig
    from deci.store import DeciIdentity, DeciLock, DeciRecord

    @app.get("/")
    def home():
        return redirect(url_for("deci.screen"))

    @app.get("/health/live")
    def live():
        return jsonify(status="ok", application="deci")

    @app.get("/health/ready")
    def ready():
        for model in (Learner, Operator, DeciIdentity, DeciLock, DeciRecord, MiniProgramConfig):
            db.session.execute(db.select(model).limit(1))
        return jsonify(status="ok", database=db.engine.url.database)
