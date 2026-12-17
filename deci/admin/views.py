"""Jinja pages and form handlers. Domain services own publication and grading rules."""

from contextlib import contextmanager
from base64 import b64decode
from datetime import date, datetime, time, timedelta, timezone
import json
import re
import wave

from flask import Response, abort, current_app, flash, g, redirect, render_template, request, url_for

from ext import db
from .. import catalog, challenge, daily_content, daily_rules, daily_settlement, shop_goods, station, store as s, textbook_map
from ..accounts import day
from .. import membership
from ..api import SPEC, validate
from ..challenge_bank import GAMES
from ..challenge_release import CATALOG, mastery_inventory, publish_manifest, selected_level_inventory, set_form_availability
from ..course_content import content_view
from ..course_lab import PilotError, database as course_database
from ..course_route_books import bookshelf
from ..training_levels import TRAINING_LEVELS
from ..identity import Learner
from ..learning_reminders import settings as reminder_settings
from ..lottery import DRAW_KIND, PRIZES
from ..mini_program import MiniProgramConfig, credentials
from . import admin, operator_required, record_action
from .queries import (
    RECORD,
    STAGE_LABEL,
    by_number,
    by_text,
    catalog_rows,
    count_model,
    count_records,
    day_range,
    grade_counts,
    lottery_distribution,
    lottery_metrics,
    page,
    shanghai_time,
    value_query,
)

SUPPORT = "support:deci"
SUPPORT_TYPES = dict(feedback="意见反馈", partner="合伙人计划", author="作者与合作", close_account="注销申请")
STATUS = dict(received="待受理", processing="处理中", resolved="已处理")
TRANSITIONS = {"received": ("processing", "resolved"), "processing": ("resolved",), "resolved": ()}
ACTIONS = {
    "login": "后台登录",
    "logout": "后台退出",
    "book_draft": "保存教材草稿",
    "book_publish": "发布自建教材",
    "unit_publish": "发布单元题库",
    "map_publish": "更新地图章节",
    "form_status": "更新题面状态",
    "daily_publish": "发布每日赛题包",
    "daily_cancel": "取消每日赛场次",
    "shop_offer": "更新商城商品",
    "membership_grant": "开通或续期超级会员",
    "membership_issue": "生成会员邀请码",
    "family_refund": "复核验收订单退款",
    "inbox_notice": "发布站内公告",
    "task_status": "更新驿站任务状态",
    "support_status": "处理工单",
    "answer_review": "复核学员作答",
}
TITLES = {
    "dashboard": "运营总览",
    "learners": "学员档案",
    "family_page": "家庭与转化",
    "content": "教材与题库",
    "daily": "每日挑战赛",
    "shop_page": "商城商品",
    "inbox_page": "站内消息",
    "station_page": "动物驿站",
    "lottery_page": "每日抽奖",
    "support_page": "服务工单",
    "reviews": "答题复核",
    "settings": "服务配置",
    "audit": "操作审计",
}


def view(template, active, **context):
    return render_template(
        "admin/" + template + ".html",
        active=active,
        title=TITLES[active],
        nav=TITLES,
        stamp=day(),
        fmt=shanghai_time,
        actions=ACTIONS,
        **context,
    )


def form(field, size=100, required=True):
    value = request.form.get(field, "").strip()
    if len(value) > size or (required and not value):
        raise ValueError("表单字段有误，请核对填写内容。")
    return value


def payload():
    upload = request.files.get("manifest")
    if upload and upload.filename:
        raw = upload.stream.read(1_000_001)
        if len(raw) > 1_000_000:
            raise ValueError("JSON 文件不能超过 1 MB。")
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise ValueError("JSON 文件须使用 UTF-8。") from None
    else:
        text = form("document", 1_000_000).lstrip("\ufeff")
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("请提交 JSON 对象。")
    return data


def api_input(path, method, body):
    spec = SPEC["paths"][path][method]["requestBody"]["content"]["application/json"]["schema"]
    validate(body, spec)


def date_filter():
    raw = request.args.get("day", day())
    try:
        return daily_rules.parse_day(raw)
    except (ValueError, TypeError):
        abort(400, description="日期须为 YYYY-MM-DD。")


def audit_rows():
    stmt = value_query("admin_audit", owner="admin:audit")
    return stmt.order_by(by_number("at").desc(), RECORD.digest.desc())


