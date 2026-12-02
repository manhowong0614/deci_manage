"""Server-side WeChat credentials for the Deci mini program."""
import os
import re
from pathlib import Path
from tempfile import NamedTemporaryFile

import click
from cryptography.fernet import Fernet, InvalidToken
from flask import current_app
from flask.cli import with_appcontext
from sqlalchemy.dialects.mysql import insert

from ext import db
from . import store as s


class MiniProgramConfig(db.Model):
    __tablename__ = 'deci_mini_program_config'
    config_key = db.Column(db.String(32), primary_key=True)
    app_id = db.Column(db.String(64), nullable=False)
    app_secret_encrypted = db.Column(db.LargeBinary(512), nullable=False)
    updated_at = db.Column(db.DateTime, nullable=False, server_default=db.func.current_timestamp(),
                           onupdate=db.func.current_timestamp())


def cipher(*, initialize=False):
    key = current_app.config.get('DECI_CONFIG_KEY')
    if not key:
        path = Path(current_app.instance_path) / 'deci-config.key'
        if initialize and not path.exists():
            # Publish a complete, mode-0600 key even if two operators provision concurrently.
            with NamedTemporaryFile(dir=path.parent) as temp:
                temp.write(Fernet.generate_key())
                temp.flush()
                try:
                    os.link(temp.name, path)
                except FileExistsError:
                    pass
        key = path.read_bytes().strip()
    return Fernet(key)


def credentials():
    row = db.session.get(MiniProgramConfig, 'deci')
    s.check(row is not None, 'WECHAT_UNCONFIGURED', 503)
    try:
        return row.app_id, cipher().decrypt(row.app_secret_encrypted).decode('ascii')
    except (OSError, ValueError, InvalidToken):
        raise s.Failure('WECHAT_CONFIG_UNREADABLE', 503) from None


@click.command('deci-configure-wechat')
@click.argument('app_id')
@click.option('--app-secret', prompt='AppSecret', hide_input=True)
@with_appcontext
def configure_wechat(app_id, app_secret):
    """Save the server-side AppID and encrypted AppSecret in MySQL."""
    if not re.fullmatch(r'wx[0-9a-f]{16}', app_id) or not re.fullmatch(r'[0-9a-fA-F]{32}', app_secret):
        raise click.ClickException('AppID 或 AppSecret 格式无效。')
    if db.engine.dialect.name != 'mysql' or db.engine.url.database != 'deyan':
        raise click.ClickException('请连接 deyan MySQL 数据库。')
    MiniProgramConfig.__table__.create(db.engine, checkfirst=True)
    try:
        box = cipher(initialize=db.session.get(MiniProgramConfig, 'deci') is None)
        encrypted = box.encrypt(app_secret.encode('ascii'))
    except (OSError, ValueError):
        raise click.ClickException('无法读取得词配置加密密钥。') from None
    stmt = insert(MiniProgramConfig).values(config_key='deci', app_id=app_id, app_secret_encrypted=encrypted)
    db.session.execute(stmt.on_duplicate_key_update(app_id=app_id, app_secret_encrypted=encrypted,
                                                    updated_at=db.func.current_timestamp()))
    db.session.commit()
    click.echo('得词小程序配置已保存。')
