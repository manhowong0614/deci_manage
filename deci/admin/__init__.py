"""Session authentication for the independent DECI operations console."""

from functools import wraps
import hmac
import secrets

from flask import Blueprint, abort, flash, g, redirect, render_template, request, session, url_for
from sqlalchemy.exc import SQLAlchemyError
from werkzeug.security import check_password_hash, generate_password_hash

from ext import db
from .. import store as s
from ..identity import Operator
from ..image_assets import admin_sources

admin = Blueprint("deci_admin", __name__, url_prefix="/deci/admin", template_folder="../templates")
SESSION = "deci_admin_grant"
CSRF = "deci_admin_csrf"
TTL = 8 * 3600
WINDOW = 600
DUMMY = generate_password_hash(secrets.token_hex(24))


def csrf():
    return session.setdefault(CSRF, secrets.token_urlsafe(32))


def equal(left, right):
    return hmac.compare_digest(left.encode("utf-8"), right.encode("utf-8"))


def require_csrf():
    expected = session.get(CSRF, "")
    if not expected or not equal(expected, request.form.get("csrf", "")):
        abort(403, description="页面验证已过期，请刷新后重试。")


def record_action(actor, name, target):
    s.put(
        "admin_audit",
        s.uid(),
        dict(actor=actor.id, email=actor.email, action=name, target=target[:240], at=s.now()),
        owner="admin:audit",
    )


def grant_is_valid(operator, cookie, grant):
    return bool(
        grant
        and grant["expires"] > s.now()
        and equal(grant["nonce"], cookie.get("nonce", ""))
        and equal(grant["password_version"], s.digest(operator.password_hash))
    )


def locked_value(owner, kind, key):
    table = s.DeciRecord
    return db.session.scalar(
        db.select(table.value)
        .where(table.owner == owner, table.kind == kind, table.digest == s.digest(key))
        .with_for_update()
    )


def operator_required(view):
    @wraps(view)
    def guarded(*args, **kwargs):
        info = session.get(SESSION, {})
        operator = db.session.get(Operator, info["id"]) if type(info.get("id")) is int else None
        if operator:
            owner = f"staff:{operator.id}"
            grant = s.get("admin_session", "web", owner=owner)
            if grant_is_valid(operator, info, grant):
                if request.method == "POST":
                    require_csrf()
                    db.session.rollback()
                    s.lock(owner)
                    operator = db.session.scalar(db.select(Operator).where(Operator.id == info["id"]).with_for_update())
                    grant = locked_value(owner, "admin_session", "web")
                    if not operator or not grant_is_valid(operator, info, grant):
                        db.session.rollback()
                        session.pop(SESSION, None)
                        return redirect(url_for(".login"), code=303)
                g.operator = operator
                g.owner = owner
                return view(*args, **kwargs)
        session.pop(SESSION, None)
        return redirect(url_for(".login"), code=303 if request.method == "POST" else 302)

    return guarded


def attempts(owner, now):
    entry = locked_value(owner, "admin_login_limit", "current")
    fresh = entry and now - WINDOW < entry["start"] <= now
    return entry if fresh else dict(start=now, count=0)


def authentication(email, password):
    """Serialize attempts by address and known operator without exposing membership."""
    now = s.now()
    bucket = "admip:" + s.digest(request.remote_addr or "local")
    s.lock(bucket)
    source = attempts(bucket, now)
    if source["count"] >= 18:
        return None, 429
    operator = db.session.scalar(db.select(Operator).where(Operator.email == email))
    owner = f"staff:{operator.id}" if operator else None
    account = None
    if owner:
        s.lock(owner)
        account = attempts(owner, now)
    accepted = check_password_hash(operator.password_hash if operator else DUMMY, password)
    if account and account["count"] >= 8:
        source["count"] += 1
        s.put("admin_login_limit", "current", source, owner=bucket)
        db.session.commit()
        return None, 429
    if not operator or not accepted:
        source["count"] += 1
        s.put("admin_login_limit", "current", source, owner=bucket)
        if account:
            account["count"] += 1
            s.put("admin_login_limit", "current", account, owner=owner)
        db.session.commit()
        return None, 401
    nonce = secrets.token_urlsafe(32)
    s.put("admin_login_limit", "current", dict(start=now, count=0), owner=owner)
    s.put(
        "admin_session",
        "web",
        dict(nonce=nonce, expires=now + TTL, password_version=s.digest(operator.password_hash)),
        owner=owner,
    )
    record_action(operator, "login", "后台网页登录")
    db.session.commit()
    session[SESSION] = dict(id=operator.id, nonce=nonce)
    session[CSRF] = secrets.token_urlsafe(32)
    return operator, 200


@admin.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "GET":
        return render_template("admin/login.html", token=csrf())
    require_csrf()
    email = request.form.get("email", "").strip().casefold()
    password = request.form.get("password", "")
    if not 1 <= len(email) <= 254 or not 1 <= len(password) <= 128:
        return render_template("admin/login.html", token=csrf(), error="请输入运营邮箱与密码。"), 422
    operator, code = authentication(email, password)
    if operator:
        return redirect(url_for(".dashboard"), code=303)
    error = "尝试次数过多，请稍后再试。" if code == 429 else "邮箱或密码不正确。"
    return render_template("admin/login.html", token=csrf(), error=error), code


@admin.post("/logout")
@operator_required
def logout():
    entry = s.row("admin_session", "web")
    if entry and grant_is_valid(g.operator, session[SESSION], entry.value):
        db.session.delete(entry)
        record_action(g.operator, "logout", "后台网页退出")
    db.session.commit()
    session.pop(SESSION, None)
    session.pop(CSRF, None)
    flash("已退出管理后台。", "success")
    return redirect(url_for(".login"), code=303)


@admin.context_processor
def admin_context():
    return dict(admin_csrf=csrf)


@admin.after_request
def headers(response):
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' " + " ".join(admin_sources())
        + "; form-action 'self'; base-uri 'none'; frame-ancestors 'none'"
    )
    return response


@admin.errorhandler(400)
@admin.errorhandler(403)
@admin.errorhandler(404)
def admin_error(error):
    text = "未找到该记录。" if error.code == 404 else error.description
    return render_template("admin/error.html", title="无法完成操作", message=text), error.code


@admin.errorhandler(SQLAlchemyError)
def database_error(error):
    db.session.rollback()
    response = render_template("admin/error.html", title="数据库暂不可用", message="请稍后重试或检查服务连接。")
    return response, 503
