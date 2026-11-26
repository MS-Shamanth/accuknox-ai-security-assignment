"""Fetch books from the Open Library API, save them to SQLite and print what was stored.

Examples:
    python books_to_sqlite.py
    python books_to_sqlite.py --query "operating systems" --limit 30
    python books_to_sqlite.py --from-file tests/fixtures/openlibrary_search.json
"""

import argparse
import json
import sqlite3
import sys
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

SEARCH_URL = "https://openlibrary.org/search.json"
FIELDS = "key,title,author_name,first_publish_year"
# Open Library asks clients to identify themselves instead of sending the default
# python-requests User-Agent.
USER_AGENT = "books-to-sqlite/1.0"

SCHEMA = """
CREATE TABLE IF NOT EXISTS books (
    id               INTEGER PRIMARY KEY,
    work_key         TEXT    NOT NULL UNIQUE,  -- Open Library work id, e.g. /works/OL1864988W
    title            TEXT    NOT NULL,
    author           TEXT,                     -- comma-separated, NULL if unknown
    publication_year INTEGER,                  -- year of first publication, NULL if unknown
    fetched_at       TEXT    NOT NULL          -- UTC, ISO 8601
)
"""

UPSERT = """
INSERT INTO books (work_key, title, author, publication_year, fetched_at)
VALUES (?, ?, ?, ?, ?)
ON CONFLICT (work_key) DO UPDATE SET
    title            = excluded.title,
    author           = excluded.author,
    publication_year = excluded.publication_year,
    fetched_at       = excluded.fetched_at
"""


@dataclass(frozen=True)
class Book:
    work_key: str
    title: str
    author: str | None
    publication_year: int | None


def make_session() -> requests.Session:
    """A session that retries connection errors, 429s and 5xx responses with backoff."""
    session = requests.Session()
    session.headers["User-Agent"] = USER_AGENT
    retry = Retry(total=3, backoff_factor=1, status_forcelist=(429, 500, 502, 503, 504))
    session.mount("https://", HTTPAdapter(max_retries=retry))
    return session


def fetch_books(query: str, limit: int, session: requests.Session | None = None) -> dict:
    session = session or make_session()
    response = session.get(
        SEARCH_URL,
        params={"q": query, "fields": FIELDS, "limit": limit},
        timeout=(10, 30),  # (connect, read) seconds; the API is sometimes slow
    )
    response.raise_for_status()
    return response.json()


def parse_books(payload: dict) -> list[Book]:
    """Turn an API response into Book records, skipping entries without a key or title."""
    docs = payload.get("docs") if isinstance(payload, dict) else None
    if not isinstance(docs, list):
        raise ValueError("unexpected response from Open Library: no 'docs' list")

    books = []
    for doc in docs:
        if not isinstance(doc, dict):
            continue
        key, title = doc.get("key"), doc.get("title")
        if not isinstance(key, str) or not isinstance(title, str) or not title.strip():
            continue
        year = doc.get("first_publish_year")
        books.append(
            Book(
                work_key=key,
                title=" ".join(title.split()),
                author=join_authors(doc.get("author_name")),
                publication_year=year if isinstance(year, int) else None,
            )
        )
    return books


def join_authors(names: object) -> str | None:
    if not isinstance(names, list):
        return None
    # The API sometimes lists the same person twice, e.g. ["Kevin P. Murphy", "Kevin P. Murphy"].
    unique = dict.fromkeys(n.strip() for n in names if isinstance(n, str) and n.strip())
    return ", ".join(unique) or None


def save_books(conn: sqlite3.Connection, books: list[Book]) -> int:
    """Insert new books and refresh existing ones. Returns how many rows were new."""
    fetched_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    before = count_books(conn)
    with conn:  # one transaction for the whole batch
        conn.executemany(
            UPSERT,
            [(b.work_key, b.title, b.author, b.publication_year, fetched_at) for b in books],
        )
    return count_books(conn) - before


def count_books(conn: sqlite3.Connection) -> int:
    return conn.execute("SELECT COUNT(*) FROM books").fetchone()[0]


def load_books(conn: sqlite3.Connection) -> list[Book]:
    rows = conn.execute(
        """
        SELECT work_key, title, author, publication_year
        FROM books
        ORDER BY publication_year IS NULL, publication_year, title
        """
    ).fetchall()
    return [Book(*row) for row in rows]


def print_books(books: list[Book]) -> None:
    print(f"{'Year':<6}{'Title':<52}Author(s)")
    print(f"{'----':<6}{'-' * 50:<52}{'-' * 40}")
    for book in books:
        year = str(book.publication_year) if book.publication_year else "-"
        print(f"{year:<6}{shorten(book.title, 50):<52}{shorten(book.author or 'unknown', 40)}")


def shorten(text: str, width: int) -> str:
    return text if len(text) <= width else text[: width - 3] + "..."


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Fetch books from Open Library into SQLite.")
    parser.add_argument("--query", default="computer security",
                        help='search terms (default: "%(default)s")')
    parser.add_argument("--limit", type=int, default=20,
                        help="number of books to fetch, 1-100 (default: %(default)s)")
    parser.add_argument("--db", default="books.db",
                        help="SQLite database file (default: %(default)s)")
    parser.add_argument("--from-file", type=Path, metavar="JSON",
                        help="use a saved API response instead of calling the API")
    args = parser.parse_args(argv)
    if not 1 <= args.limit <= 100:
        parser.error("--limit must be between 1 and 100")

    # Titles can contain characters the Windows console code page can't encode.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")

    try:
        if args.from_file:
            payload = json.loads(args.from_file.read_text(encoding="utf-8"))
        else:
            payload = fetch_books(args.query, args.limit)
        books = parse_books(payload)
    except requests.RequestException as exc:  # must come before OSError, it's a subclass
        print(f"error: could not get data from Open Library: {exc}", file=sys.stderr)
        return 1
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    with closing(sqlite3.connect(args.db)) as conn:
        conn.execute(SCHEMA)
        new = save_books(conn, books)
        stored = load_books(conn)

    print(f"Fetched {len(books)} books ({new} new). {args.db} now has {len(stored)} books.\n")
    print_books(stored)
    return 0


if __name__ == "__main__":
    sys.exit(main())