def mutate(action, change, endpoint, *, on_success=None, **query):
    """Commit the business change and audit record together."""
    try:
        target = change()
        record_action(g.operator, action, str(target))
        db.session.commit()
    except (
        s.Failure,
        ValueError,
        KeyError,
        TypeError,
        IndexError,
        AttributeError,
        OverflowError,
        RecursionError,
    ) as exc:
        db.session.rollback()
        if isinstance(exc, s.Failure):
            message, status = exc.payload["message"], exc.status
        elif isinstance(exc, ValueError):
            message, status = str(exc)[:240] or "请核对表单内容。", 422
        else:
            message, status = "数据格式不正确，请核对字段和值。", 422
        return view("operation_error", endpoint, message=message, return_url=url_for("." + endpoint, **query)), status
    if on_success:
        return on_success()
    flash(ACTIONS[action] + "成功。", "success")
    return redirect(url_for("." + endpoint, **query), code=303)


@admin.get("", strict_slashes=False)
@operator_required
def dashboard():
    today = date.fromisoformat(day())
    start, end = day_range(today)
    draw = lottery_metrics(today.isoformat())
    day_owners = [daily_rules.board_owner(today, grade) for grade in daily_rules.GRADES]
    stats = [
        ("学员档案", count_model(Learner), "累计创建档案", "learners"),
        ("今日赛事完赛", count_records("dc_completion", RECORD.owner.in_(day_owners)), "九个年级合计", "daily"),
        ("今日抽奖", draw["draws"], f"共发出 {draw['coins']} 金币", "lottery_page"),
        (
            "今日驿站成长",
            count_records("station_day", by_text("day") == today.isoformat()),
            "按档案与成长日去重",
            "station_page",
        ),
        (
            "待处理工单",
            count_records("support_inbox", RECORD.owner == SUPPORT, by_text("status").in_(("received", "processing"))),
            "含反馈、合作和注销申请",
            "support_page",
        ),
        ("待复核作答", count_records("animal_review"), "来自教材开放题", "reviews"),
    ]
    activity = dict(
        new_records=db.session.scalar(
            db.select(db.func.count())
            .select_from(Learner)
            .where(Learner.created_at >= shanghai_bound(start), Learner.created_at < shanghai_bound(end))
        )
        or 0,
        adoptions=count_records("station_profile", by_number("adopted_at") >= start, by_number("adopted_at") < end),
        duels=count_records("duel", RECORD.owner == "friend:duels"),
        linked=count_model(s.DeciIdentity),
    )
    return view(
        "dashboard",
        "dashboard",
        stats=stats,
        activity=activity,
        logs=[row.value for row in db.session.execute(audit_rows().limit(8))],
    )


def shanghai_bound(stamp):
    return datetime.fromtimestamp(stamp, timezone.utc).replace(tzinfo=None)


@admin.get("/learners")
@operator_required
def learners():
    search = request.args.get("q", "").strip()[:60]
    stmt = db.select(Learner.id, Learner.nickname, Learner.created_at).order_by(Learner.id.desc())
    if search:
        cond = Learner.nickname.contains(search, autoescape=True)
        if search.isascii() and search.isdigit() and len(search) <= 10 and int(search) < 2**31:
            cond = cond | (Learner.id == int(search))
        stmt = stmt.where(cond)
    rows, pagination = page(stmt)
    return view("learners", "learners", rows=rows, pagination=pagination, filters={"q": search}, q=search)


@admin.get("/learners/<int:identifier>")
@operator_required
def learner(identifier):
    row = db.session.execute(
        db.select(Learner.id, Learner.nickname, Learner.created_at).where(Learner.id == identifier)
    ).first()
    if not row:
        abort(404)
    owner = f"learner:{identifier}"
    profile = s.profile(owner=owner)
    draw = s.get(DRAW_KIND, day(), owner=owner)
    companion = s.get("station_profile", "lili", owner=owner)
    books = profile.get("books", {})
    units = s.records("unit_progress", owner=owner)
    progress = sum((u.get("metrics") or {}).get("mastered", 0) for u in units)
    rows, pagination = page(value_query("ledger", owner=owner).order_by(by_number("at").desc(), RECORD.digest.desc()))
    return view(
        "learner",
        "learners",
        learner=row,
        profile=profile,
        channels=membership.CHANNELS,
        invite=s.get('member_invite','current',owner=owner),
        now=s.now(),
        member_date=datetime.fromtimestamp(profile['member_until'] - 1, timezone(timedelta(hours=8))).date().isoformat() if profile['member_until'] else '',
        mastered=progress,
        draw=draw,
        companion=bool(companion),
        days=len(companion.get("days", {})) if companion else 0,
        stage_label=STAGE_LABEL.get(profile.get("stage"), "未选择"),
        books=books,
        rows=rows,
        pagination=pagination,
        filters={"identifier": identifier},
    )


