from datetime import datetime, timezone
from sqlalchemy.dialects.mysql import MEDIUMBLOB
from sqlalchemy.ext.hybrid import hybrid_property
from ext import db


def utcnow():
    return datetime.now(timezone.utc)


class Learner(db.Model):
    __tablename__ = 'learners'
    __table_args__ = {'comment': '学习者登录账号'}
    id = db.Column(db.Integer, primary_key=True, comment='主键')
    email = db.Column(db.String(254), unique=True, comment='登录邮箱')
    phone = db.Column(db.String(16), unique=True, comment='登录手机号')
    nickname = db.Column(db.String(30), nullable=False, comment='显示昵称')
    password_hash = db.Column(db.String(255), comment='密码哈希')
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False, comment='创建时间')
    profile = db.relationship('LearningProfile', uselist=False, lazy='joined')
    personal_profile = db.relationship('PersonalProfile', uselist=False)

    @property
    def audience(self):
        return self.profile.audience if self.profile else 'student'


class LearningProfile(db.Model):
    __tablename__ = 'learning_profiles'
    __table_args__ = {'comment': '学习者身份与使用场景'}
    learner_id = db.Column(db.Integer, db.ForeignKey('learners.id'), primary_key=True, comment='学习者编号')
    audience = db.Column(db.String(12), nullable=False, comment='学习者使用场景')


class PersonalProfile(db.Model):
    __tablename__ = 'learner_personal_profiles'
    __table_args__ = {'comment': '学习者公开资料与头像'}
    learner_id = db.Column(db.Integer, db.ForeignKey('learners.id'), primary_key=True, comment='学习者编号')
    username = db.Column(db.String(20), unique=True, comment='公开用户名')
    bio = db.Column(db.String(140), nullable=False, default='', comment='个人简介')
    avatar = db.Column(db.String(12), nullable=False, default='default', comment='头像来源')
    avatar_version = db.Column(db.String(32), comment='头像版本')
    avatar_image = db.deferred(db.Column(db.LargeBinary().with_variant(MEDIUMBLOB(), 'mysql'), comment='自定义头像文件'))


class StudyPreference(db.Model):
    __tablename__ = 'study_preferences'
    __table_args__ = {'comment': '学习者学段偏好'}
    learner_id = db.Column(db.Integer, db.ForeignKey('learners.id'), primary_key=True, comment='学习者编号')
    stage = db.Column(db.String(10), nullable=False, comment='偏好学段')


class CourseDraft(db.Model):
    __tablename__ = 'learner_course_drafts'
    __table_args__ = {'comment': '学习者课程作答草稿'}
    learner_id = db.Column(db.Integer, db.ForeignKey('learners.id'), primary_key=True, comment='学习者编号')
    course_id = db.Column(db.Integer, db.ForeignKey('courses.id'), primary_key=True, comment='课程编号')
    edition_id = db.Column(db.Integer, db.ForeignKey('course_editions.id'), nullable=False, comment='课程版本编号')
    answers = db.Column(db.JSON, nullable=False, comment='作答内容')
    revision = db.Column(db.String(32), nullable=False, comment='并发保存版本')
    updated_at = db.Column(db.DateTime, default=utcnow, onupdate=utcnow, nullable=False, comment='最后更新时间')
    edition = db.relationship('CourseEdition')


class ExerciseNote(db.Model):
    __tablename__ = 'learner_exercise_notes'
    __table_args__ = {'comment': '学习者整份练习笔记'}
    learner_id = db.Column(db.Integer, db.ForeignKey('learners.id'), primary_key=True, comment='学习者编号')
    course_id = db.Column(db.Integer, db.ForeignKey('courses.id'), primary_key=True, comment='课程编号')
    body = db.Column(db.Text, nullable=False, default='', comment='笔记正文')
    revision = db.Column(db.String(32), nullable=False, comment='并发保存版本')
    updated_at = db.Column(db.DateTime, default=utcnow, onupdate=utcnow, nullable=False, comment='最后更新时间')


