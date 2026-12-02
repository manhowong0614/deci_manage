"""Upgrade existing MySQL learning accounts while retaining their IDs and credentials."""
import click
from sqlalchemy import inspect, text

from deyan.models import Learner, WechatIdentity, WechatLogin
from ext import db


@click.command('upgrade-login')
def upgrade_login():
    with db.engine.begin() as conn:
        if conn.dialect.name != 'mysql' or conn.engine.url.database != 'deyan':
            raise click.ClickException('该升级仅用于既有 MySQL deyan 数据库。')
        state = inspect(conn)
        columns = {c['name']: c for c in state.get_columns('learners')}
        changes = []
        comments = Learner.__table__.c
        for name, size in [('email', 254), ('password_hash', 255)]:
            if not columns[name]['nullable']:
                changes.append(f"MODIFY COLUMN {name} VARCHAR({size}) NULL COMMENT '{comments[name].comment}'")
        if 'phone' not in columns:
            changes.append(f"ADD COLUMN phone VARCHAR(16) NULL COMMENT '{comments.phone.comment}'")
        if not any(i.get('unique') and i['column_names'] == ['phone'] for i in state.get_indexes('learners')):
            changes.append('ADD UNIQUE KEY uq_learners_phone (phone)')
        if changes:
            conn.execute(text('ALTER TABLE learners '+', '.join(changes)))
        for table in (WechatIdentity.__table__, WechatLogin.__table__):
            table.create(conn, checkfirst=True)
    click.echo('Deyan login schema ready.')
