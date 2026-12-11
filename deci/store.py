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
    'COURSE_ROUTE_NOT_READY':'这册教材的正式路线暂未开通。',
    'COURSE_CHECKPOINT_NOT_READY':'这一课的关卡素材还未齐全，已有进度不受影响。',
    'COURSE_REVIEW_EMPTY':'这一类暂时没有待练内容，可以先继续闯关。',
    'TEXTBOOK_SOURCE_UNAVAILABLE':'当前数据库尚未接入正式教材词表。',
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
    'CONTENT_UNPUBLISHED':'该单元尚未发布新版玩法题库。',
    'UNIT_LOCKED':'请先完成前置单元。', 'REVIEW_CHANGED':'复测列表已变更，请刷新。',
    'GROUP_UNAVAILABLE':'上次使用的题面已更新或停用，请重新开局。',
    'AUDIO_NOT_PLAYED':'请先播放该题要求的录音。', 'SPEECH_UNAVAILABLE':'录音判定暂不可用。',
    'NOT_ENROLLED':'请先报名本月每日挑战赛。', 'DAY_CHANGED':'日期已更新，请刷新后重试。',
    'DAILY_MAINTENANCE':'当前年级的今日赛暂未开放。', 'DAILY_ALREADY_STARTED':'请恢复今日原局。',
    'DAILY_PACK_CHANGED':'题包已更新，请重新加载音频。', 'AUDIO_NOT_READY':'音频未加载完成，未消耗机会。',
    'CONFIRM_REQUIRED':'请明确确认后继续。', 'GRADE_CAN_ONLY_RISE':'本月年级只能上调。',
    'GRADE_CHANGE_CLOSED':'本月年级变更已截止。', 'FINAL_FORFEIT_CONFIRM':'上调年级将放弃原决赛席位。',
    'NOT_ELIGIBLE':'当前档案尚未满足这项驿站操作的条件。',
    'DAY_ALREADY_COUNTED':'今天的成长机会已记录，明天再试。',
    'NO_ELIGIBLE_ITEM':'当前没有匹配的驿站内容，原进度已保留。',
    'SESSION_STALE':'这轮驿站内容的状态已更新，请刷新。',
    'CONTENT_PAUSED':'驿站内容暂不可用，原进度已保留。',
    'STATION_ACTIVE':'请先继续或结束进行中的驿站内容。',
    'STATION_ATTEMPTS':'今天的故事重试机会已用完。',
    'INVALID_CURSOR':'成长记录的位置已更新，请从第一页查看。',
    'SPACED_EMPTY':'当前没有到期的记忆卡，可先练一些单词。',
    'SPACED_CLOSED':'本组复习已结束或过期，请刷新复习计划。',
    'SPACED_CARD_CHANGED':'复习卡已切换，请刷新后继续。',
    'SPACED_NOT_REVEALED':'请先回忆并查看释义，再选择记得或忘了。',
    'INSUFFICIENT_COINS':'金币不足。', 'BOSS_REQUIRED':'本关须先完成首领试炼。',
    'AGREEMENT_REQUIRED':'请先阅读并同意当前版本的用户协议和隐私政策。',
    'INVALID_NICKNAME':'请输入有效的昵称，最多 30 字。',
    'SUPPORT_MESSAGE_REQUIRED':'请至少填写 4 个字。',
    'SUPPORT_CONTACT_REQUIRED':'请留下便于联系的方式。',
    'SUPPORT_SLOW_DOWN':'刚刚已提交，请稍后再试。',
    'REMINDER_UNCONFIGURED':'微信学习提醒尚未开通。',
    'REMINDER_CHECKIN':'请先完成今天的签到。',
    'DUEL_NO_MATERIAL':'当前教材没有足够的已发布词义题，请先选择同步教材。',
    'DUEL_EXPIRED':'这个好友邀请已过期。',
    'DUEL_FULL':'这个好友邀请已经被另一位同学接受。',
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


def profile(owner=None):
    return get('profile', 'me', dict(stage=None, xp=0, balance=0, member_until=0, books={},
                                    preferences=dict(theme='green', light='day', motion='full')), owner=owner)


def save_profile(value):
    put('profile', 'me', value)
