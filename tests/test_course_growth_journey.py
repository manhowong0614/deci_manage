"""Play the formal mini-program route through the real API and reward screens."""
import json
import os
from pathlib import Path
import subprocess
from threading import Thread

import pytest
from werkzeug.serving import make_server

from deci.course_lab import EDITION
from deci.course_route import catalog, material, question_pools
from test_course_route import app, Device  # noqa: F401

FRONT=Path(__file__).resolve().parents[2]/'deci_app'


def test_page_handlers_challenge_reward_upgrade_shop(app,tmp_path):
    with app.app_context(),material() as conn:
        answers={lesson['id']:question_pools(conn,lesson) for lesson in catalog(conn,EDITION)}
    path=tmp_path/'playthrough-fixture.json'
    path.write_text(json.dumps(answers,ensure_ascii=False),encoding='utf-8')
    server=make_server('127.0.0.1',0,app,threaded=True)
    worker=Thread(target=server.serve_forever,daemon=True);worker.start()
    a,b=Device(app),Device(app,2)
    try:
        process=subprocess.run(['node','--test','tests/course-growth-journey.cjs'],cwd=FRONT,
            env={**os.environ,'DECI_TEST_BASE':f'http://127.0.0.1:{server.server_port}/deci/v1',
                 'DECI_ROUTE_TEST_TOKEN':a.token,'DECI_GROWTH_FIXTURE':str(path)},
            text=True,encoding='utf-8',capture_output=True,timeout=50)
        assert process.returncode==0 and 'PROOF 28 checkpoints' in process.stdout,process.stdout+process.stderr
        assert len(a.ledger())==28
        assert not b.ledger()
        print(process.stdout)
    finally:
        server.shutdown();server.server_close();worker.join(3)


@pytest.mark.parametrize('script', ['word-maze.cjs','word-sorting.cjs'])
def test_local_preview_boards_keep_their_playable_states(app,script):
    server=make_server('127.0.0.1',0,app,threaded=True)
    worker=Thread(target=server.serve_forever,daemon=True);worker.start()
    try:
        process=subprocess.run(['node','--test',f'tests/{script}'],cwd=FRONT,
            env={**os.environ,'DECI_TEST_BASE':f'http://127.0.0.1:{server.server_port}/deci/v1'},
            text=True,encoding='utf-8',capture_output=True,timeout=35)
        assert process.returncode==0,process.stdout+process.stderr
    finally:
        server.shutdown();server.server_close();worker.join(3)
