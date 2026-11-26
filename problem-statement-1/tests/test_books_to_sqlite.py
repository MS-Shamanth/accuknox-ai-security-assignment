import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

import books_to_sqlite as books
from books_to_sqlite import Book

# A real response from the Open Library search API (q="computer security", limit=20).
FIXTURE = Path(__file__).parent / "fixtures" / "openlibrary_search.json"


@pytest.fixture
def conn():
    with closing(sqlite3.connect(":memory:")) as conn:
        conn.execute(books.SCHEMA)
        yield conn


def test_parse_books_cleans_up_messy_records():
    payload = {
        "docs": [
            {"key": "/works/OL1W", "title": "Machine learning",
             "author_name": ["Kevin P. Murphy", "Kevin P. Murphy"], "first_publish_year": 2012},
            {"key": "/works/OL2W", "title": "  Untitled   draft ", "author_name": []},
            {"key": "/works/OL3W", "author_name": ["No Title"]},
            {"title": "No key"},
            "not an object",
        ]
    }
    assert books.parse_books(payload) == [
        Book("/works/OL1W", "Machine learning", "Kevin P. Murphy", 2012),
        Book("/works/OL2W", "Untitled draft", None, None),
    ]


def test_parse_books_reads_a_real_api_response():
    parsed = books.parse_books(json.loads(FIXTURE.read_text(encoding="utf-8")))
    assert len(parsed) == 20
    assert parsed[0] == Book("/works/OL1864988W", "Computer security", "William Stallings", 2007)


@pytest.mark.parametrize("payload", [{}, {"docs": "oops"}, [], None])
def test_parse_books_rejects_unexpected_responses(payload):
    with pytest.raises(ValueError):
        books.parse_books(payload)


def test_saving_twice_does_not_duplicate(conn):
    batch = [Book("/works/OL1W", "A", "X", 2001), Book("/works/OL2W", "B", None, None)]
    assert books.save_books(conn, batch) == 2
    assert books.save_books(conn, batch) == 0
    assert books.count_books(conn) == 2


def test_saving_again_refreshes_changed_records(conn):
    books.save_books(conn, [Book("/works/OL1W", "Old title", None, None)])
    books.save_books(conn, [Book("/works/OL1W", "New title", "Someone", 1999)])
    assert books.load_books(conn) == [Book("/works/OL1W", "New title", "Someone", 1999)]


def test_books_are_listed_by_year_with_unknown_years_last(conn):
    books.save_books(conn, [
        Book("/works/OL1W", "Undated", None, None),
        Book("/works/OL2W", "Newer", None, 2010),
        Book("/works/OL3W", "Older", None, 1990),
    ])
    assert [b.title for b in books.load_books(conn)] == ["Older", "Newer", "Undated"]


def test_fetch_books_sends_the_expected_request():
    calls = []

    class FakeResponse:
        def raise_for_status(self):
            pass

        def json(self):
            return {"docs": []}

    class FakeSession:
        def get(self, url, params, timeout):
            calls.append((url, params, timeout))
            return FakeResponse()

    assert books.fetch_books("operating systems", 5, session=FakeSession()) == {"docs": []}
    url, params, timeout = calls[0]
    assert url == books.SEARCH_URL
    assert params == {"q": "operating systems", "fields": books.FIELDS, "limit": 5}
    assert timeout, "requests without a timeout can hang forever"


def test_main_stores_and_prints_books(tmp_path, capsys):
    db = tmp_path / "books.db"
    assert books.main(["--from-file", str(FIXTURE), "--db", str(db)]) == 0
    out = capsys.readouterr().out
    assert "Fetched 20 books (20 new)" in out
    assert "William Stallings" in out

    assert books.main(["--from-file", str(FIXTURE), "--db", str(db)]) == 0
    assert "Fetched 20 books (0 new)" in capsys.readouterr().out
    with closing(sqlite3.connect(db)) as check:
        assert check.execute("SELECT COUNT(*) FROM books").fetchone()[0] == 20


def test_main_reports_network_errors(monkeypatch, tmp_path, capsys):
    def offline(*args, **kwargs):
        raise books.requests.ConnectionError("network is unreachable")

    monkeypatch.setattr(books, "fetch_books", offline)
    assert books.main(["--db", str(tmp_path / "books.db")]) == 1
    assert "could not get data from Open Library" in capsys.readouterr().err


def test_main_rejects_bad_limit(tmp_path):
    with pytest.raises(SystemExit):
        books.main(["--limit", "0", "--db", str(tmp_path / "books.db")])
