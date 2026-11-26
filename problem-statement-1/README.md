# Problem Statement 1

Three small command-line scripts, one per task. They need Python 3.10+ and the packages in the repo's [`requirements.txt`](../requirements.txt) (`requests`, `matplotlib`, and `pytest` for the tests). Run them from this folder.

## 1. API data retrieval and storage

[`books_to_sqlite.py`](books_to_sqlite.py) fetches books from the Open Library search API, stores them in SQLite and prints what's in the database.

```bash
python books_to_sqlite.py                                    # default search: "computer security"
python books_to_sqlite.py --query "operating systems" --limit 30
python books_to_sqlite.py --from-file tests/fixtures/openlibrary_search.json   # offline
```

```
Fetched 20 books (20 new). books.db now has 20 books.

Year  Title                                               Author(s)
----  --------------------------------------------------  ----------------------------------------
1991  Computer Security Basics                            Deborah Russell, Sr. G.T Gangemi, Ric...
1994  Fundamentals of Computer Security Technology        Edward G. Amoroso
1996  Computer security for dummies                       Peter T. Davis
1999  Computer security                                   Dieter Gollmann
2002  Computer Security                                   Matt Bishop
...
```

**Assumptions and choices**

- **Which API.** The task describes a books API that returns title, author and publication year. Open Library's [`search.json`](https://openlibrary.org/developers/api) endpoint is free, needs no key, and returns exactly those fields (`title`, `author_name`, `first_publish_year`), so I used it instead of a mock. The request asks only for the fields I store.
- **Schema.** One `books` table. `work_key` (Open Library's work ID) is `UNIQUE` and saving is an upsert on it, so running the script again refreshes existing rows instead of duplicating them.
- **Authors** are stored as one comma-separated string, which is enough for display. If we needed to query by author I'd move them into an `authors` table with a join table. The API sometimes lists the same person twice for one work, so repeated names are dropped.
- **Missing data.** Entries without a title or ID are skipped. A missing author or year is stored as `NULL` and shown as `unknown` / `-`.
- **Network.** Every request has a timeout. Connection errors, 429s and 5xx responses are retried three times with exponential backoff. I hit several timeouts from Open Library while building this, so it wasn't a hypothetical. `--from-file` replays a saved response (the tests use the same file).
- **Display.** The table at the end is read back from SQLite rather than from the API response, so it shows what was actually stored. It lists the whole database, so books from earlier runs with other queries appear too.
- **SQL.** Every query uses `?` placeholders. No values are formatted into SQL strings.

## 2. Data processing and visualization

There's no public API for student test scores, so I wrote a small one. [`mock_scores_api.py`](mock_scores_api.py) serves [`data/students.json`](data/students.json) at `GET /api/students` using only Python's standard library. It binds to `127.0.0.1` by default, so other machines can't reach it.

[`scores_report.py`](scores_report.py) fetches the data over HTTP, validates it, prints per-student, per-subject and class averages, and saves a bar chart.

```bash
python mock_scores_api.py        # terminal 1, leave it running
python scores_report.py          # terminal 2, writes output/scores_chart.png
```

Each record in the dataset looks like this:

```json
{"roll_no": 1, "name": "Aarav Sharma", "scores": {"Data Structures": 78, "Operating Systems": 84, "Computer Networks": 71}}
```

```
Internal Assessment 1, B.E. CSE, Section A (12 students, scores out of 100)

Student          Data Structures  Operating Systems  Computer Networks  Average
---------------  ---------------  -----------------  -----------------  -------
Aarav Sharma                  78                 84                 71     77.7
Diya Patel                    92                 88                 94     91.3
Rohan Iyer                    65                 58                 70     64.3
...
Rahul Verma                   69                 74                 63     68.7
---------------  ---------------  -----------------  -----------------  -------
Subject average             73.9               74.3               73.8

Class average: 74.0
Highest: Diya Patel (91.3)    Lowest: Arjun Menon (52.7)
Chart saved to output/scores_chart.png
```

![Average score per student](output/scores_chart.png)

**Assumptions and choices**

- **Which average.** I report three: each student's average across subjects, each subject's average across students, and the class average, which is the mean of every individual score. With complete data the class average is the same as the mean of the student averages.
- **Bad records are skipped, not guessed at.** A record with no name, a non-numeric score, `NaN`, or a score outside 0 to `max_score` is left out with a warning, so one broken record can't skew the class average. A student who is missing a subject is averaged over the subjects they do have.
- **The chart** sorts students by average so the spread is easy to read, and draws the class average as a dashed line. It uses matplotlib's `Figure` class instead of `pyplot`, so it works on machines without a display (CI, servers).
- **Errors.** If the API isn't running, the script says so and how to start it, instead of printing a stack trace.

## 3. CSV data import

[`csv_to_sqlite.py`](csv_to_sqlite.py) reads users from a CSV file and inserts them into a `users` table.

```bash
python csv_to_sqlite.py data/users.csv --show
```

[`data/users.csv`](data/users.csv) is deliberately messy, the way real exports usually are:

| Line | Row | What happens |
|---|---|---|
| 4 | `  Chirag   Gowda ,  Chirag.Gowda@Example.COM` | inserted as `Chirag Gowda`, `chirag.gowda@example.com` |
| 5 | `Deepika Rao,deepika.rao@example` | rejected: the domain has no dot |
| 7 | `,farhan.ali@example.com` | rejected: no name |
| 9 | `Bhavana Shetty,BHAVANA.SHETTY@example.com` | skipped: same email as line 3 |
| 10 | `Harini Murthy,harini murthy@example.com` | rejected: space in the email |
| 11 | `"Iyer, Karthik",karthik.iyer@example.co.in` | inserted, the quoted comma stays part of the name |

```
Read 12 rows from data/users.csv: 8 inserted, 1 already in the database, 3 rejected.

Rejected:
  line 5: invalid email 'deepika.rao@example'
  line 7: missing name
  line 10: invalid email 'harini murthy@example.com'

Already in the database (skipped):
  line 9: bhavana.shetty@example.com

users.db now has 8 users.

 id  name             email
  1  Aditya Kulkarni  aditya.kulkarni@example.com
  2  Bhavana Shetty   bhavana.shetty@example.com
  3  Chirag Gowda     chirag.gowda@example.com
  ...
  8  Manoj Kumar      manoj.kumar+newsletter@example.com
```

Running the same command again inserts nothing and lists all nine matching rows as already in the database.

**Assumptions and choices**

- **Columns.** The file needs a header row with `name` and `email`, in any case and with or without surrounding spaces. Other columns are ignored.
- **Normalising.** Runs of whitespace in names are collapsed to one space. Emails are trimmed and lowercased, and the column is `UNIQUE COLLATE NOCASE`, so `A@example.com` and `a@example.com` count as the same user. Strictly speaking the part before the `@` may be case-sensitive, but in practice mail providers treat it as case-insensitive.
- **Email validation** uses the pattern browsers apply to `<input type="email">`, plus a required dot in the domain and the 254-character limit from RFC 5321. It isn't a full RFC 5322 parser, and no format check can prove a mailbox exists. Only a confirmation email can do that.
- **Duplicates** are skipped whether the email is already in the database or appeared earlier in the same file, so importing a file twice is safe.
- **Rejected rows** are reported with their line numbers, and the rest of the file is still imported. The whole import runs in one transaction, so if something fails halfway (say the file turns out not to be UTF-8), nothing is written.
- **Encoding.** UTF-8, with or without the byte order mark Excel adds when saving as "CSV UTF-8".
- **Security.** Values reach SQLite only through `?` placeholders. Names are stored exactly as written, so if this table is ever exported back to CSV for Excel, cells starting with `=`, `+`, `-` or `@` should be escaped to prevent CSV injection.

## Tests

```bash
pytest           # run from the repo root
```

The tests don't need network access. The Open Library tests use a real saved response ([`tests/fixtures/openlibrary_search.json`](tests/fixtures/openlibrary_search.json)) and a fake HTTP session, and the scores tests start the mock API on a random free port. They cover upserts and re-runs, messy API records, invalid scores (including `true`, which Python would otherwise count as the integer 1, and `NaN`), email edge cases, header and BOM handling, and an import that fails halfway and must leave the database empty.
