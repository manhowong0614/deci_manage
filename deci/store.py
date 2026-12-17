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
    'FAMILY_DENIED':'双方确认绑定后才能操作。请刷新家庭列表。',
    'FAMILY_CODE':'家庭码无效、已使用或超过 10 分钟，请在孩子端重新生成。',
    'FAMILY_LIMIT':'家庭成员已达上限，请先解除不再使用的绑定。',
    'FAMILY_LINK':'请核对双方账号，已有申请时无需重复绑定。',
    'ORDER_DISABLED':'暂未开放售卖，只有指定验收账号可以模拟下单。',
    'ORDER_CHANGED':'订单状态或套餐已变化，请刷新后查看。',
    'TEACHER_LINK':'推荐已停用、来自自己或已接受其他推荐，请核对。',
    'MEMBER_CODE_INVALID':'请核对学员编号和邀请码。每个码仅限指定账号使用一次，7 天内有效。',
    'ACCOUNT_ROUND_REQUIRED':'请用开局时的账号继续这款游戏。',
    'DAILY_GAME_LIMIT':'这款游戏今天已玩两次。超级会员可以继续玩。',
    'TOOL_UNAVAILABLE':'当前题目无法使用这件道具。',
    'TOOL_ALREADY_USED':'这道题已经使用过这件道具。',
    'MISSION_REQUIRED':'请选择本课的闯关玩法。',
    'MISSION_NO_MATERIAL':'当前课次暂缺足够的教材题目。',
    'MISSION_LEGACY_ACTIVE':'请先完成当前正在进行的教材关卡。',
    'MISSION_SWITCH':'当前局正在进行，请确认结束本局再换玩法。',
    'MISSION_MANDATORY':'请按本课显示的能力要求开始挑战。',
    'MISSION_DAILY_LIMIT':'今天的挑战机会已用完，明天可继续。',
    'MISSION_REPAIR_REQUIRED':'请先完成本关补错，或刷新后继续挑战。',
    'MISSION_REPAIR_MATERIAL':'这款玩法没有可用的错题变式，请选择本课另一款玩法。',
    'MISSION_PRACTICE_DONE':'今天已经完成这项练习。',
    'MISSION_NOT_READY':'请开始计时后再作答。',
    'MISSION_NOT_EXPIRED':'还有作答时间。',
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
    'GARDEN_NEEDS_WORDS':'当前教材的可用词汇不足，请换一本教材。',
    'GARDEN_PRACTICE_DONE':'这册可配对的单词都练过了。回农场切换教材，再积攒新种子。',
    'ORCHARD_INVITE_EXPIRED':'农场邀请已过期，请让好友重新分享。',
    'ORCHARD_OWN_INVITE':'这是你自己的农场邀请。',
    'ORCHARD_FRIEND_REQUIRED':'接受邀请并成为农场好友后，就能互相串门。',
    'ORCHARD_PLOT_CHANGED':'这块地已更新，请刷新农场。',
    'ORCHARD_NOT_READY':'果实还没成熟，稍后再来。',
    'ORCHARD_NO_SEEDS':'种子用完了，可以去集市补货或学词领取。',
    'ORCHARD_WATER_UNAVAILABLE':'这株作物已浇过水或已经成熟。',
    'ORCHARD_FERTILIZER_UNAVAILABLE':'这株作物暂时不能施肥。',
    'ORCHARD_NO_WEEDS':'这块地的杂草已经清掉了。',
    'ORCHARD_WEEDS_UNAVAILABLE':'这块地暂时不能放杂草。',
    'ORCHARD_STEAL_UNAVAILABLE':'这茬果实已经被摘过，或只剩园主的最后一颗。',
    'ORCHARD_STOCK_CHANGED':'收成篮已更新，请刷新后再出售。',
    'ORCHARD_ORDER_CHANGED':'订单已更新，请查看今天的订单。',
    'ORCHARD_ORDER_DONE':'这份订单今天已经交付。',
    'ORCHARD_DAILY_INCOMPLETE':'完成今天的播种、收获和交付后即可领奖。',
    'ORCHARD_DAILY_CLAIMED':'今天的农事奖励已经领取。',
    'ORCHARD_MAX_LAND':'农场的地块已经开满。',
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
    'PK_GAME_UNAVAILABLE':'所选范围暂时没有足够的同桌 PK 题目。',
    'PK_NO_SHARED_LESSONS':'需要双方至少在本单元通过同一课，才能开始对战。',
    'PK_HOST_UNIT_INCOMPLETE':'请先通过本单元的全部课次，再发起整单元 PK。',
    'PK_UNIT_INCOMPLETE':'双方都要通过本单元的全部课次，才能开始整单元 PK。',
    'PK_SHARED_MATERIAL_SHORT':'共同学过的课还没有足够题目，请继续学习或请同桌换一种玩法。',
    'PK_WAITING_FOR_FRIEND':'同桌应战后才会生成双方共用的题目。',
    'PK_INVITE_OUTDATED':'这条邀请使用旧题源规则，请同桌重新发起对战。',
    'PK_REPORT_SCOPE':'只能将自己的战报用于同教材、同单元和同玩法的邀请。',
    'UNIT_MATCH_LOCKED':'通过本单元全部正式关卡后，才可开启整单元消消乐。',
    'WELFARE_NO_TRIAL':'游戏体验券已用完，可在今日福利查看。',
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
