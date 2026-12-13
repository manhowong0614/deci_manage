"""Create two new MySQL demonstration accounts for the local WeChat simulator."""
from argparse import ArgumentParser
import json
import os
from pathlib import Path
from runpy import run_path
import sys
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from deci import orchard, store as s
from deci.accounts import day, money
from deci.api import signer
from deci.course_route_books import BEIJING_GRADE3B, SELECTION
from deci.identity import Learner
from ext import db


def crop(kind, ready_at, **details):
    return dict(id=s.uid(), crop=kind, ready_at=ready_at, count=orchard.CROPS[kind]['yield_count'], **details)


def new_account(nickname, garden):
    account = Learner(id=-(int(uuid4().hex[:7], 16) + 1), nickname=nickname)
    db.session.add(account)
    db.session.flush()
    owner = f'learner:{account.id}'
    s.lock(owner)
    profile = s.profile(owner=owner)
    money(profile, 48, 'orchard/demo', owner=owner)
    s.put('profile', 'me', profile, owner=owner)
    s.put(SELECTION, 'current', BEIJING_GRADE3B, owner=owner)
    s.put(orchard.RECORD, 'me', dict(garden, demo=True), owner=owner)
    return owner, dict(access_token=signer().dumps(dict(role='learner', id=account.id)), expires_at=s.now() + 7200)


def seed():
    at = s.now()
    def visit(action, title, age):
        return dict(id=s.uid(), name='桃桃 · 演示', at=at - age, action=action, crop=title)

    host, host_session = new_account('麦芽 · 演示', dict(
        plots={
            '1': crop('apple', at - 30),
            '2': crop('strawberry', at + 70, watered=True),
            '3': crop('corn', at + 110, weeds=True, weed_placed=True),
        },
        land=4, practice_spent=0, fertilizer=2,
        seeds={'apple': 2, 'orange': 1, 'pear': 1, 'strawberry': 2, 'corn': 2, 'carrot': 2},
        stock={'apple': 5, 'orange': 2, 'pear': 1, 'strawberry': 2, 'corn': 1, 'carrot': 3},
        visits=[visit('steal', '苹果', 20 * 60), visit('water', '草莓', 35 * 60), visit('weed', '玉米', 55 * 60)],
        decorations=[dict(title='花边小径', icon='🌼')],
        activity=dict(day=day(at), planted=2, harvested=1, orders=[], claimed=False),
    ))
    guest, guest_session = new_account('桃桃 · 演示', dict(
        plots={'1': crop('orange', at - 10), '2': crop('pear', at + 165), '3': crop('carrot', at - 40)},
        land=3, practice_spent=0, fertilizer=1, seeds={'orange': 1, 'carrot': 2},
        stock={'orange': 1, 'carrot': 2}, visits=[], decorations=[],
    ))
    key = s.digest(sorted((host, guest)))[:32]
    s.put(orchard.FRIEND, key, dict(id=key, owner=guest), owner=host)
    s.put(orchard.FRIEND, key, dict(id=key, owner=host), owner=guest)
    db.session.commit()
    return dict(host=host_session, friend=guest_session)


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path, help='new private credential file for DevTools')
    output = parser.parse_args().output
    launcher = ROOT / 'instance' / 'local-dev' / 'serve_mysql.py'
    if not launcher.is_file():
        parser.error('Run this with the local MySQL DevTools configuration.')
    app = run_path(str(launcher))['make_app']()
    with app.app_context(), os.fdopen(os.open(output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'w') as file:
        if db.engine.dialect.name != 'mysql':
            raise RuntimeError('Demo accounts require MySQL.')
        json.dump(seed(), file)
    print('Created 2 isolated farm demo accounts in MySQL.')


if __name__ == '__main__':
    main()