@admin.get('/families')
@operator_required
def family_page():
    from collections import Counter
    from .. import family_orders as orders, teaching
    from ..family import BUDGET

    excluded = orders.test_owners()
    members = db.select(RECORD.owner).where(
        teaching.learner_records(), RECORD.kind == 'family_link', by_text('state') == 'approved',
        RECORD.owner == ('learner:' + db.cast(by_number('parent'), db.String)),
        ~('learner:' + db.cast(by_number('child'), db.String)).in_(excluded),
        ~RECORD.owner.in_(excluded))
    parents = set(db.session.scalars(members))
    answers = db.session.execute(value_query('family_interest').where(
        RECORD.owner.in_(parents), ~('learner:' + db.cast(by_number('child'), db.String)).in_(excluded))).all()
    budgets = Counter(r.value['budget'] for r in answers)
    interest = len({r.owner for r in answers if r.value['budget'] != 'free'})
    rows = [(owner, item) for owner, item in teaching.accepted_rows()
            if owner not in excluded and item['teacher'] not in excluded]
    teachers = count_records('teacher_created', teaching.learner_records(), ~RECORD.owner.in_(excluded))
    invited = len({item['teacher'] for _, item in rows})
    orders_page, pagination = page(value_query(orders.KIND).where(teaching.learner_records()).order_by(
        by_number('updated').desc(), RECORD.digest))
    return view('families', 'family_page', parents=len(parents), interest=interest, teachers=teachers,
                budgets={label: budgets[key] for key, label in BUDGET.items()},
                invited=invited, accepted=len(rows), activated=len(teaching.engagement(rows)),
                retention=[teaching.retention(offset, excluded) for offset in (1, 7)],
                receipts=[orders.receipt(row.value) for row in orders_page], pagination=pagination)


@admin.post('/families/<int:parent>/<identifier>/refund')
@operator_required
def family_refund(parent, identifier):
    from ..family_orders import review_refund

    def change():
        decision = form('decision', 10)
        review_refund(parent, identifier, decision, form('note', 100))
        return f'模拟订单 {identifier} · {decision}'

    return mutate('family_refund', change, 'family_page')


@admin.post('/learners/<int:identifier>/member-code')
@operator_required
def issue_member_code(identifier):
    receipt = {}

    def change():
        owner = f'learner:{identifier}'
        s.lock(owner)
        if not db.session.get(Learner, identifier):
            abort(404)
        channel = form('channel', 12)
        days = int(form('days', 3))
        code, grant = membership.issue(owner, days, channel)
        receipt.update(code=code, grant=grant, identifier=identifier)
        return f'学员 {identifier} · {membership.CHANNELS[channel]} · {days} 天'

    def show_once():
        return Response(view('member_code', 'learners', **receipt), headers={'Cache-Control': 'no-store'})

    return mutate('membership_issue', change, 'learners', on_success=show_once, q=identifier)


@admin.post('/learners/<int:identifier>/membership')
@operator_required
def learner_membership(identifier):
    def change():
        valid_through = date.fromisoformat(form('valid_through', 10))
        until = int(datetime.combine(valid_through + timedelta(days=1), time.min,
                                     tzinfo=timezone(timedelta(hours=8))).timestamp())
        owner = f'learner:{identifier}'
        s.lock(owner)
        if not db.session.get(Learner, identifier):
            abort(404)
        profile = s.profile(owner=owner)
        if until <= s.now() or until < profile['member_until']:
            raise ValueError('请选择今天或之后的日期，且新到期日不得早于当前到期日。')
        s.put('profile', 'me', dict(profile, member_until=until), owner=owner)
        return f'学员 {identifier} · 有效至 {valid_through.isoformat()}'

    return mutate('membership_grant', change, 'learners', q=identifier)


