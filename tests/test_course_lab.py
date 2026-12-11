"""Real seed, separate DB, and HTTP practice contract for the local first lesson."""

from concurrent.futures import ThreadPoolExecutor
import os
import json
from hashlib import sha256
from pathlib import Path
import sqlite3

import pytest

from app import create_app
from deci.course_lab import import_lesson


ROOT = Path(__file__).resolve().parents[2]
BUNDLE = Path(os.getenv("DECI_COURSE_LAB_BUNDLE", ROOT / "deci_app/output/deci-course-lesson1/v2"))
API = "/deci/v1/course-preview"
PAIRS = {"hello": "你好（问候语）", "what": "什么", "your": "你的；你们的", "name": "名字",
         "nice": "令人愉快的，令人高兴的", "meet": "见到，看到"}


@pytest.fixture
def pilot(tmp_path):
    local = tmp_path / "deci-course-lab.sqlite3"
    legacy = tmp_path / "legacy.sqlite3"
    with sqlite3.connect(legacy) as db:
        db.execute("CREATE TABLE untouched (note TEXT)")
        db.execute("INSERT INTO untouched VALUES ('legacy')")
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    sample = json.loads((BUNDLE / "lesson1-authoring-sample.json").read_text(encoding="utf-8"))
    manifest = json.loads((BUNDLE / "oss-manifest.json").read_text(encoding="utf-8"))
    test_objects = {}
    for key, asset in manifest["objects"].items():
        data = (b"\xff\xd8\xff" if asset["mime"] == "image/jpeg" else b"RIFF") + key.encode() * 32
        test_objects[asset["oss_key"]] = data
        asset.update(sha256=sha256(data).hexdigest(), byte_length=len(data))
    for asset in sample["assets"]:
        asset["sha256"] = manifest["objects"][asset["key"]]["sha256"]
    (bundle / "lesson1-authoring-sample.json").write_text(json.dumps(sample, ensure_ascii=False),encoding="utf-8")
    (bundle / "oss-manifest.json").write_text(json.dumps(manifest),encoding="utf-8")
    (bundle / "phonetics.json").write_bytes((BUNDLE / "phonetics.json").read_bytes())
    result = import_lesson(local, bundle)
    assert result == dict(course_lesson=1, lesson_target=11, form_phonetic=8, content_asset=21,
                          game_item=20, material_release_item=6)
    assert result == import_lesson(local, bundle)
    app = create_app(dict(TESTING=True, SECRET_KEY="course-lab-test-not-a-production-secret", DECI_COURSE_LAB_DB=str(local),
                          DECI_COURSE_OSS_READER=lambda key, size: test_objects[key],
                          SQLALCHEMY_DATABASE_URI=f"sqlite:///{legacy.as_posix()}"))
    yield app, local
    with sqlite3.connect(legacy) as db:
        assert db.execute("SELECT note FROM untouched").fetchall() == [("legacy",)]
        assert db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall() == [("untouched",)]


def start(client, seed="preview-start-00000001"):
    response = client.post(f"{API}/rounds", json={"start_key": seed})
    assert response.status_code == 200, response.json
    return response.json


def apply(client, board, seq, ids=None):
    return client.post(f"{API}/rounds/{board['id']}/actions", json={
        "request_key": f"preview-request-{seq:06}", "kind": "hint" if ids is None else "match", "ids": ids or [],
    })


def ids_for(board, en):
    labels = {card["label"]: card["id"] for card in board["cards"]}
    return [labels[en], labels[PAIRS[en]]]


