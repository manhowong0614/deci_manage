"""Transaction-scoped, owner-partitioned Deci records in the application's database."""
from copy import deepcopy
from hashlib import sha256
import json
import time
from uuid import uuid4

from flask import g
from sqlalchemy.dialects.mysql import insert as mysql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from ext import db


class DeciLock(db.Model):
    __tablename__ = 'deci_write_locks'
    owner = db.Column(db.String(90), primary_key=True)


class DeciRecord(db.Model):
    __tablename__ = 'deci_records'
    owner = db.Column(db.String(90), primary_key=True)
    kind = db.Column(db.String(24), primary_key=True)
    digest = db.Column(db.String(64), primary_key=True)
    value = db.Column(db.JSON, nullable=False)


class DeciIdentity(db.Model):
    __tablename__ = 'deci_mini_identities'
    subject = db.Column(db.String(64), primary_key=True)
    learner_id = db.Column(db.Integer, db.ForeignKey('learners.id'), nullable=False, unique=True)


class Failure(Exception):
    def __init__(self, code, status=422, **details):
        self.payload = dict(code=code, message=MESSAGES.get(code, code), **details)
        self.status = status


MESSAGES = {
    'TEXTBOOK_SOURCE_UNAVAILABLE':'当前数据库尚未接入得言正式教材词表 deyan_vocab_entry。',
    'WECHAT_CONFIG_UNREADABLE':'服务端无法解密得词小程序配置。',
    'WECHAT_UNCONFIGURED':'服务端尚未配置小程序 AppID 或 AppSecret。',
    'NO_STOCK':'该物品已用完。', 'NO_PRACTICE_WORDS':'先完成一轮单词训练，再使用回想卡。',
    'EMPTY_BOOK':'本册暂无词条，请选择其他册次。',
    'INVALID_ACTION':'请求参数或当前题目的操作无效。', 'NOT_FOUND':'未找到该资源。',
    'SESSION_EXPIRED':'请重新登录。', 'ACTIVE_ROUND':'请先恢复或放弃进行中的回合。',
    'STALE_REVISION':'数据已更新，请刷新后重试。', 'KEY_REUSED':'该请求键已经用于其他操作。',
    'WRONG_STATE':'当前状态无法执行此操作。', 'CHAPTER_LOCKED':'请先通关前一关。',
    'ROUND_EXPIRED':'回合已过期。', 'NOT_DUE':'练习尚未到期。',
    'EMPTY_POOL':'当前没有可练词条。', 'ENTITLEMENT_REQUIRED':'请检查体验权益。',
    'INSUFFICIENT_COINS':'金币不足。', 'BOSS_REQUIRED':'本关须先完成首领试炼。',
}


def check(condition, code='INVALID_ACTION', status=422, **details):
    if not condition:
        raise Failure(code, status, **details)


def now():
    return int(time.time())


def uid():
    return uuid4().hex


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()


def lock(owner):
    # The upsert itself obtains an exclusive row lock (a write lock on SQLite).
    table = DeciLock.__table__
    if db.engine.dialect.name == 'sqlite':
        ins = sqlite_insert(table).values(owner=owner)
        stmt = ins.on_conflict_do_update(index_elements=['owner'], set_={'owner':ins.excluded.owner})
    else:
        ins = mysql_insert(table).values(owner=owner)
        stmt = ins.on_duplicate_key_update(owner=ins.inserted.owner)
    db.session.execute(stmt)


def row(kind, key, owner=None):
    return db.session.get(DeciRecord, (owner or g.owner, kind, digest(key)))


def get(kind, key, default=None, owner=None):
    item = row(kind, key, owner)
    return deepcopy(item.value if item else default)


def put(kind, key, value, owner=None):
    item = row(kind, key, owner)
    if item is None:
        item = DeciRecord(owner=owner or g.owner, kind=kind, digest=digest(key))
        db.session.add(item)
    item.value = deepcopy(value)
    return value


def records(kind, owner=None):
    return db.session.scalars(db.select(DeciRecord.value).where(
        DeciRecord.owner == (owner or g.owner), DeciRecord.kind == kind)).all()


def log_event(event, **fields):
    put('event', uid(), dict(event=event, at=now(), **fields))


def profile():
    return get('profile', 'me', dict(stage=None, xp=0, balance=0, member_until=0, books={},
                                    preferences=dict(theme='green', light='day', motion='full')))


def save_profile(value):
    put('profile', 'me', value)
