"""Ownership, expiry and catalog recovery for the active training round."""

from . import store as s
from .challenge_progress import authorize_unit

ROUND = "animal_round"
POINTER = "animal_pointer"
PLAYABLE = {"active", "pending"}
WITHDRAWN = {"NOT_FOUND", "CONTENT_UNPUBLISHED", "UNIT_LOCKED"}


def load(id):
    item = s.get(ROUND, id)
    if item and item["state"] == "active" and s.now() >= item["expires_at"]:
        item["state"] = "expired"
    return item


def catalog_block(round_):
    if round_["state"] not in PLAYABLE:
        return None
    try:
        authorize_unit(round_["book_id"], round_["unit_id"], free_practice=round_.get("free_practice", False))
    except s.Failure as exc:
        if exc.payload["code"] not in WITHDRAWN:
            raise
        return exc


def owned_round(id):
    result = load(id)
    s.check(result, "NOT_FOUND", 404)
    return result


def read_round(id):
    result = owned_round(id)
    if reason := catalog_block(result):
        raise reason
    return result


def active(*, retire_withdrawn=False):
    rid = s.get(POINTER, "active")
    result = load(rid) if rid else None
    if not result or result["state"] not in PLAYABLE:
        return None
    if catalog_block(result):
        if retire_withdrawn:
            abandon(result, withdrawn=True)
        return None
    return result


def abandon(round_, *, withdrawn=False):
    round_.update(state="abandoned")
    if withdrawn:
        round_["closed_by_catalog"] = True
    s.put(ROUND, round_["id"], round_)
