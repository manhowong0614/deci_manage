"""Read-only dictionary paging contract, independent of a live course database."""

from contextlib import nullcontext

from flask import Flask
import pytest

from deci import dictionary as catalog


@pytest.fixture
def lookup(monkeypatch):
    app = Flask(__name__)
    ordered = sorted((f'target-{i}' for i in range(25)), key=catalog.source_id)
    published = ordered[12:]  # First window is entirely unpublished.

    def candidates(conn, books, term, cursor, window):
        keys = [key for key in ordered if catalog.source_id(key) > cursor][:window]
        return {key: 'book' for key in keys}

    def words(conn, keys):
        return [dict(id=key, line='Cat', phonetic_us=None, audio=None, clue='猫', unit_no=1)
                for key in keys if key in published]

    monkeypatch.setattr(catalog, 'practice_database', lambda: nullcontext(None))
    monkeypatch.setattr(catalog, 'practice_books', lambda conn: [dict(id='book', title='Book')])
    monkeypatch.setattr(catalog, 'word_candidates', candidates)
    monkeypatch.setattr(catalog, 'dictionary_words', words)

    def request(**params):
        with app.test_request_context('/dictionary/words', query_string=params):
            return catalog.source_words()

    return request, published


def test_browse_skips_unreleased_targets_and_uses_the_last_visible_cursor(lookup):
    request, published = lookup
    cursor = '0'
    found = []
    for _ in range(5):
        page = request(include_total=0, limit=3, cursor=cursor)
        assert 'total' not in page and page['editions'] == 1
        found.extend(row['word_slug'] for row in page['items'])
        cursor = page['next_cursor']
        if cursor is None:
            break
        assert cursor == str(catalog.source_id(found[-1]))
    assert cursor is None
    assert found == published


def test_search_preserves_exact_total_and_book_scope(lookup):
    request, published = lookup
    page = request(q=' cAT ', book_slug='book', limit=3)
    assert page['total'] == len(published)
    assert len(page['items']) == 3
    assert request(q='cat', cursor=page['next_cursor'])['total'] == len(published)
    assert request(book_slug='unknown')['editions'] == 0
    assert request(q='c_t')['total'] == 0
    assert request(q='cat%')['total'] == 0
