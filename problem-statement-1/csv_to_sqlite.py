"""Import users (name, email) from a CSV file into a SQLite database.

Examples:
    python csv_to_sqlite.py data/users.csv
    python csv_to_sqlite.py data/users.csv --db users.db --show
"""

import argparse
import csv
import re
import sqlite3
import sys
from contextlib import closing
from dataclasses import dataclass, field
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id         INTEGER PRIMARY KEY,
    name       TEXT NOT NULL,
    email      TEXT NOT NULL UNIQUE COLLATE NOCASE,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
)
"""

INSERT = "INSERT INTO users (name, email) VALUES (?, ?) ON CONFLICT (email) DO NOTHING"

# The rule browsers use for <input type="email"> (WHATWG HTML spec), except that the domain
# must contain a dot: "user@localhost" is technically valid but never a real signup.
EMAIL_RE = re.compile(
    r"[a-zA-Z0-9.!#$%&'*+/=?^_`{|}~-]+"
    r"@[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?"
    r"(?:\.[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?)+"
)
MAX_EMAIL_LENGTH = 254  # longest address that fits in an SMTP path (RFC 5321)


@dataclass
class ImportReport:
    rows: int = 0
    inserted: int = 0
    duplicates: list[tuple[int, str]] = field(default_factory=list)  # (line number, email)
    rejected: list[tuple[int, str]] = field(default_factory=list)    # (line number, reason)


def clean_row(row: dict) -> tuple[str, str]:
    """Normalise one CSV row to (name, email), or raise ValueError saying what's wrong."""
    name = " ".join((row.get("name") or "").split())
    email = (row.get("email") or "").strip().lower()
    if not name:
        raise ValueError("missing name")
    if not email:
        raise ValueError("missing email")
    if len(email) > MAX_EMAIL_LENGTH or not EMAIL_RE.fullmatch(email):
        raise ValueError(f"invalid email {email!r}")
    return name, email


def import_users(conn: sqlite3.Connection, csv_path: Path) -> ImportReport:
    report = ImportReport()
    # utf-8-sig also strips the byte order mark Excel writes when saving as "CSV UTF-8".
    with csv_path.open(newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        if not reader.fieldnames:
            raise ValueError(f"{csv_path} is empty")
        reader.fieldnames = [column.strip().lower() for column in reader.fieldnames]
        if not {"name", "email"} <= set(reader.fieldnames):
            raise ValueError(
                f"{csv_path} needs 'name' and 'email' columns, found: {', '.join(reader.fieldnames)}"
            )

        with conn:  # one transaction: if anything fails halfway, nothing is written
            for row in reader:
                report.rows += 1
                try:
                    name, email = clean_row(row)
                except ValueError as exc:
                    report.rejected.append((reader.line_num, str(exc)))
                    continue
                if conn.execute(INSERT, (name, email)).rowcount:
                    report.inserted += 1
                else:
                    report.duplicates.append((reader.line_num, email))
    return report


def print_report(csv_path: Path, report: ImportReport) -> None:
    print(f"Read {report.rows} rows from {csv_path}: {report.inserted} inserted, "
          f"{len(report.duplicates)} already in the database, {len(report.rejected)} rejected.")
    if report.rejected:
        print("\nRejected:")
        for line, reason in report.rejected:
            print(f"  line {line}: {reason}")
    if report.duplicates:
        print("\nAlready in the database (skipped):")
        for line, email in report.duplicates:
            print(f"  line {line}: {email}")


def print_users(conn: sqlite3.Connection) -> None:
    rows = conn.execute("SELECT id, name, email FROM users ORDER BY id").fetchall()
    width = max((len(name) for _, name, _ in rows), default=4)
    print(f"\n{'id':>3}  {'name':<{width}}  email")
    for user_id, name, email in rows:
        print(f"{user_id:>3}  {name:<{width}}  {email}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Import users (name, email) from a CSV file into SQLite.")
    parser.add_argument("csv_file", type=Path, help="CSV file with a header row that has name and email")
    parser.add_argument("--db", default="users.db", help="SQLite database file (default: %(default)s)")
    parser.add_argument("--show", action="store_true", help="print the users table after importing")
    args = parser.parse_args(argv)

    if not args.csv_file.is_file():
        print(f"error: {args.csv_file} not found", file=sys.stderr)
        return 1
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")  # names the Windows console can't encode

    with closing(sqlite3.connect(args.db)) as conn:
        conn.execute(SCHEMA)
        try:
            report = import_users(conn, args.csv_file)
        except UnicodeDecodeError:  # a ValueError subclass, so it has to be caught first
            print(f"error: {args.csv_file} is not UTF-8 text (in Excel, save it as 'CSV UTF-8')",
                  file=sys.stderr)
            return 1
        except (ValueError, csv.Error) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1

        print_report(args.csv_file, report)
        total = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        print(f"\n{args.db} now has {total} users.")
        if args.show:
            print_users(conn)
    return 0


if __name__ == "__main__":
    sys.exit(main())
