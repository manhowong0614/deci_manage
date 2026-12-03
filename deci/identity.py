"""Account storage and provisioning for Deci; existing account IDs stay stable."""

from datetime import datetime, timezone

import click
from flask.cli import with_appcontext
from werkzeug.security import generate_password_hash

from ext import db


def utcnow():
    return datetime.now(timezone.utc)


class Learner(db.Model):
    __tablename__ = "learners"
    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(254), unique=True)
    phone = db.Column(db.String(16), unique=True)
    nickname = db.Column(db.String(30), nullable=False)
    password_hash = db.Column(db.String(255))
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)


class Operator(db.Model):
    __tablename__ = "operators"
    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(254), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)


def new_learner(nickname, **credentials):
    user = Learner(nickname=nickname, **credentials)
    db.session.add(user)
    db.session.flush()
    return user


@click.command("deci-create-operator")
@click.argument("email")
@click.password_option(confirmation_prompt=True)
@with_appcontext
def create_operator(email, password):
    """Create an operator for subsequent deci-staff-token issuance."""
    email = email.strip().lower()
    if "@" not in email or len(email) > 254 or not 10 <= len(password) <= 128:
        raise click.ClickException("请输入有效邮箱及 10–128 位密码。")
    if db.session.scalar(db.select(Operator).where(Operator.email == email)):
        raise click.ClickException("运营账号已存在。")
    db.session.add(Operator(email=email, password_hash=generate_password_hash(password)))
    db.session.commit()
    click.echo("得词运营账号已创建。")