def test_import_lesson_and_assets(pilot):
    app, local = pilot
    response = app.test_client().get(f"{API}/lesson")
    assert response.status_code == 200
    assert response.json["pair_count"] == 6
    words = response.json["words"]
    assert [row["en"] for row in words] == ["hello/hi", "what", "your", "name", "nice", "meet"]
    assert [(x["en"], x["ipa"]) for x in words[0]["forms"]] == [("hello", "heˈloʊ"), ("hi", "haɪ")]
    assert all(form["ipa"] and form["locale"] == "en-US" for word in words for form in word["forms"])
    assert app.test_client().get(response.json["cover_url"]).data.startswith(b"\xff\xd8\xff")
    asset = app.test_client().get(words[0]["forms"][1]["audio_url"], headers={"Range": "bytes=0-15"})
    assert asset.status_code == 206 and asset.data.startswith(b"RIFF")
    assert set(response.json["sounds"]) == {"music", "correct", "incorrect", "clear"}
    for url in response.json["sounds"].values():
        assert app.test_client().get(url).data.startswith(b"RIFF")
    with sqlite3.connect(local) as conn:
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        assert "payload" not in {r[1] for r in conn.execute("PRAGMA table_info(deci_content_asset)")}


def test_match_hints_replay_and_win(pilot):
    app, _ = pilot
    client = app.test_client()
    board = start(client)
    assert start(client)["id"] == board["id"]
    assert board["total"] == 6 and board["matched"] == 0 and len(board["cards"]) == 12
    assert not any("pair" in card or "ipa" in card for card in board["cards"])
    wrong = [ids_for(board, "hello")[0], ids_for(board, "what")[1]]
    attempt = apply(client, board, 1, wrong)
    assert attempt.json["verdict"] == "incorrect" and attempt.json["round"]["mistakes"] == 1
    assert apply(client, board, 1, wrong).json["round"]["mistakes"] == 1
    assert apply(client, board, 1, ids_for(board, "meet")).status_code == 409
    hint = apply(client, board, 2)
    assert hint.json["verdict"] == "hint" and len(hint.json["hint_ids"]) == 2
    assert not hint.json["round"]["hint_available"] and apply(client, board, 3).status_code == 409
    for i, en in enumerate(PAIRS, start=4):
        response = apply(client, board, i, ids_for(board, en)[::-1])  # Either language can be picked first.
        assert response.status_code == 200 and response.json["verdict"] == "correct"
        assert response.json["round"]["matched"] == i - 3
    again = client.get(f"{API}/rounds/{board['id']}").json
    assert again["complete"] and again["matched"] == 6 and again["hints_used"] == 1
    assert len([c for c in again["cards"] if c["cleared"]]) == 12
    assert start(client, "preview-start-00000002")["matched"] == 0


def test_concurrent_same_pair_counts_once(pilot):
    app, _ = pilot
    board = start(app.test_client())
    selected = ids_for(board, "hello")
    with ThreadPoolExecutor(max_workers=2) as pool:
        submissions = list(pool.map(lambda seq: apply(app.test_client(), board, seq, selected), (10, 11)))
    assert sorted(r.status_code for r in submissions) == [200, 409]
    saved = app.test_client().get(f"{API}/rounds/{board['id']}").json
    assert saved["matched"] == 1 and saved["mistakes"] == 0


