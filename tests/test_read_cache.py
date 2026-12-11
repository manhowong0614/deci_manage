from copy import deepcopy
import os
from uuid import uuid4

import pytest
from redis.exceptions import ConnectionError
from sqlalchemy import event, text

from app import create_app
from deci import dictionary, textbooks
from deci.read_cache import SourceCache
from deci.store import Failure
from ext import db
from vocab_fixture import BOOK, textbook_fixture


class MemoryRedis:
    """Test double for failures and cache payloads, without requiring Redis in CI."""
    def __init__(self):
        self.data = {}

    def get(self, key):
        return self.data.get(key)

    def set(self, key, payload, *, ex, nx):
        assert ex > 0
        if not nx or key not in self.data:
            self.data[key] = payload


@pytest.fixture
def cached_app(tmp_path):
    redis_url = os.getenv("DECI_TEST_REDIS_URL", "")
    app = create_app(dict(TESTING=True, SECRET_KEY="test-dictionary-cache-" * 3,
                          SQLALCHEMY_DATABASE_URI=f"sqlite:///{tmp_path / 'catalog.db'}",
                          DECI_REDIS_URL=redis_url, DECI_CACHE_NAMESPACE=uuid4().hex,
                          DECI_AUDIO_BASE_URL=""))
    if not redis_url:
        app.extensions["deci_read_cache"] = SourceCache(MemoryRedis(), "test")
    with app.app_context():
        textbook_fixture()
        fields = {
            "book": "book_id INTEGER, book_slug TEXT, title_zh TEXT, cover_url TEXT",
            "word": "word_id INTEGER, book_slug TEXT, word_slug TEXT, headword TEXT, "
                    "phonetic_us TEXT, phonetic_uk TEXT, memory_hint TEXT",
            "translation": "translation_id INTEGER, word_slug TEXT, part_of_speech TEXT, gloss_zh TEXT, gloss_en TEXT",
            "phrase": "phrase_id INTEGER, word_slug TEXT, phrase_en TEXT, gloss_zh TEXT",
            "sentence": "sentence_id INTEGER, word_slug TEXT, sentence_en TEXT, gloss_zh TEXT",
            "synonym": "synonym_id INTEGER, word_slug TEXT, part_of_speech TEXT, synonym_en TEXT, gloss_zh TEXT",
            "cognate": "cognate_id INTEGER, word_slug TEXT, part_of_speech TEXT, cognate_en TEXT, gloss_zh TEXT",
        }
        for table, columns in fields.items():
            db.session.execute(text(f"CREATE TABLE deci_vocab_{table} ({columns})"))
        db.session.execute(text("INSERT INTO deci_vocab_book VALUES (1,'PEPXiaoXue3_1','三年级上册',NULL)"))
        db.session.execute(text("INSERT INTO deci_vocab_word VALUES (1,'PEPXiaoXue3_1','book','book',NULL,NULL,NULL)"))
        db.session.execute(text("INSERT INTO deci_vocab_translation VALUES (1,'book','n','书','book')"))
        db.session.commit()
        yield app


def test_public_source_cache_matches_database_payload_without_repeat_queries(cached_app):
    queries = []
    def count(*args):
        queries.append(args[2])

    event.listen(db.engine, "before_cursor_execute", count)
    try:
        first = dict(categories=dictionary.source_categories(), book=dictionary.source_book("PEPXiaoXue3_1"),
                     word=dictionary.source_detail("001"), textbooks=textbooks.books("senior"))
        initial = deepcopy(first)
        assert first["word"]["translations"][0]["gloss_zh"] == "书"
        assert first["textbooks"][0]["id"] == BOOK
        assert queries
        first["word"]["translations"][0]["gloss_zh"] = "changed by caller"
        queries.clear()
        second = dict(categories=dictionary.source_categories(), book=dictionary.source_book("PEPXiaoXue3_1"),
                      word=dictionary.source_detail("1"), textbooks=textbooks.books("senior"))
        assert second == initial
        assert textbooks.books("junior") == []
        assert queries == []
    finally:
        event.remove(db.engine, "before_cursor_execute", count)


def test_down_cache_falls_back_and_loader_errors_are_never_stored(monkeypatch):
    redis = MemoryRedis()
    cache = SourceCache(redis, "test")
    with pytest.raises(RuntimeError):
        cache.load("books", None, 60, lambda: (_ for _ in ()).throw(RuntimeError("db failure")))
    assert not redis.data
    cache.load("books", None, 60, lambda: ["first"])
    key = next(iter(redis.data))
    redis.data[key] = b"broken JSON"
    assert cache.load("books", None, 60, lambda: ["new"]) == ["new"]
    assert cache.load("books", None, 60, lambda: ["unexpected"]) == ["new"]

    def offline(_key):
        raise ConnectionError("offline")

    monkeypatch.setattr(redis, "get", offline)
    assert cache.load("books", None, 60, lambda: ["database"]) == ["database"]
    assert cache.retry_at > 0


def test_invalid_vocabulary_id_and_cursor_never_reach_database(cached_app):
    with pytest.raises(Failure) as detail:
        dictionary.source_detail("9999999999999999999")
    assert detail.value.status == 404
    with cached_app.test_request_context("/?cursor=9999999999999999999"):
        with pytest.raises(Failure) as page:
            dictionary.source_books()
        assert page.value.status == 422