class ExerciseQuestionNote(db.Model):
    __tablename__ = 'learner_exercise_question_notes'
    learner_id = db.Column(db.Integer, db.ForeignKey('learners.id'), primary_key=True, comment='学习者编号')
    scope = db.Column(db.String(32), primary_key=True, comment='笔记关联的题目范围标识')
    number = db.Column(db.Integer, primary_key=True, comment='原卷题号')
    body = db.Column(db.Text, nullable=False, default='', comment='笔记正文')
    revision = db.Column(db.String(32), nullable=False, comment='并发保存版本')
    shared_via = db.Column(db.Integer, db.ForeignKey('bank_entries.course_id'), nullable=True, comment='用于共享该笔记的题库资料')
    updated_at = db.Column(db.DateTime, default=utcnow, onupdate=utcnow, nullable=False, comment='最后更新时间')
    __table_args__ = (db.Index('ix_question_notes_shared', 'scope', 'number', 'shared_via', 'updated_at'), {'comment': '学习者逐题笔记与共享状态'})


class WechatIdentity(db.Model):
    __tablename__ = 'wechat_identities'
    __table_args__ = {'comment': '微信身份与学习账号的绑定'}
    # Digest of AppID + OpenID. OpenIDs are case-sensitive within each official account.
    key = db.Column(db.String(64), primary_key=True, comment='公众号 AppID 与 OpenID 的组合摘要')
    learner_id = db.Column(db.Integer, db.ForeignKey('learners.id'), nullable=False, unique=True, comment='学习者编号')


class WechatLogin(db.Model):
    __tablename__ = 'wechat_logins'
    __table_args__ = {'comment': '微信扫码登录会话'}
    scene = db.Column(db.String(36), primary_key=True, comment='微信扫码场景编号')
    owner = db.Column(db.String(64), nullable=False, index=True, comment='发起扫码登录的浏览器标识')
    destination = db.Column(db.String(700), nullable=False, comment='登录成功后的跳转地址')
    expires_at = db.Column(db.DateTime, nullable=False, index=True, comment='到期时间')
    identity_key = db.Column(db.String(64), comment='微信身份摘要')
    consumed = db.Column(db.Boolean, nullable=False, default=False, comment='登录会话是否已使用')


class Workspace(db.Model):
    __tablename__ = 'learning_workspaces'
    __table_args__ = {'comment': '学习工作区状态'}
    id = db.Column(db.Integer, primary_key=True, comment='主键')
    learner_id = db.Column(db.Integer, db.ForeignKey('learners.id'), unique=True, nullable=False, comment='学习者编号')
    payload = db.Column(db.JSON, nullable=False, default=dict, comment='工作区状态数据')
    version = db.Column(db.Integer, nullable=False, default=0, comment='并发更新版本')
    updated_at = db.Column(db.DateTime, default=utcnow, onupdate=utcnow, nullable=False, comment='最后更新时间')


class VocabularyProgress(db.Model):
    __tablename__ = 'deyan_vocab_training_progress'
    __table_args__ = {'comment': '学习者词汇小课的跟打、默写和复习进度'}
    learner_id = db.Column(db.Integer, db.ForeignKey('learners.id'), primary_key=True, comment='学习者编号')
    scope = db.Column(db.String(210), primary_key=True, comment='教材小课或已发布词包组标识')
    cards = db.Column(db.JSON, nullable=False, default=dict, comment='各词条的阶段、熟悉度及下次复习时间')
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow, comment='最近一次训练时间')


class LoginThrottle(db.Model):
    __tablename__ = 'login_throttles'
    __table_args__ = {'comment': '登录尝试频率限制'}
    key = db.Column(db.String(64), primary_key=True, comment='登录限流键摘要')
    attempts = db.Column(db.Integer, nullable=False, default=0, comment='登录尝试次数')
    started_at = db.Column(db.DateTime, default=utcnow, nullable=False, comment='计数窗口开始时间')


class Operator(db.Model):
    __tablename__ = 'operators'
    __table_args__ = {'comment': '管理后台运营账号'}
    id = db.Column(db.Integer, primary_key=True, comment='主键')
    email = db.Column(db.String(254), unique=True, nullable=False, comment='登录邮箱')
    password_hash = db.Column(db.String(255), nullable=False, comment='密码哈希')
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False, comment='创建时间')


