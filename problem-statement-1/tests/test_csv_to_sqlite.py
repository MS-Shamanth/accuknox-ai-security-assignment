import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

import csv_to_sqlite as importer

SAMPLE = Path(__file__).parents[1] / "data" / "users.csv"


@pytest.fixture
def conn():
    with closing(sqlite3.connect(":memory:")) as conn:
        conn.execute(importer.SCHEMA)
        yield conn


def user_count(conn):
    return conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]


def test_sample_file(conn):
    report = importer.import_users(conn, SAMPLE)
    assert report.rows == 12
    assert report.inserted == 8
    assert report.duplicates == [(9, "bhavana.shetty@example.com")]
    assert report.rejected == [
        (5, "invalid email 'deepika.rao@example'"),
        (7, "missing name"),
        (10, "invalid email 'harini murthy@example.com'"),
    ]
    assert user_count(conn) == 8


def test_reimporting_the_same_file_adds_nothing(conn):
    importer.import_users(conn, SAMPLE)
    again = importer.import_users(conn, SAMPLE)
    assert again.inserted == 0
    assert len(again.duplicates) == 9
    assert user_count(conn) == 8


def test_names_and_emails_are_normalised(conn):
    importer.import_users(conn, SAMPLE)
    rows = dict(conn.execute("SELECT email, name FROM users").fetchall())
    assert rows["chirag.gowda@example.com"] == "Chirag Gowda"
    assert rows["karthik.iyer@example.co.in"] == "Iyer, Karthik"  # quoted comma survives


@pytest.mark.parametrize("email", [
    "a@example.com",
    "first.last+tag@mail.example.co.in",
    "under_score-dash@example.org",
    "a" * 242 + "@example.com",  # 254 characters, the maximum
])
def test_valid_emails(email):
    assert importer.clean_row({"name": "A", "email": email}) == ("A", email)


@pytest.mark.parametrize("email", [
    "",
    "plainaddress",
    "a@example",
    "a b@example.com",
    "@example.com",
    "a@@example.com",
    "a@-example.com",
    "a@example..com",
    "a" * 243 + "@example.com",  # 255 characters
])
def test_invalid_emails(email):
    with pytest.raises(ValueError):
        importer.clean_row({"name": "A", "email": email})


def test_header_case_spaces_and_bom_are_ignored(conn, tmp_path):
    path = tmp_path / "users.csv"
    path.write_text(" Name , EMAIL ,city\nAsha,asha@example.com,Mysuru\n", encoding="utf-8-sig")
    assert importer.import_users(conn, path).inserted == 1


def test_missing_column_is_an_error(conn, tmp_path):
    path = tmp_path / "users.csv"
    path.write_text("name,phone\nAsha,12345\n", encoding="utf-8")
    with pytest.raises(ValueError, match="needs 'name' and 'email'"):
        importer.import_users(conn, path)


def test_empty_file_is_an_error(conn, tmp_path):
    path = tmp_path / "users.csv"
    path.write_text("", encoding="utf-8")
    with pytest.raises(ValueError, match="empty"):
        importer.import_users(conn, path)


def test_failed_import_writes_nothing(conn, tmp_path):
    # Enough valid rows that the decoder hits the bad bytes after inserts have started.
    good_rows = "".join(f"User {i},user{i}@example.com\n" for i in range(2000))
    path = tmp_path / "users.csv"
    path.write_bytes(b"name,email\n" + good_rows.encode() + b"Broken,\xff\xfe@example.com\n")
    with pytest.raises(UnicodeDecodeError):
        importer.import_users(conn, path)
    assert user_count(conn) == 0


def test_main_prints_a_report(tmp_path, capsys):
    db = tmp_path / "users.db"
    assert importer.main([str(SAMPLE), "--db", str(db), "--show"]) == 0
    out = capsys.readouterr().out
    assert "8 inserted, 1 already in the database, 3 rejected" in out
    assert "line 5: invalid email 'deepika.rao@example'" in out
    assert "now has 8 users" in out
    assert "manoj.kumar+newsletter@example.com" in out


def test_main_with_missing_file_does_not_create_a_database(tmp_path, capsys):
    db = tmp_path / "users.db"
    assert importer.main([str(tmp_path / "nope.csv"), "--db", str(db)]) == 1
    assert "not found" in capsys.readouterr().err
    assert not db.exists()


def test_main_with_non_utf8_file(tmp_path, capsys):
    path = tmp_path / "users.csv"
    path.write_bytes("name,email\nJosé,jose@example.com\n".encode("cp1252"))
    assert importer.main([str(path), "--db", str(tmp_path / "users.db")]) == 1
    assert "not UTF-8" in capsys.readouterr().err