def test_maze_walks_only_matching_adjacent_roads_and_preserves_progress(pilot):
    app, _ = pilot
    client=app.test_client()
    base=f'{API}/maze/rounds'
    start_body=dict(start_key='first-maze-example-001')
    start_reply=client.post(base,json=start_body)
    assert start_reply.status_code==200,start_reply.json
    board=start_reply.json
    uri=f"{base}/{board['id']}"
    assert client.post(base,json=start_body).json==board
    assert board['total']==5 and board['path']==[1] and board['visited']==[]
    assert board['fork']['clue']==PAIRS['hello'] and board['fork']['hint'] is None
    assert {r['col'] for r in board['fork']['roads']}=={0,2}
    assert all(set(r)=={'id','label','col'} for r in board['fork']['roads'])
    match=start(client,'separate-match-start-01')
    assert client.get(f"{base}/{match['id']}").status_code==404
    assert client.get(f"{API}/rounds/{board['id']}").status_code==404
    assert client.post(base,json={'start_key':'separate-match-start-01'}).status_code==409
    assert client.post(f'{API}/rounds',json=start_body).status_code==409
    stale_key=dict(kind='hint',step=0,road=None,request_key='maze-cross-mode-hint')
    assert client.post(f"{base}/{match['id']}/actions",json=stale_key).status_code==404
    assert client.post(f"{API}/rounds/{board['id']}/actions",
                       json=dict(kind='hint',ids=[],request_key='match-cross-mode-01')).status_code==404

    def payload(current,label,seq):
        return dict(kind='step',step=current['done'],road=next(r['id'] for r in current['fork']['roads'] if r['label']==label),
                    request_key=f'maze-example-action-{seq}')

    miss=next(r['label'] for r in board['fork']['roads'] if r['label']!='hello')
    wrong=payload(board,miss,'miss')
    response=client.post(uri+'/actions',json=wrong).json
    assert response['last']['verdict']=='miss' and response['done']==0 and response['path']==[1]
    assert response['misses']==1 and client.post(uri+'/actions',json=wrong).json==response
    hint=client.post(uri+'/actions',json=dict(kind='hint',step=0,road=None,request_key='maze-first-light-01')).json
    assert hint['fork']['hint']==payload(board,'hello','good')['road']
    assert client.get(uri).json==hint
    first=payload(board,'hello','good')
    for i in range(board['total']):
        prev=board['path'][-1]
        adjacent=({0,1},{0,2},{1,2})[prev]
        assert {sign['col'] for sign in board['fork']['roads']}==adjacent
        clue=board['fork']['clue']
        word=next(en for en,zh in PAIRS.items() if zh==clue)
        board=client.post(uri+'/actions',json=payload(board,word,'good' if i==0 else i)).json
        assert board['done']==i+1 and board['path'][-1] in adjacent and board['last']['verdict']=='correct'
        assert board['visited'][-1]['en']==word
    assert board['complete'] and board['fork'] is None and len({step['en'] for step in board['visited']})==5
    assert client.post(uri+'/actions',json=first).json['done']==1
    assert client.get(uri).json==board


def test_maze_concurrent_turns_do_not_move_twice(pilot):
    app,_=pilot
    client=app.test_client()
    base=f'{API}/maze/rounds'
    board=client.post(base,json=dict(start_key='maze-concurrent-run-key')).json
    uri=f"{base}/{board['id']}"
    road=next(r['id'] for r in board['fork']['roads'] if r['label']=='hello')
    def move(i):
        with app.test_client() as agent:
            return agent.post(uri+'/actions',json=dict(kind='step',step=0,road=road,request_key=f'maze-concurrent-move-{i}'))
    with ThreadPoolExecutor(max_workers=2) as pool:
        results=list(pool.map(move,(1,2)))
    assert sorted(r.status_code for r in results)==[200,409]
    saved=client.get(uri).json
    assert saved['done']==1 and len(saved['visited'])==1 and saved['misses']==0


def add_sorting_fixture(local):
    """Build another released unit in the fixture, without using the real course DB."""
    groups={
        'animals':{'cat':'猫','duck':'鸭','bird':'鸟'},
        'colours':{'red':'红色','blue':'蓝色','green':'绿色'},
        'numbers':{'two':'二','three':'三','four':'四'},
    }
    with sqlite3.connect(local) as db:
        db.execute('PRAGMA foreign_keys=ON')
        edition,evidence=db.execute('SELECT edition_id,evidence_id FROM deci_course_unit LIMIT 1').fetchone()
        db.execute('INSERT INTO deci_course_unit VALUES (?,?,?,?,?)',('test-sort-unit',edition,20,'Sorting unit',evidence))
        db.execute('INSERT INTO deci_course_lesson VALUES (?,?,?,?,?)',('test-sort-lesson','test-sort-unit',20,'Sorting lesson',evidence))
        db.execute('INSERT INTO deci_material_release VALUES (?,?,?,?,?)',('test-sort-release','test-sort-lesson','local_preview','R01',1))
        words=[(en,zh) for group in groups.values() for en,zh in group.items()]+[('orange','橘子；橙色')]
        for i,(en,zh) in enumerate(words,1):
            target,sense,lesson_target,item=(f'test-sort-{name}-{i}' for name in ('target','sense','lt','item'))
            db.execute('INSERT INTO deci_learning_target VALUES (?,?,?,?,?)',(target,edition,'vocabulary',en,evidence))
            db.execute('INSERT INTO deci_target_sense VALUES (?,?,?,?,?)',(sense,target,1,zh,evidence))
            db.execute('INSERT INTO deci_lesson_target VALUES (?,?,?,?,?,?)',(lesson_target,'test-sort-lesson',target,sense,i,'core'))
            face={'cards':[{'id':'en','label':en},{'id':'zh','label':zh}]}
            db.execute('INSERT INTO deci_game_item VALUES (?,?,?,?,?,?,?,?,?)',
                       (item,lesson_target,None,'R01','default','recognition','easy',json.dumps(face),'{}'))
            db.execute('INSERT INTO deci_game_item_solution VALUES (?,?,?,?)',(item,'test',json.dumps({'pair':['en','zh']}),''))
            db.execute('INSERT INTO deci_material_release_item VALUES (?,?)',('test-sort-release',item))
    return {en:shelf for shelf,group in groups.items() for en in group}


