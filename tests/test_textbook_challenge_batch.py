"""Exercise source-derived packs and non-destructive bulk publication."""

from copy import deepcopy
import json

from sqlalchemy import text

from app import create_app
from deci import store
from deci.challenge_bank import grade
from deci.challenge_release import CATALOG, verify
from deci.challenge_textbooks import compose, coverage
from ext import db

from vocab_fixture import BOOK, textbook_fixture


def test_audited_build_skips_unconfirmed_gloss_and_duplicate_heads():
    def entry(id, word, gloss, status="needs_review"):
        return dict(
            entry_id=id,
            headword=word,
            gloss_zh=gloss,
            record_status=status,
            allow_spelling=True,
            accepted_spellings=[word],
            card={},
        )

    raw = [
        entry("a", "colour", "颜色；涂色"),
        entry("b", "unknown", "未核对的含义"),
        entry("c", "seal", "海豹", "glossary_only"),
        entry("d", "seal", "封条", "glossary_only"),
    ]
    refs = {"colour": {"source-colour": {"颜色"}}, "unknown": {"other": {"不相同"}}}
    examples = {
        "source-colour": [
            ("Choose a colour for the new room.", "给新房间选一个颜色。"),
            ("This colour looks bright and beautiful.", "这个颜色明亮好看。"),
            ("The other meaning is being used here.", "这里的颜色完全不同。"),
        ]
    }
    unit = compose("book", "unit", raw, refs, examples)
    verify(unit)
    assert unit == compose("book", "unit", raw, refs, examples)
    by_id = {row["id"]: row for row in unit["words"]}
    assert by_id["b"]["forms"] == []
    assert all(f["game"] != "R02" for id in ("c", "d") for f in by_id[id]["forms"])
    translation = next(f for f in by_id["a"]["forms"] if f["game"] == "R02")
    assert translation["answer"]["accepted"] == ["颜色"]
    scenario = next(f for f in by_id["a"]["forms"] if f["game"] == "W04")
    assert grade(scenario, {"scenes": [{"1": "first", "2": "second"}]}) == "correct"
    assert grade(scenario, {"scenes": [{"1": "foil", "2": "second"}]}) == "incorrect"
    stats = coverage(unit, "senior")
    assert stats["available_mastery"] == 1 and not stats["reaches_threshold"]


def test_batch_validates_inventory_and_preserves_existing_edition(tmp_path):
    app = create_app(
        {
            "TESTING": True,
            "SECRET_KEY": "test-bulk-challenge" * 3,
            "SQLALCHEMY_DATABASE_URI": "sqlite:///" + str(tmp_path / "batch.sqlite3"),
        }
    )
    runner = app.test_cli_runner()
    assert runner.invoke(args=["init-deci"]).exit_code == 0
    with app.app_context():
        textbook_fixture()
        db.session.execute(
            text("ALTER TABLE deyan_vocab_entry ADD COLUMN record_status VARCHAR(20) DEFAULT 'glossary_only'")
        )
        db.session.execute(text("CREATE TABLE deci_vocab_word(word_id INTEGER,word_slug TEXT,headword TEXT)"))
        db.session.execute(
            text("CREATE TABLE deci_vocab_translation(translation_id INTEGER,word_slug TEXT,gloss_zh TEXT)")
        )
        db.session.execute(
            text("CREATE TABLE deci_vocab_sentence(sentence_id INTEGER,word_slug TEXT,sentence_en TEXT,gloss_zh TEXT)")
        )
        db.session.commit()

    directory = tmp_path / "output"
    result = runner.invoke(args=["deci-build-textbook-challenges", str(directory)])
    assert result.exit_code == 0, (result.output, result.exception)
    inventory = json.loads((directory / "inventory.json").read_text(encoding="utf-8"))
    assert len(inventory["units"]) == 1
    with app.app_context():
        assert store.records("game_edition", owner=CATALOG) == []
    manifest = directory / inventory["units"][0]["file"]
    valid = manifest.read_text(encoding="utf-8")
    invalid = deepcopy(json.loads(valid))
    invalid["words"][0]["headword"] = "modified"
    manifest.write_text(json.dumps(invalid), encoding="utf-8")
    assert runner.invoke(args=["deci-publish-textbook-challenges", str(directory)]).exit_code != 0
    manifest.write_text(valid, encoding="utf-8")

    args = ["deci-publish-textbook-challenges", str(directory)]
    result = runner.invoke(args=args)
    assert result.exit_code == 0, (result.output, result.exception)
    with app.app_context():
        edition = store.get("game_edition", [BOOK, "u1"], owner=CATALOG)
        assert [w["headword"] for w in edition["words"]] == ["colour", "a few"]
    repeated = runner.invoke(args=args)
    assert repeated.exit_code == 0 and "保留 1" in repeated.output
    with app.app_context():
        assert store.get("game_edition", [BOOK, "u1"], owner=CATALOG) == edition