class OperatorInvite(db.Model):
    __tablename__ = 'operator_invites'
    __table_args__ = {'comment': '运营账号激活邀请'}
    digest = db.Column(db.String(64), primary_key=True, comment='邀请凭证摘要')
    expires_at = db.Column(db.DateTime, nullable=False, comment='到期时间')
    used = db.Column(db.Boolean, nullable=False, default=False, comment='邀请是否已使用')


class Course(db.Model):
    __tablename__ = 'courses'
    __table_args__ = {'comment': '课程编辑草稿及发布指针'}
    id = db.Column(db.Integer, primary_key=True, comment='主键')
    seed_key = db.Column(db.String(90), unique=True, comment='初始化或导入的去重标识')
    draft = db.Column(db.JSON, nullable=False, comment='课程当前编辑内容')
    version = db.Column(db.Integer, nullable=False, default=1, comment='并发更新版本')
    latest_number = db.Column(db.Integer, nullable=False, default=0, comment='最新发布版本序号')
    published_id = db.Column(db.Integer, index=True, comment='当前发布版本编号')
    pending = db.Column(db.Boolean, nullable=False, default=True, comment='是否有待发布更改')
    updated_at = db.Column(db.DateTime, default=utcnow, onupdate=utcnow, nullable=False, comment='最后更新时间')
    __mapper_args__ = {'version_id_col': version}
    bank = db.relationship('BankEntry', uselist=False, back_populates='course')


class CourseEdition(db.Model):
    __tablename__ = 'course_editions'
    id = db.Column(db.Integer, primary_key=True, comment='主键')
    course_id = db.Column(db.Integer, db.ForeignKey('courses.id'), nullable=False, index=True, comment='课程编号')
    course = db.relationship(Course)
    number = db.Column(db.Integer, nullable=False, comment='同一课程的发布版本序号')
    content = db.Column(db.JSON, nullable=False, comment='已发布课程内容快照')
    operator_id = db.Column(db.Integer, db.ForeignKey('operators.id'), comment='发布操作人编号')
    published_at = db.Column(db.DateTime, default=utcnow, nullable=False, comment='发布时间')
    __table_args__ = (db.UniqueConstraint('course_id', 'number'), {'comment': '课程已发布版本快照'})


class CourseAttempt(db.Model):
    __tablename__ = 'course_attempts'
    __table_args__ = {'comment': '学习者提交的作答记录'}
    id = db.Column(db.Integer, primary_key=True, comment='主键')
    learner_id = db.Column(db.Integer, db.ForeignKey('learners.id'), nullable=False, index=True, comment='学习者编号')
    author = db.relationship(Learner)
    edition_id = db.Column(db.Integer, db.ForeignKey('course_editions.id'), nullable=False, comment='课程版本编号')
    edition = db.relationship(CourseEdition)
    nonce = db.Column(db.String(32), nullable=False, unique=True, comment='答卷防重复提交标识')
    answers = db.Column(db.JSON, nullable=False, comment='作答内容')
    score = db.Column(db.Integer, comment='客观题得分')
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False, comment='创建时间')


class TimedExam(db.Model):
    __tablename__ = 'learner_timed_exams'
    id = db.Column(db.String(32), primary_key=True, comment='主键')
    learner_id = db.Column(db.Integer, db.ForeignKey('learners.id'), nullable=False, comment='学习者编号')
    course_id = db.Column(db.Integer, db.ForeignKey('courses.id'), nullable=False, comment='课程编号')
    edition_id = db.Column(db.Integer, db.ForeignKey('course_editions.id'), nullable=False, comment='课程版本编号')
    started_ms = db.Column(db.BigInteger, nullable=False, comment='开考时间戳（毫秒）')
    deadline_ms = db.Column(db.BigInteger, nullable=False, comment='交卷截止时间戳（毫秒）')
    finished_ms = db.Column(db.BigInteger, comment='结束时间戳（毫秒）')
    elapsed_ms = db.Column(db.BigInteger, comment='作答时长（毫秒）')
    revision = db.Column(db.Integer, default=0, nullable=False, comment='并发保存版本')
    answers = db.Column(db.JSON, nullable=True, comment='作答内容')
    attempt_id = db.Column(db.Integer, db.ForeignKey('course_attempts.id'), unique=True, comment='作答记录编号')
    timed_out = db.Column(db.Boolean, default=False, nullable=False, comment='是否到时自动交卷')
    listed = db.Column(db.Boolean, default=False, nullable=False, comment='是否公开到排行榜')
    score_units = db.Column(db.Integer, comment='得分的整数存储值')
    edition = db.relationship(CourseEdition)
    __table_args__ = (
        db.Index('ix_timed_exam_active', 'learner_id', 'course_id', 'attempt_id'),
        db.Index('ix_timed_exam_board', 'course_id', 'edition_id', 'listed', 'score_units'),
        {'comment': '学习者限时考试会话'},
    )