@admin.get("/content")
@operator_required
def content():
    stage = request.args.get("stage", "primary")
    if stage not in STAGE_LABEL:
        abort(400, description="学段无效。")
    drafts = db.session.execute(value_query("draft", owner=catalog.GLOBAL).order_by(RECORD.digest).limit(50))
    try:
        with course_database() as conn:
            courses = [book for book in bookshelf(conn) if book['stage'] == STAGE_LABEL[stage]]
    except PilotError:
        courses = []
    return view(
        "content",
        "content",
        stage=stage,
        stages=STAGE_LABEL,
        books=catalog_rows(stage),
        courses=courses,
        drafts=[row.value for row in drafts],
    )


@admin.get('/content/courses/<book>')
@operator_required
def course_detail(book):
    try:
        with course_database() as conn:
            materials = content_view(conn, book, request.args)
    except PilotError as error:
        abort(error.status, description=error.message)
    return view('course', 'content', materials=materials)


@admin.get("/content/books/<book>")
@operator_required
def book_detail(book):
    info = catalog.catalog_book(book)
    if not info:
        abort(404)
    versions = s.get("game_unit_index", book, {}, owner=CATALOG)
    chapters = s.get("map_chapters", book, {}, owner=CATALOG).get("chapters", [])
    return view("book", "content", book=info, versions=versions, chapters=chapters)


@admin.get("/content/books/<book>/<unit>")
@operator_required
def unit_detail(book, unit):
    info = catalog.catalog_book(book)
    node = next((u for u in info["units"] if u["id"] == unit), None) if info else None
    if not node:
        abort(404)
    edition = s.get("game_edition", [book, unit], owner=CATALOG)
    disabled = set(s.get("game_disabled", [book, unit], [], owner=CATALOG))
    coverage = selected_level_inventory(edition, disabled)
    labels = {level: profile[0] for level, profile in TRAINING_LEVELS.items()}
    selected = request.args.get("game", "")
    if selected and selected not in GAMES:
        abort(400, description="玩法无效。")
    number = max(1, min(10_000, request.args.get("page", 1, type=int)))
    rows = [
        dict(
            id=f["id"],
            game=f["game"],
            difficulty=f["difficulty"],
            word=w["headword"],
            disabled=f["id"] in disabled,
            default_disabled=not f.get("available", True),
        )
        for w in (edition or {}).get("words", [])
        for f in w["forms"]
        if not selected or f["game"] == selected
    ]
    size = 40
    return view(
        "unit",
        "content",
        book=info,
        unit=node,
        edition=edition,
        mastery=mastery_inventory(edition, disabled) if edition else None,
        playable_games=sum(any(levels.values()) for levels in coverage.values()),
        missing_games=[f"{code} · {GAMES[code].title}" for code, levels in coverage.items() if not any(levels.values())],
        partial_games=[f"{code} · {GAMES[code].title}（缺 {'、'.join(label for level, label in labels.items() if not levels[level])}）"
                       for code, levels in coverage.items() if any(levels.values()) and not all(levels.values())],
        game=selected,
        games=GAMES,
        rows=rows[(number - 1) * size : number * size],
        filters={"book": book, "unit": unit, "game": selected},
        pagination=dict(
            number=number,
            prev=number - 1 if number > 1 else None,
            next=number + 1 if number * size < len(rows) else None,
        ),
    )


@admin.post("/content/import/<action>")
@operator_required
def content_write(action):
    if action not in ("book_draft", "book_publish", "unit_publish", "map_publish"):
        abort(404)

    def change():
        if action == "unit_publish":
            data = payload()
            unit = publish_manifest(data)
            return f"{data['book_id']} · {unit}"
        if action == "map_publish":
            return textbook_map.install_chapters(payload())
        book = form("book")
        s.lock(catalog.GLOBAL)
        if action == "book_draft":
            data = payload()
            api_input("/admin/books/{id}/draft", "put", data)
            catalog.draft(data, book)
        else:
            raw = form("revision", 10)
            data = dict(expected_revision=int(raw))
            api_input("/admin/books/{id}/publish", "post", data)
            catalog.publish_book(data, book)
        return book

    return mutate(action, change, "content")


