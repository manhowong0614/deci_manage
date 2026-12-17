from copy import deepcopy
from hashlib import sha256
import os
from uuid import uuid4

import pytest
from redis.exceptions import ConnectionError
from sqlalchemy import event, text

from app import create_app
from deci import dictionary, textbooks
from deci.read_cache import SourceCache, public_course, verified_media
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
def cached_app(tmp_path, monkeypatch):
    redis_url = os.getenv("DECI_TEST_REDIS_URL", "")
    app = create_app(dict(TESTING=True, SECRET_KEY="test-dictionary-cache-" * 3,
                          SQLALCHEMY_DATABASE_URI=f"sqlite:///{tmp_path / 'catalog.db'}",
                          DECI_REDIS_URL=redis_url, DECI_CACHE_NAMESPACE=uuid4().hex,
                          DECI_AUDIO_BASE_URL=""))
    if not redis_url:
        app.extensions["deci_read_cache"] = SourceCache(MemoryRedis(), "test")
    with app.app_context():
        textbook_fixture()
        # Dictionary IDs are derived from course target keys. Exercise the real
        # reader against a small SQL-backed course instead of the retired vocab tables.
        db.session.execute(text("CREATE TABLE fixture_words (id TEXT, line TEXT, clue TEXT)"))
        db.session.execute(text("INSERT INTO fixture_words VALUES ('book-entry','book','书')"))
        db.session.commit()

        def books(conn):
            db.session.execute(text("SELECT 1"))
            return [dict(id=BOOK, title='练习第一册', edition='人教', level='senior', cover_url=None)]

        def words(conn, book, include_phrases):
            return [dict(**row, phonetic_us='bʊk', audio=None, unit_no=1) for row in
                    db.session.execute(text("SELECT * FROM fixture_words")).mappings()]

        monkeypatch.setattr(dictionary, "practice_books", books)
        monkeypatch.setattr(dictionary, "course_words", words)
        monkeypatch.setattr(dictionary, "course_material", lambda *args: [])
        yield app


def test_public_source_cache_matches_database_payload_without_repeat_queries(cached_app):
    word_id = str(dictionary.source_id("book-entry"))
    queries = []
    def count(*args):
        queries.append(args[2])

    event.listen(db.engine, "before_cursor_execute", count)
    try:
        first = dict(categories=dictionary.source_categories(), book=dictionary.source_book(BOOK),
                     word=dictionary.source_detail("00"+word_id), textbooks=textbooks.books("senior"))
        initial = deepcopy(first)
        assert first["book"]["word_count"] == 1
        assert first["word"]["translations"][0]["gloss_zh"] == "书"
        assert first["textbooks"][0]["id"] == BOOK
        assert queries
        first["word"]["translations"][0]["gloss_zh"] = "changed by caller"
        queries.clear()
        second = dict(categories=dictionary.source_categories(), book=dictionary.source_book(BOOK),
                      word=dictionary.source_detail(word_id), textbooks=textbooks.books("senior"))
        assert second == initial
        assert textbooks.books("junior") == []
        assert queries == []
    finally:
        event.remove(db.engine, "before_cursor_execute", count)


def test_phonics_progress_is_private_and_unions_devices(cached_app):
    from test_animal_games import Player
    from deci.identity import Learner

    assert cached_app.test_cli_runner().invoke(args=['init-deci']).exit_code == 0
    db.session.add_all([Learner(nickname='first'), Learner(nickname='second')])
    db.session.commit()
    first, second = Player(cached_app), Player(cached_app, uid=2)
    url = '/deci/v1/me/phonics'

    def read(player):
        res = player.client.get(url, headers={'Authorization': 'Bearer ' + player.token})
        assert res.status_code == 200, res.get_json()
        return res.get_json()

    def write(words, key=None, **extra):
        return first.client.put(url, json={'learner_id': 1, 'words': words, **extra},
                                headers={'Authorization': 'Bearer ' + first.token,
                                         'Idempotency-Key': key or uuid4().hex})

    assert first.client.get(url).status_code == 401
    assert read(first) == {'learner_id': 1, 'words': []}
    key = uuid4().hex
    initial = write(['cat', 'bag'], key)
    assert initial.status_code == 200, initial.get_json()
    assert write(['cat', 'bag'], key).get_json() == initial.get_json()
    assert write(['cat', 'pen']).status_code == 200
    assert write(['bus'], learner_id=2).status_code == 401
    assert 400 <= write(['listen']).status_code < 500
    assert 400 <= write(['bus'], recording='clip').status_code < 500
    assert read(first) == {'learner_id': 1, 'words': ['bag', 'cat', 'pen']}
    assert read(second) == {'learner_id': 2, 'words': []}