def test_sorting_only_released_words_preserve_wrong_cards_and_resume(pilot):
    app,local=pilot
    client=app.test_client()
    route=f'{API}/sorting/rounds'
    body=dict(start_key='first-sorting-fixture-001')
    assert client.post(route,json=body).status_code==404
    category=add_sorting_fixture(local)
    run=client.post(route,json=body).json
    assert run['total']==9 and run['done']==0
    assert client.post(route,json=body).json==run
    assert len(run['shelves'])==3 and all(not shelf['items'] for shelf in run['shelves'])
    uri=f"{route}/{run['id']}"
    assert client.get(f"{API}/rounds/{run['id']}").status_code==404
    assert client.get(f"{API}/maze/rounds/{run['id']}").status_code==404
    assert client.post(f"{API}/rounds",json=body).status_code==409
    assert {card['label'] for card in run['cards']}==set(category)
    assert all(set(card)=={'id','label'} for card in run['cards'])
    cat=next(card['id'] for card in run['cards'] if card['label']=='cat')
    wrong=dict(card=cat,shelf='numbers',request_key='sorting-demo-wrong-choice')
    missed=client.post(uri+'/actions',json=wrong).json
    assert missed['done']==0 and missed['last']['zh']=='猫' and missed['last']['verdict']=='miss'
    assert missed['cards']==run['cards'] and client.get(uri).json==missed
    assert client.post(uri+'/actions',json=wrong).json==missed
    assert client.post(uri+'/actions',json={**wrong,'shelf':'animals'}).json['code']=='KEY_REUSED'
    for index,card in enumerate(run['cards']):
        req=dict(card=card['id'],shelf=category[card['label']],request_key=f'sorting-demo-correct-{index}')
        current=client.post(uri+'/actions',json=req).json
        assert current['done']==index+1 and len(current['cards'])==8-index
        assert client.post(uri+'/actions',json=req).json==current
        assert client.get(uri).json==current
    assert current['complete'] and all(len(shelf['items'])==3 for shelf in current['shelves'])


def test_sorting_two_requests_cannot_store_one_word_twice(pilot):
    app,local=pilot
    add_sorting_fixture(local)
    route=f'{API}/sorting/rounds'
    run=app.test_client().post(route,json={'start_key':'sorting-concurrent-demo'}).json
    path=f"{route}/{run['id']}/actions"
    cat=next(card['id'] for card in run['cards'] if card['label']=='cat')
    def put(i):
        with app.test_client() as browser:
            return browser.post(path,json=dict(card=cat,shelf='animals',request_key=f'sorting-concurrent-{i}')).status_code
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(put,(1,2)))==[200,409]
    saved=app.test_client().get(path.removesuffix('/actions')).json
    assert saved['done']==1 and len(saved['shelves'][0]['items'])==1
