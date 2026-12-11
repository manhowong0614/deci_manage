from datetime import date
from threading import Event

from flask import current_app

from deci import daily_rules, daily_settlement
from run_web import daily_worker
from test_animal_games import app  # noqa: F401
from test_lottery import time_at


def test_local_worker_settles_beyond_midnight_only_after_the_date_has_ended(app, monkeypatch):
    stop = Event()
    dates = []
    monkeypatch.setattr(daily_rules, "now_ms", lambda: time_at("2026-12-08T00:01:00") * 1000)

    def settle(through):
        assert current_app._get_current_object() is app
        dates.append(through)
        stop.set()

    monkeypatch.setattr(daily_settlement, "finalize", settle)
    daily_worker(app, stop)
    assert dates == [date(2026, 12, 7)]