def test_dictionary_bookmark_is_private_and_uses_the_flashcard_record(cached_app):
    from test_animal_games import Player
    from deci.identity import Learner

    assert cached_app.test_cli_runner().invoke(args=['init-deci']).exit_code == 0
    db.session.add_all([Learner(nickname='first'), Learner(nickname='second')])
    db.session.commit()

    word_id = str(dictionary.source_id("book-entry"))
    sense_id = 'dictionary.' + word_id
    path = '/deci/v1/dictionary/words/' + word_id
    first, second = Player(cached_app), Player(cached_app, uid=2)

    def read(player, url=path):
        response = player.client.get(url, headers={'Authorization':'Bearer ' + player.token})
        assert response.status_code == 200, response.get_json()
        return response.get_json()

    def save(value, key):
        response = first.client.put('/deci/v1/words/' + sense_id + '/bookmark', json={'saved':value},
                                    headers={'Authorization':'Bearer ' + first.token,'Idempotency-Key':key})
        assert response.status_code == 200, response.get_json()
        return response.get_json()

    initial = read(first)
    assert initial['sense_id'] == sense_id and initial['saved'] is False
    key = uuid4().hex
    assert save(True, key) == save(True, key)
    assert read(first)['saved'] is True
    assert read(second)['saved'] is False
    assert [w['sense_id'] for w in read(first, '/deci/v1/words?filter=saved')['items']] == [sense_id]
    assert save(False, uuid4().hex)['saved'] is False
    assert read(first)['saved'] is False
    assert 'saved' not in dictionary.source_detail(word_id)


def test_course_read_through_and_integrity_recovery(cached_app):
    clip = b"RIFF test audio"
    checksum = sha256(clip).hexdigest()
    with cached_app.test_request_context('/shelf'):
        assert public_course('catalogue', 'book', lambda: ['unit']) == ['unit']
        assert verified_media(checksum, len(clip), lambda: clip) == clip
    with cached_app.test_request_context('/shelf'):
        assert public_course('catalogue', 'book', lambda: pytest.fail('miss')) == ['unit']
        assert verified_media(checksum, len(clip), lambda: pytest.fail('miss')) == clip
        assert public_course('catalogue', 'other', lambda: ['next']) == ['next']
    with cached_app.test_request_context('/start', method='POST'):
        assert public_course('catalogue', 'book', lambda: ['fresh']) == ['fresh']
    client = MemoryRedis()
    cache = SourceCache(client, 'bytes')
    cache.load('media', checksum, 10, lambda: clip, binary=True)
    client.data[next(iter(client.data))] = b'corrupt'
    assert cache.load('media', checksum, 10, lambda: clip, binary=True) == clip
    assert list(client.data.values()) == [clip]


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

def test_book_phonics_progress_is_owner_and_edition_scoped(cached_app,monkeypatch):
    from test_animal_games import Player
    from deci.identity import Learner
    from deci import phonics_catalog as service
    from deci.phonics import source_key

    assert cached_app.test_cli_runner().invoke(args=['init-deci']).exit_code == 0
    db.session.add_all([Learner(nickname='first'), Learner(nickname='second')])
    db.session.commit()
    a, b = Player(cached_app), Player(cached_app,uid=2)
    cat, ship = source_key('cat'), source_key('ship')
    monkeypatch.setattr(service,'allowed_ids',lambda book: {cat,ship} if book=='first' else {cat})
    path='/deci/v1/me/phonics/'

    def get(player,book):
        r=player.client.get(path+book,headers={'Authorization':'Bearer '+player.token})
        assert r.status_code==200
        return r.get_json()['words']

    def write(book,ids,owner=1):
        return a.client.put(path+book,json=dict(learner_id=owner,words=ids),
                            headers={'Authorization':'Bearer '+a.token,'Idempotency-Key':uuid4().hex})

    assert a.client.get(path+'first').status_code==401
    assert write('first',[cat]).status_code==200
    assert write('first',[ship]).status_code==200
    assert write('second',[ship]).status_code==422
    assert write('second',[cat],2).status_code==401
    assert get(a,'first')==sorted([cat,ship])
    assert get(a,'second')==get(b,'first')==[]