class TimedExamTotal(db.Model):
    __tablename__ = 'learner_timed_exam_totals'
    __table_args__ = {'comment': '限时考试最终总分'}
    sitting_id = db.Column(db.String(32), db.ForeignKey('learner_timed_exams.id', ondelete='CASCADE'), primary_key=True, comment='限时考试会话编号')
    score_units = db.Column(db.Integer, nullable=False, comment='得分的整数存储值')


class WritingAssessment(db.Model):
    __tablename__ = 'learner_writing_assessments'
    __table_args__ = {'comment': '学习者作文评阅结果'}
    attempt_id = db.Column(db.Integer, db.ForeignKey('course_attempts.id'), primary_key=True, comment='作答记录编号')
    reviews = db.Column(db.JSON, nullable=True, comment='主观题评阅结果')
    updated_at = db.Column(db.DateTime, default=utcnow, onupdate=utcnow, nullable=False, comment='最后更新时间')


class BankEntry(db.Model):
    __tablename__ = 'bank_entries'
    __table_args__ = {'comment': '题库资料分类与可见范围'}
    course_id = db.Column(db.Integer, db.ForeignKey('courses.id'), primary_key=True, comment='课程编号')
    course = db.relationship(Course, back_populates='bank')
    owner_id = db.Column(db.Integer, db.ForeignKey('learners.id'), index=True, comment='资料归属者（为空表示平台）')
    category = db.Column(db.String(12), nullable=False, comment='题库资料类别')
    visibility = db.Column(db.String(12), nullable=False, index=True, comment='资料可见范围')
    rights = db.Column(db.String(16), nullable=False, comment='使用权限类型')
    source = db.Column(db.String(600), nullable=False, comment='资料来源和说明')
    blocked = db.Column(db.Boolean, nullable=False, default=False, comment='是否已被运营下架')
    version = db.Column(db.Integer, nullable=False, default=1, comment='并发更新版本')
    __mapper_args__ = {'version_id_col': version}
    files = db.relationship('BankFile', order_by='BankFile.id')

    @hybrid_property
    def is_public(self):
        return self.visibility == 'public' and not self.blocked

    @is_public.expression
    def is_public(cls):
        return (cls.visibility == 'public') & cls.blocked.is_(False)


class BankFile(db.Model):
    __tablename__ = 'bank_files'
    id = db.Column(db.Integer, primary_key=True, comment='主键')
    course_id = db.Column(db.Integer, db.ForeignKey('bank_entries.course_id'), nullable=False, comment='课程编号')
    slot = db.Column(db.String(10), nullable=False, comment='附件用途标识')
    name = db.Column(db.String(150), nullable=False, comment='原始文件名')
    mime = db.Column(db.String(100), nullable=False, comment='附件媒体类型')
    data = db.deferred(db.Column(db.LargeBinary().with_variant(MEDIUMBLOB(), 'mysql'), nullable=False, comment='文件二进制内容'))
    __table_args__ = (db.UniqueConstraint('course_id','slot'), {'comment': '题库资料原件及其他附件'})


class TopicCover(db.Model):
    __tablename__ = 'bank_topic_covers'
    __table_args__ = {'comment': '题型专项封面 OSS 素材索引'}
    key = db.Column(db.String(48), primary_key=True, comment='题型和插画变体')
    object_key = db.Column(db.String(240), nullable=False, comment='OSS 对象路径')
    url = db.Column(db.String(512), nullable=False, comment='学习端直读图片地址')


