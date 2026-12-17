"""Single-use membership grants, bound to a learner before delivery."""
import hmac
import secrets

from . import store as s

DAY = 86400
ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
CHANNELS = {"family": "家长服务", "teacher": "教师活动", "support": "客服补发"}


def issue(owner, days, channel):
    if days not in (7, 30, 90, 365) or channel not in CHANNELS:
        raise ValueError("请核对会员期限和来源。")
    code = "".join(secrets.choice(ALPHABET) for _ in range(12))
    now = s.now()
    grant = dict(digest=s.digest(code), days=days, channel=channel, issued_at=now, expires=now + 7 * DAY)
    s.put("member_invite", "current", grant, owner=owner)
    return code, grant


def redeem(code):
    grant = s.get("member_invite", "current")
    now = s.now()
    code = code.upper().replace("-", "").replace(" ", "")
    s.check(grant and not grant.get("used_at") and grant["expires"] > now
            and hmac.compare_digest(grant["digest"], s.digest(code)), "MEMBER_CODE_INVALID")
    profile = s.profile()
    until = max(now, profile["member_until"]) + grant["days"] * DAY
    profile["member_until"] = until
    s.save_profile(profile)
    grant.update(used_at=now, member_until=until)
    s.put("member_invite", "current", grant)
    s.log_event("member_redeemed", days=grant["days"], channel=grant["channel"], member_until=until)
    return dict(member_until=until, days=grant["days"])