@admin.post("/content/forms")
@operator_required
def form_write():
    def change():
        book, unit, identifier = (form(key, 150) for key in ("book", "unit", "form"))
        value = form("state", 12)
        s.check(value in ("enabled", "disabled"))
        set_form_availability(book, unit, identifier, value == "enabled")
        return f"{book} / {unit} · {identifier} · {value}"

    # The bookshelf is always a valid return target, even for invalid IDs.
    return mutate("form_status", change, "content")


@admin.get("/daily")
@operator_required
def daily():
    date = date_filter()
    try:
        editor_grade = int(request.args.get("grade", "1"))
    except ValueError:
        abort(400)
    if editor_grade not in daily_rules.GRADES:
        abort(400)
    cohorts, _, vocabulary = daily_content.bundled_vocab()
    pool = cohorts[str(editor_grade)].split()
    selected, _ = daily_content.target_rotation(date, editor_grade, pool)
    approved = daily_rules.pack_record(date, editor_grade)
    if approved and approved["state"] == "published":
        by_id = {word["sense_id"]: head for head, word in vocabulary.items()}
        ordered = sorted(approved["questions"], key=lambda item: tuple(daily_rules.FORMAT).index(item["kind"]))
        published_words = [by_id.get(item["word_id"]) for item in ordered]
        if all(head in pool for head in published_words):
            selected = published_words
    counts = grade_counts(date)
    rows = []
    for grade in daily_rules.GRADES:
        pack = daily_rules.pack_record(date, grade)
        board = daily_settlement.read_day(date, grade)
        rows.append(
            dict(
                grade=grade,
                pack=pack,
                closed=bool(board),
                completed=counts.get(daily_rules.board_owner(date, grade), 0),
            )
        )
    return view(
        "daily",
        "daily",
        day_selected=date.isoformat(),
        editor_grade=editor_grade, pool=sorted(pool), selected_words=selected,
        configured_pack=approved if approved and approved["state"] == "published" else None,
        rows=rows,
        published=sum(bool(r["pack"] and r["pack"]["state"] == "published") for r in rows),
        finalize_through=s.get("dc_job", "through", owner=daily_rules.PACKS),
        queued=count_records("dc_payout", RECORD.owner == daily_rules.AWARDS),
    )


@admin.post("/daily/publish")
@operator_required
def daily_publish():
    def change():
        day, grade = daily_settlement.publish_pack(payload())
        return f"{day} · {grade} 年级"

    return mutate("daily_publish", change, "daily")


@admin.post("/daily/editor")
@operator_required
def daily_editor_publish():
    def change():
        selected = daily_rules.parse_day(form("day", 10))
        grade = int(form("grade", 1))
        s.check(grade in daily_rules.GRADES and form("confirmed") == "yes", "CONFIRM_REQUIRED")
        words = [form(f"word{index}", 40) for index in range(10)]
        try:
            pack = daily_content.build_pack(selected, grade, daily_content.bundled_vocab(), words)
        except (OSError, wave.Error):
            raise ValueError("所选词的音频文件暂不可用，请检查素材后再发布。") from None
        date, grade = daily_settlement.publish_pack(pack)
        return f"{date} · {grade} 年级"

    return mutate("daily_publish", change, "daily", day=request.form.get("day", "")[:10], grade=request.form.get("grade", "")[:1])


@admin.get("/shop")
@operator_required
def shop_page():
    return view("shop", "shop_page", goods=[item for item in shop_goods.catalog() if item["category"] != "toy"])


@admin.post("/shop/offer")
@operator_required
def shop_offer():
    def change():
        identifier = form("id", 32)
        raw_price = form("price", 5, required=False)
        shop_goods.configure(identifier, title=form("title", 25), price=int(raw_price) if raw_price else None,
                             quantity=int(form("quantity", 2)), enabled=request.form.get("enabled") == "yes")
        return identifier

    return mutate("shop_offer", change, "shop_page")


@admin.get("/inbox")
@operator_required
def inbox_page():
    from ..inbox import PUBLIC
    notices = sorted(s.records('inbox_message', owner=PUBLIC), key=lambda row: row['at'], reverse=True)[:30]
    return view("inbox", "inbox_page", notices=notices)


