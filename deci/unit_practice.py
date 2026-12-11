"""Student-facing whole-unit planning. Availability and launch use the same planner."""

from . import store as s
from .challenge_bank import GAMES
from .challenge_progress import board_pool, pool as candidate_pool

TARGET = 8
RECORD = "unit_practice_order"


def playable_pool(game, forms):
    return board_pool(forms) if GAMES[game].rule == "board" else forms


def eligible(content, progress, game, difficulty, **filters):
    return playable_pool(game, candidate_pool(content, progress, game, difficulty, **filters))


def minimum(game, forms):
    # A single English–Chinese pair makes an R01 board deterministic.
    # R03 can still ask a real question with a single pair and a distractor.
    if game == "R01":
        return 2
    if game == "R03" and forms and len(next(iter(forms.values()))["face"]["cards"]) == 2:
        return 2
    return 1


def rotation_key(book, unit, free_practice):
    return [book, unit, "free"] if free_practice else [book, unit]


def rotations(book, unit, *, free_practice=False):
    return s.get(RECORD, rotation_key(book, unit, free_practice), {})


def plan(content, progress, game, order, *, count=TARGET, cold=None):
    order_set = set(order)
    modes = (False, True) if cold is None and game == "W03" else (bool(cold),)
    pools = [(mode, eligible(content, progress, game, None, cold=mode, practice_order=order)) for mode in modes]

    def priority(choice):
        mode, forms = choice
        return (min(count, len(forms)) >= minimum(game, forms), min(count, sum(wid not in order_set for wid in forms)),
                min(count, len(forms)), not mode)

    mode, forms = max(pools, key=priority)
    least = minimum(game, forms)
    enough = min(count, len(forms)) >= least
    return dict(pool=len(forms), count=min(count, len(forms)) if enough else 0,
                target=count, minimum=least, cold=mode), forms


def remember(round_):
    if not round_.get("whole_unit") or round_["source"] not in ("unit", "free", "continue"):
        return
    used = [item["word_id"] for item in round_["items"] if item.get("first") is not None or item.get("completed")]
    if not used:
        return
    book, unit, game = round_["book_id"], round_["unit_id"], round_["game"]
    free = round_.get("free_practice", False)
    record = rotations(book, unit, free_practice=free)
    record[game] = [wid for wid in record.get(game, ()) if wid not in used] + used
    s.put(RECORD, rotation_key(book, unit, free), record)
