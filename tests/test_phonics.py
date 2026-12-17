import sqlite3
import pytest
from deci import phonics as ph
from deci.phonics_store import install, rebuild, review, sync_edition


@pytest.mark.parametrize(
    "word,expected",
    [
        ("cat", ["c", "a", "t"]),
        ("ship", ["sh", "i", "p"]),
        ("rain", ["r", "ai", "n"]),
        ("cake", ["c", "a_e", "k"]),
        ("book", ["b", "oo", "k"]),
        ("box", ["b", "o", "x"]),
        ("queen", ["qu", "ee", "n"]),
        ("apple", ["a", "pp", "le"]),
    ],
)
def test_aligned(word, expected):
    row = ph.generate(word)
    assert row["status"] == "verified"
    parts = row["parts"]
    assert [p["letter"] for p in parts] == expected
    if word == "cake":
        assert parts[1]["positions"] == [1, 3]
    if word == "box":
        assert parts[-1]["phones"] == ["k", "s"]
    assert "".join(ph.PHONES[k] for p in parts for k in p["phones"]) == row["ipa"]
    assert sorted(i for p in parts for i in p["positions"]) == list(range(len(word)))


def test_no_guesses():
    for word, ipa in [("read", ""), ("cat", "kʌt"), ("no-such", ""), ("xxzzp", ""), ("ship", "??")]:
        result = ph.generate(word, ipa)
        assert result["status"] == "review" and not result["parts"]
    assert ph.generate("read", "ɹiːd", "en-US")["status"] == "verified"


@pytest.fixture()
def db():
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    c.executescript("""
    PRAGMA foreign_keys=ON;
    CREATE TABLE deci_learning_target (id TEXT, edition_id TEXT, kind TEXT);
    CREATE TABLE deci_target_form (id TEXT,target_id TEXT,kind TEXT,surface TEXT);
    CREATE TABLE deci_form_phonetic (form_id TEXT,notation TEXT,ipa TEXT,locale TEXT,variant TEXT);
    INSERT INTO deci_learning_target VALUES ('a','one','vocabulary'),('b','two','vocabulary');
    INSERT INTO deci_target_form VALUES ('1','a','head','cake'),('2','b','head','cake'),
      ('3','b','head','read'),('4','b','head','ship'),('5','b','variant','cake');
    """)
    yield c
    c.close()


def test_shared_import_integrity_and_review(db):
    assert sync_edition(db, "one")["changed"] == 1
    assert sync_edition(db, "two")["changed"] == 2
    assert rebuild(db)["changed"] == 0
    assert db.execute("select count(*) from deci_word_phonics").fetchone()[0] == 3
    assert db.execute("select count(*) from deci_phonics_segment").fetchone()[0] == 6
    assert db.execute("pragma foreign_key_check").fetchone() is None
    change = dict(
        id=ph.source_key("read"),
        status="approved",
        reviewer="test",
        ipa="ɹid",
        parts=ph.align("read", ("r", "ii", "d")),
    )
    with pytest.raises(ValueError):
        review(db, [change])
    db.execute("INSERT INTO deci_form_phonetic values('3','IPA','riːd','en','textbook')")
    pending = []
    rebuild(db, pending=pending)
    assert pending[0]["forms"] == [dict(form_id="3", book="two")]
    change["id"] = pending[0]["id"]
    with pytest.raises(ValueError):
        review(db, [dict(change, ipa="ɹɛd")])
    with pytest.raises(ValueError):
        review(db, [dict(change, parts=[change["parts"][0]] * 3)])
    review(db, [change])
    assert rebuild(db)["status"] == {"verified": 3, "approved": 1}
    db.execute("INSERT INTO deci_form_phonetic values('1','IPA','kʌt','en-US','default')")
    assert sync_edition(db, "one")["status"] == {"review": 1}
    assert sync_edition(db, "two")["status"] == {"verified": 2, "approved": 1}


def test_import_rollback(db):
    install(db)
    db.execute("BEGIN")
    sync_edition(db, "one")
    db.rollback()
    assert db.execute("SELECT COUNT(*) FROM deci_word_phonics").fetchone()[0] == 0


def test_catalog_requires_matching_audited_material(db, monkeypatch):
    from deci import phonics_catalog as service

    monkeypatch.setattr(
        service, "load_bookshelf", lambda c, b: [dict(title="Book", unit_labels={})] if b == "two" else []
    )
    rows = [
        dict(form_id=ident, line=word, unit_no=1, clue=word, audio="/deci/v1/course-preview/media/example")
        for ident, word in [("2", "cake"), ("3", "read"), ("4", "ship")]
    ]
    rows[-1]["audio"] = None
    monkeypatch.setattr(service, "course_words", lambda c, b: rows)
    sync_edition(db, "two")
    assert service.catalog(db, "one") is None
    assert [r["word"] for r in service.catalog(db, "two")["items"]] == ["cake"]
    db.execute(
        "UPDATE deci_phonics_segment SET positions_json='[0]' WHERE plan_id=? AND seq=1", (ph.source_key("cake"),)
    )
    assert not service.catalog(db, "two")["items"]
    db.execute("INSERT INTO deci_form_phonetic values('4','IPA','kʌt','en-US','default')")
    rows[-1]["audio"] = "/deci/v1/course-preview/media/ship"
    assert not service.catalog(db, "two")["items"]