@admin.post("/inbox/publish")
@operator_required
def inbox_publish():
    from ..inbox import PUBLIC, send

    def change():
        title, detail = form("title", 40), form("detail", 240)
        audience = form("stage", 10, required=False)
        s.check(audience in ("", "primary", "junior", "senior"))
        s.check(form("confirmed") == "yes", "CONFIRM_REQUIRED")
        send(s.uid(), "announcement", title, detail, owner=PUBLIC, stage=audience or None)
        return title

    return mutate("inbox_notice", change, "inbox_page")


@admin.post("/daily/cancel")
@operator_required
def daily_cancel():
    selected = request.form.get("day", "")[:10]

    def change():
        date = daily_rules.parse_day(form("day", 10))
        grade = int(form("grade", 1))
        s.check(request.form.get("confirmed") == "yes", "CONFIRM_REQUIRED")
        daily_settlement.cancel_pack(date, grade, form("reason", 250))
        return f"{date} · {grade} 年级"

    return mutate(
        "daily_cancel", change, "daily", **({"day": selected} if re.fullmatch(r"\d{4}-\d{2}-\d{2}", selected) else {})
    )


@admin.get("/station")
@operator_required
def station_page():
    control = s.get("station_control", "live", {}, owner="station:catalog")
    disabled = set(control.get("paused_tasks", []))
    return view(
        "station",
        "station_page",
        adopted=count_records("station_profile"),
        grown=count_records("station_day", by_text("day") == day()),
        paused=bool(current_app.config.get("DECI_STATION_PAUSED")),
        tasks=[dict(t, disabled=t["id"] in disabled) for t in station.CATALOG.values()],
        categories={"route": "合作出行", "build": "修造布置", "investigate": "线索调查"},
    )


@admin.post("/station/task")
@operator_required
def task_write():
    def change():
        identifier, state = form("task"), form("state", 10)
        s.check(identifier in station.CATALOG and state in ("paused", "enabled"))
        owner = "station:catalog"
        s.lock(owner)
        current = s.get("station_control", "live", {}, owner=owner)
        items = set(current.get("paused_tasks", []))
        if state == "paused":
            items.add(identifier)
        else:
            items.discard(identifier)
        current["paused_tasks"] = sorted(items)
        s.put("station_control", "live", current, owner=owner)
        return f"{identifier} · {state}"

    return mutate("task_status", change, "station_page")


@admin.get("/lottery")
@operator_required
def lottery_page():
    selected = date_filter().isoformat()
    prizes = lottery_distribution(selected)
    stmt = (
        value_query(DRAW_KIND)
        .where(by_text("day") == selected)
        .order_by(by_number("drawn_at").desc(), RECORD.digest.desc())
    )
    rows, pagination = page(stmt)
    return view(
        "lottery",
        "lottery_page",
        day_selected=selected,
        metrics=lottery_metrics(selected),
        prizes=[dict(item, count=prizes.get(item["id"], 0)) for item in PRIZES],
        rows=rows,
        pagination=pagination,
        filters={"day": selected},
    )


@admin.get("/support")
@operator_required
def support_page():
    state, kind = request.args.get("status", ""), request.args.get("kind", "")
    stmt = value_query("support_inbox", owner=SUPPORT)
    if state:
        if state not in STATUS:
            abort(400, description="工单状态无效。")
        stmt = stmt.where(by_text("status") == state)
    if kind:
        if kind not in SUPPORT_TYPES:
            abort(400, description="工单类型无效。")
        stmt = stmt.where(by_text("kind") == kind)
    rows, pagination = page(stmt.order_by(by_number("at").desc(), RECORD.digest.desc()))
    return view(
        "support",
        "support_page",
        rows=rows,
        pagination=pagination,
        filters={"kind": kind, "status": state},
        selected_status=state,
        selected_type=kind,
        statuses=STATUS,
        kinds=SUPPORT_TYPES,
    )


def support_item(identifier):
    if not re.fullmatch(r"[a-f0-9]{32}", identifier):
        return None
    return s.get("support_inbox", identifier, owner=SUPPORT)


@admin.get("/support/<identifier>")
@operator_required
def support_detail(identifier):
    item = support_item(identifier)
    if not item:
        abort(404)
    return view(
        "case",
        "support_page",
        item=item,
        statuses=STATUS,
        kinds=SUPPORT_TYPES,
        available=TRANSITIONS.get(item["status"], ()),
    )


