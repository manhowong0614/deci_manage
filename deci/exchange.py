"""Coin-only collectibles, visible equipment and wallet summaries."""

from datetime import date, timedelta

from . import store as s
from .api import endpoint
from .catalog import STORIES
from .learning_activity import day

COLLECTION = (
    dict(
        id="badge-sprout",
        title="初芽徽记",
        price=25,
        slot="badge",
        icon="🌱",
        description="佩戴后展示在「我的」个人档案。",
        fixed=True,
    ),
    dict(
        id="room-dusk",
        title="树屋落日灯",
        price=60,
        slot="treehouse",
        icon="🏮",
        description="把动物驿站的树屋换成温暖的落日色。",
    ),
    dict(
        id="room-moon",
        title="月光树屋",
        price=80,
        slot="treehouse",
        icon="🌙",
        description="为小得的树屋点亮一片月色。",
    ),
    dict(
        id="badge-trail",
        title="林间远行徽记",
        price=90,
        slot="badge",
        icon="🧭",
        description="佩戴后展示在「我的」个人档案。",
    ),
    dict(
        id="room-bloom",
        title="花信树屋",
        price=100,
        slot="treehouse",
        icon="🌸",
        description="给树屋换上浅粉与春日花色。",
    ),
    dict(
        id="badge-north",
        title="北极星纪念徽记",
        price=120,
        slot="badge",
        icon="⭐",
        description="佩戴后展示在「我的」个人档案。",
    ),
)
BY_ID = {item["id"]: item for item in COLLECTION}
ROTATION = (("room-dusk", "badge-trail"), ("room-moon", "badge-north"), ("room-bloom", "badge-trail"))


def public_goods(at=None):
    value = date.fromisoformat(day(at))
    monday = value - timedelta(days=value.weekday())
    selected = ROTATION[((monday - date(2026, 11, 30)).days // 7) % len(ROTATION)]
    owned = set(s.get("exchange_owned", "collection", []))
    equipped = s.get("exchange_worn", "current", {})
    items = []
    for item in COLLECTION:
        available = item.get("fixed", False) or item["id"] in selected
        if available or item["id"] in owned:
            items.append(
                dict(
                    item,
                    available=available,
                    owned=item["id"] in owned,
                    equipped=equipped.get(item["slot"]) == item["id"],
                )
            )
    return items, (monday + timedelta(days=7)).isoformat()


def wearing(slot):
    key = s.get("exchange_worn", "current", {}).get(slot)
    return BY_ID.get(key)


def next_exchange(balance):
    offers = [
        dict(id=identifier, kind="story", title=story["title"], price=story["price"])
        for identifier, story in STORIES.items()
        if not s.get("story", identifier)
    ]
    goods, _ = public_goods()
    offers.extend(
        dict(id=item["id"], kind="collectible", title=item["title"], price=item["price"])
        for item in goods
        if item["available"] and not item["owned"]
    )
    if not offers:
        return None
    item = min(offers, key=lambda offer: offer["price"])
    return dict(item, affordable=balance >= item["price"], missing=max(0, item["price"] - balance))


@endpoint("POST", "/shop/exchange/{id}")
def exchange_good(body, id):
    from .accounts import money

    item = BY_ID.get(id)
    s.check(item, "NOT_FOUND", 404)
    profile = s.profile()
    owned = set(s.get("exchange_owned", "collection", []))
    slot = item["slot"]
    equipped = s.get("exchange_worn", "current", {})
    debit = 0
    if body["action"] == "redeem":
        if id not in owned:
            goods, _ = public_goods()
            s.check(any(x["id"] == id and x["available"] for x in goods), "OFFER_CHANGED", 409)
            s.check(body.get("price") == item["price"], "OFFER_CHANGED", 409)
            debit = item["price"]
            money(profile, -debit, "exchange/" + id)
            s.save_profile(profile)
            owned.add(id)
            s.put("exchange_owned", "collection", sorted(owned))
    elif body["action"] == "equip":
        s.check(id in owned, "NOT_ELIGIBLE", 403)
        equipped[slot] = id
        s.put("exchange_worn", "current", equipped)
    elif equipped.get(slot) == id:
        equipped.pop(slot)
        s.put("exchange_worn", "current", equipped)
    return dict(id=id, owned=id in owned, equipped=equipped.get(slot) == id, debit=debit, balance=profile["balance"])


def ledger_label(entry):
    reason = entry["reason"]
    prefixes = (
        ("lottery:", "今日福利", "lottery"),
        ("referral:", "邀请好友奖励", "referral"),
        ("training:", "教材练习与复习", "learning"),
        ("course-route:", "教材关卡首通", "learning"),
        ("plus/training:", "PLUS 教材练习加成", "learning"),
        ("checkin/streak/", "连续打卡奖励", "learning"),
        ("checkin/", "学习签到", "learning"),
        ("daily:completion:", "每日赛完赛", "contest"),
        ("daily:perfect:", "每日赛全对", "contest"),
        ("daily:entry:", "赛事报名", "entry"),
        ("daily:refund:", "报名费返还", "refund"),
        ("daily:", "赛事奖品", "contest"),
        ("story/", "解锁故事", "exchange"),
        ("exchange/", "兑换收藏", "exchange"),
        ("shop/", "商城兑换", "exchange"),
        ("orchard/sell", "农场出售收成", "orchard"),
        ("orchard/buy_seed", "农场购买种子", "orchard"),
        ("orchard/buy_fertilizer", "农场购买肥料", "orchard"),
        ("orchard/expand", "农场开垦新地", "orchard"),
        ("orchard/order", "农场订单收入", "orchard"),
        ("orchard/daily", "每日农事奖励", "orchard"),
        ("clinic/", "兑换错词专题", "exchange"),
    )
    for prefix, label, kind in prefixes:
        if reason.startswith(prefix):
            if kind == "lottery":
                label += " · " + reason[len(prefix) :]
            if prefix == "story/" and reason[len(prefix) :] in STORIES:
                label += " · " + STORIES[reason[len(prefix) :]]["title"]
            if prefix == "exchange/" and reason[len(prefix) :] in BY_ID:
                label += " · " + BY_ID[reason[len(prefix) :]]["title"]
            return dict(entry, label=label, category=kind)
    return dict(
        entry,
        label="词汇练习" if reason == "challenge" else "金币变动",
        category="learning" if reason == "challenge" else "other",
    )


def wallet_summary(entries):
    current = date.fromisoformat(day())
    start = (current - timedelta(days=6)).isoformat()
    totals = dict(earned=0, spent=0, refunds=0)
    for entry in entries:
        if not start <= day(entry["at"]) <= current.isoformat():
            continue
        if entry["amount"] < 0:
            totals["spent"] -= entry["amount"]
        elif entry["reason"].startswith("daily:refund:"):
            totals["refunds"] += entry["amount"]
        else:
            totals["earned"] += entry["amount"]
    return dict(totals, start=start, end=current.isoformat())
