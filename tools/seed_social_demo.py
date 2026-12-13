"""Populate an isolated pair of QA accounts through the integration scenario."""
from argparse import ArgumentParser
import json
import os
from pathlib import Path
from runpy import run_path
import sys
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'tests')]

from pytest import MonkeyPatch


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path, help='new private credential file for DevTools')
    args = parser.parse_args()
    app = run_path(str(ROOT/'instance/local-dev/serve_mysql.py'))['make_app']()
    from deci import store as s
    from deci.identity import Learner, new_learner
    from ext import db
    from test_social_journey import Device, run_journey
    with os.fdopen(os.open(args.output, os.O_WRONLY|os.O_CREAT|os.O_EXCL, 0o600), 'w') as file:
        with app.app_context():
            assert db.engine.dialect.name=='mysql'
            name = '小禾 · 联调'
            owner = new_learner(name, id=-(int(uuid4().hex[:7],16)+1))
            user = owner.id
            db.session.commit()
        host = Device(app,user)
        with MonkeyPatch.context() as patch:
            friend, visitor, room = run_journey(host,patch)
        with app.app_context():
            for account, name in ((friend,'木木 · 联调'), (visitor,'旁观验证 · 联调')):
                user = int(account.owner.split(':')[-1])
                db.session.get(Learner,user).nickname = name
            db.session.commit()
        json.dump(dict(host=host.token, friend=friend.token, room=room, expires_at=s.now()+7200),file)
    print('已生成独立 MySQL 联调账号、注册奖励、福利凭据、PK 历史和教材首通进度。')


if __name__=='__main__':
    main()