@admin.post("/support/<identifier>")
@operator_required
def support_write(identifier):
    def change():
        state, prior = form("state", 14), form("expected", 14)
        s.lock("case:" + s.digest(identifier)[:40])
        item = support_item(identifier)
        s.check(item, "NOT_FOUND", 404)
        s.check(item["status"] == prior, "STALE_REVISION", 409)
        s.check(state in TRANSITIONS.get(prior, ()))
        reply = form("reply", 500, required=False)
        item.update(status=state, handled_at=s.now())
        if reply and item["kind"] in ("feedback", "partner"):
            item["reply"] = reply
        s.put("support_inbox", identifier, item, owner=SUPPORT)
        if item["kind"] in ("feedback", "partner"):
            from ..inbox import send
            send([identifier, state], "support", SUPPORT_TYPES[item["kind"]] + "有新进展",
                 "已办结，可查看处理结果。" if state == "resolved" else "运营已开始处理，可查看当前进度。",
                 f"support:{item['kind']}", owner=item["owner"])
        if item["kind"] == "close_account":
            owner = item["owner"]
            s.lock(owner)
            receipt = s.get("support_pending", item["kind"], owner=owner)
            if receipt and receipt["id"] == identifier:
                s.put("support_pending", item["kind"], dict(receipt, status=state), owner=owner)
        return f"{identifier} · {state}"

    return mutate("support_status", change, "support_page")


@admin.get("/support/<identifier>/attachment/<int:index>")
@operator_required
def support_attachment(identifier, index):
    item = support_item(identifier)
    if not item or index >= len(item.get("attachments") or []):
        abort(404)
    image = s.get("support_attachment", [identifier, index], owner=SUPPORT)
    if not image:
        abort(404)
    ext = "png" if image["mime"] == "image/png" else "jpg"
    response = Response(b64decode(image["data"]), mimetype=image["mime"])
    response.headers["Content-Disposition"] = f'attachment; filename="attachment-{index + 1}.{ext}"'
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Cache-Control"] = "no-store"
    return response


@contextmanager
def learner_scope(identifier):
    previous = g.owner
    g.owner = f"learner:{identifier}"
    try:
        yield
    finally:
        g.owner = previous


@admin.get("/reviews")
@operator_required
def reviews():
    stmt = value_query("animal_review").order_by(by_number("submitted_at").asc(), RECORD.digest.asc())
    rows, pagination = page(stmt)
    return view("reviews", "reviews", rows=rows, pagination=pagination, filters={})


@admin.get("/reviews/<int:identifier>")
@operator_required
def review_detail(identifier):
    round_id, form_id = request.args.get("round", "")[:150], request.args.get("form", "")[:150]
    try:
        with learner_scope(identifier):
            item = challenge.reviewed_item(challenge.read_round(round_id), form_id)
    except s.Failure:
        abort(404)
    return view(
        "review",
        "reviews",
        identifier=identifier,
        round_id=round_id,
        form_id=form_id,
        question=item["form"]["face"],
        response=item["review_answer"],
        rules=item["form"]["answer"],
    )


@admin.post("/reviews/<int:identifier>")
@operator_required
def review_write(identifier):
    def change():
        round_id, form_id, verdict = form("round", 150), form("form", 150), form("verdict", 12)
        with learner_scope(identifier):
            s.lock(g.owner)
            round = challenge.read_round(round_id)
            item = challenge.reviewed_item(round, form_id)
            challenge.resolve_review(round, item, verdict)
        return f"学员 {identifier} · {round_id} · {form_id} · {verdict}"

    return mutate("answer_review", change, "reviews")


@admin.get("/settings")
@operator_required
def settings():
    row = db.session.get(MiniProgramConfig, "deci")
    wechat_state = "未配置"
    if row:
        try:
            credentials()
        except s.Failure:
            wechat_state = "已配置，但配置密钥不可用"
        else:
            wechat_state = "已配置，可读取"
    template, _ = reminder_settings()
    return view(
        "settings",
        "settings",
        wechat=wechat_state,
        appid=row.app_id if row else None,
        updated=row.updated_at if row else None,
        reminder=bool(template),
        database=db.engine.dialect.name,
        database_name=db.engine.url.database,
    )


@admin.get("/audit")
@operator_required
def audit():
    rows, pagination = page(audit_rows())
    return view("audit", "audit", rows=[row.value for row in rows], pagination=pagination, filters={})
