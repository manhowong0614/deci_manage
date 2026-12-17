from copy import deepcopy

import pytest

from deci.challenge_extensions import word_senses
from deci.challenge_release import selected_level_inventory
from deci.lexical_level_depth import form_for, index_relations, relation_bank
from deci.seven_games import anchor
from deci.training_batch import prepare, publish_atomic, require_full_coverage, snapshot_key


def inputs():
    word = dict(id="formal-campus", headword="campus", gloss_zh="校园", word_tier="basic", forms=[])
    unit = dict(book_id="book", unit_id="u1", version="active", reviewed=True, words=[word])
    chain = index_relations(relation_bank())["R09", "campus"][0]
    task = form_for(word, chain, "low", word_senses([word]))
    row = dict(word=anchor(word), game="R09", level="low", form=task)
    pack = dict(format="textbook-lexical-depth-1", units=[dict(book_id="book", unit_id="u1", rows=[row])])
    return {("book", "u1"): unit}, pack


def test_training_batch_merges_verified_slots_once_and_skips_an_already_open_slot():
    editions, pack = inputs()
    grouped, preview = prepare(editions, {}, [pack, deepcopy(pack)])
    assert grouped and len(preview[0]["rows"]) == 1
    assert selected_level_inventory(editions["book", "u1"])["R09"]["low"] == 1
    again, details = prepare(editions, {}, [pack])
    assert not again and not details


def test_training_batch_rejects_changed_curricular_identity_and_level_before_release():
    editions, pack = inputs()
    pack["units"][0]["rows"][0]["word"]["gloss_zh"] = "园区"
    with pytest.raises(ValueError, match="主考词"):
        prepare(editions, {}, [pack])
    editions, pack = inputs()
    pack["units"][0]["rows"][0]["level"] = "medium"
    with pytest.raises(ValueError, match="难度"):
        prepare(editions, {}, [pack])


def test_full_release_does_not_accept_either_a_short_catalog_or_a_missing_slot():
    full = dict(books=56, units_count=260, total_cells=18720, ready_cells=18720, missing_cells=0)
    require_full_coverage(full)
    with pytest.raises(ValueError, match="仍缺 1"):
        require_full_coverage(dict(full, ready_cells=18719, missing_cells=1))
    with pytest.raises(ValueError, match="正式目录"):
        require_full_coverage(dict(full, units_count=259, total_cells=18648, ready_cells=18648))


def test_full_candidate_snapshot_changes_when_a_form_is_retired():
    from deci import store

    editions, _ = inputs()
    books = {"book": dict(stage="senior", units=[{"id": "u1"}])}
    key = store.digest(["book", "u1"])
    assert snapshot_key(books, editions, {}) != snapshot_key(books, editions, {key: ["form-1"]})


def test_complete_candidate_publisher_commits_after_all_units(monkeypatch):
    from types import SimpleNamespace
    from deci import inbox
    import deci.training_batch as batch

    editions, _ = inputs()
    editions["book", "u2"] = dict(editions["book", "u1"], unit_id="u2")
    groups = {"book": [("u1", []), ("u2", [])]}
    metadata = {"book": {"stage": "senior"}}
    events = []
    monkeypatch.setattr(batch, "db", SimpleNamespace(session=SimpleNamespace(commit=lambda: events.append("commit"))))
    monkeypatch.setattr(batch, "install_unit", lambda unit, *_: events.append(unit["unit_id"]))
    monkeypatch.setattr(batch.s, "get", lambda *_args, **_kwargs: {})
    monkeypatch.setattr(inbox, "textbook", lambda identifier, *_: events.append("notice:" + identifier))
    publish_atomic(metadata, editions, groups)
    assert events == ["u1", "u2", "notice:book", "commit"]

    events.clear()

    def fail_last(unit, *_):
        events.append(unit["unit_id"])
        if unit["unit_id"] == "u2":
            raise ValueError("invalid second unit")

    monkeypatch.setattr(batch, "install_unit", fail_last)
    with pytest.raises(ValueError, match="second unit"):
        publish_atomic(metadata, editions, groups)
    assert events == ["u1", "u2"]


def test_incomplete_candidate_is_rejected_before_lock_or_commit(monkeypatch, tmp_path):
    from types import SimpleNamespace

    from click.testing import CliRunner
    from flask import Flask
    import deci.training_batch as batch
    from deci import store

    payload = dict(format=batch.CANDIDATE, coverage=dict(books=56, units_count=260, total_cells=18720,
                                                       ready_cells=18719, missing_cells=1))
    path = tmp_path / "candidate.json"
    batch.write_json(path, dict(payload, checksum=store.digest(payload)))
    calls = []
    monkeypatch.setattr(batch.s, "lock", lambda *_: calls.append("lock"))
    monkeypatch.setattr(batch, "db", SimpleNamespace(session=SimpleNamespace(
        commit=lambda: calls.append("commit"), rollback=lambda: calls.append("rollback"))))
    with Flask(__name__).app_context():
        result = CliRunner().invoke(batch.publish_full_training, [str(path)])
    assert result.exit_code != 0 and "仍缺 1 个组合，未发布" in result.output
    assert calls == ["rollback"]


def test_candidate_media_signature_follows_the_original_bytes(monkeypatch, tmp_path):
    from hashlib import sha256
    from types import SimpleNamespace
    from deci import audio_assets
    import deci.training_batch as batch
    clip = b"initial" * 10
    digest = sha256(clip).hexdigest()
    manifest = tmp_path / "audio.tsv"
    manifest.write_text(f"assets/voice/book.wav\t{digest}\t{len(clip)}\n")
    monkeypatch.setattr(audio_assets, "INDEX", manifest)
    monkeypatch.setattr(audio_assets, "oss_transport", lambda: SimpleNamespace(read=lambda *_: clip))
    url = "/deci/static/assets/voice/book.wav"
    payload = [{"rows": [{"form": {"face": {"media": {"prompt": url}}}}]}]
    assert batch.candidate_media(payload) == {url: digest}
    clip = b"changed" * 10
    with pytest.raises(ValueError, match="recording changed"):
        batch.candidate_media(payload)
