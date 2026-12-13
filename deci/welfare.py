"""Free gameplay passes shared by the wheel and textbook missions."""
from . import store as s

TRIAL_KEY = 'game_trial'


def trials():
    return s.get('welfare_inventory', TRIAL_KEY, 0)


def grant_trial():
    return s.put('welfare_inventory', TRIAL_KEY, trials() + 1)


def consume_trial():
    count = trials()
    s.check(count > 0, 'WELFARE_NO_TRIAL', 409)
    return s.put('welfare_inventory', TRIAL_KEY, count - 1)