class CatalogSearch(db.Model):
    __tablename__ = 'bank_catalog_searches'
    __table_args__ = (db.Index('ix_catalog_search_scope', 'section', 'stage', 'day'),
                      {'comment': '题库最近热门关键词的每日去重记录'})
    section = db.Column(db.String(12), primary_key=True, comment='题库栏目')
    stage = db.Column(db.String(16), primary_key=True, comment='学习学段')
    keyword = db.Column(db.String(48), primary_key=True, comment='受控题型或年份关键词')
    day = db.Column(db.Date, primary_key=True, comment='北京时间搜索日期')
    learner_id = db.Column(db.Integer, db.ForeignKey('learners.id', ondelete='CASCADE'), primary_key=True, comment='用于搜索人数去重的学习者编号')


class BankParticipation(db.Model):
    __tablename__ = 'bank_participations'
    __table_args__ = {'comment': '答卷公开条件及分享状态'}
    attempt_id = db.Column(db.Integer, db.ForeignKey('course_attempts.id'), primary_key=True, comment='作答记录编号')
    public_at_submit = db.Column(db.Boolean, nullable=False, comment='交卷时原题是否公开')
    shared = db.Column(db.Boolean, nullable=False, default=False, comment='答卷是否已共享')


class BankReview(db.Model):
    __tablename__ = 'bank_reviews'
    __table_args__ = {'comment': '学习者题库评分和评价'}
    course_id = db.Column(db.Integer, db.ForeignKey('bank_entries.course_id'), primary_key=True, comment='课程编号')
    learner_id = db.Column(db.Integer, db.ForeignKey('learners.id'), primary_key=True, comment='学习者编号')
    author = db.relationship(Learner)
    stars = db.Column(db.Integer, nullable=False, comment='评价星级')
    tag = db.Column(db.String(24), nullable=False, comment='评价标签')
    text = db.Column(db.String(800), nullable=False, comment='评价或评论正文')
    updated_at = db.Column(db.DateTime, default=utcnow, onupdate=utcnow, nullable=False, comment='最后更新时间')


class BankReviewLike(db.Model):
    __tablename__ = 'bank_review_likes'
    course_id = db.Column(db.Integer, primary_key=True, comment='课程编号')
    review_author_id = db.Column(db.Integer, primary_key=True, comment='被评价互动的作者编号')
    learner_id = db.Column(db.Integer, db.ForeignKey('learners.id'), primary_key=True, comment='学习者编号')
    __table_args__ = (
        db.ForeignKeyConstraint(['course_id', 'review_author_id'], ['bank_reviews.course_id', 'bank_reviews.learner_id']),
        {'comment': '题库评价点赞'},
    )


class BankReviewReply(db.Model):
    __tablename__ = 'bank_review_replies'
    id = db.Column(db.Integer, primary_key=True, comment='主键')
    course_id = db.Column(db.Integer, nullable=False, comment='课程编号')
    review_author_id = db.Column(db.Integer, nullable=False, comment='被评价互动的作者编号')
    learner_id = db.Column(db.Integer, db.ForeignKey('learners.id'), nullable=False, comment='学习者编号')
    author = db.relationship(Learner)
    text = db.Column(db.String(800), nullable=False, comment='回复正文')
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False, comment='创建时间')
    __table_args__ = (
        db.ForeignKeyConstraint(['course_id', 'review_author_id'], ['bank_reviews.course_id', 'bank_reviews.learner_id']),
        db.Index('ix_bank_review_reply_thread', 'course_id', 'review_author_id', 'id'),
        {'comment': '题库评价回复'},
    )


class BankComment(db.Model):
    __tablename__ = 'bank_comments'
    __table_args__ = {'comment': '题库资料评论'}
    id = db.Column(db.Integer, primary_key=True, comment='主键')
    course_id = db.Column(db.Integer, db.ForeignKey('bank_entries.course_id'), nullable=False, index=True, comment='课程编号')
    learner_id = db.Column(db.Integer, db.ForeignKey('learners.id'), nullable=False, comment='学习者编号')
    author = db.relationship(Learner)
    text = db.Column(db.String(800), nullable=False, comment='评论正文')
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False, comment='创建时间')
