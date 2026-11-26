# AccuKnox AI Security Engineer Trainee: assignment

**Shamanth M S** · shamanthms1@gmail.com · [github.com/MS-Shamanth](https://github.com/MS-Shamanth) · [LinkedIn](https://www.linkedin.com/in/ms-shamanth)

| Part | Question | Answer |
|---|---|---|
| Problem Statement 1 | 1. Fetch books from a REST API, store them in SQLite, display them | [`books_to_sqlite.py`](problem-statement-1/books_to_sqlite.py) |
| | 2. Fetch student test scores from an API, average them, draw a bar chart | [`scores_report.py`](problem-statement-1/scores_report.py), [`mock_scores_api.py`](problem-statement-1/mock_scores_api.py) |
| | 3. Import users from a CSV file into SQLite | [`csv_to_sqlite.py`](problem-statement-1/csv_to_sqlite.py) |
| | 4. Most complex Python code I've written | [below](#4-most-complex-python-code-ive-written) |
| | 5. Most complex database code I've written | [below](#5-most-complex-database-code-ive-written) |
| Assignment 2 | Self-rating, LLM chatbot architecture, vector databases | [`assignment-2/README.md`](assignment-2/README.md) |
| Assignment 3 | A project I'm proud of, and why it's hard | [below](#assignment-3) |

## Problem Statement 1

The code is in [`problem-statement-1/`](problem-statement-1/), and its [README](problem-statement-1/README.md) lists the assumptions I made, the design choices and sample output. In short:

- **Books:** pulls books from the Open Library search API and upserts them into SQLite on the Open Library work ID, so re-running never creates duplicates. The table it prints is read back from the database. Requests have timeouts and retries with backoff, and `--from-file` replays a saved response when there's no network.
- **Student scores:** there's no public API for this, so [`mock_scores_api.py`](problem-statement-1/mock_scores_api.py) serves a JSON dataset over HTTP using only the standard library. [`scores_report.py`](problem-statement-1/scores_report.py) fetches it, validates every record, prints per-student, per-subject and class averages, and saves the chart below.
- **CSV import:** normalises names and emails, validates emails, skips duplicates (case-insensitive), and reports rejected rows by line number. The whole import is one transaction.

There are 46 tests, and `pytest` runs them without network access.

![Average score per student](problem-statement-1/output/scores_chart.png)

### Running it

Needs Python 3.10 or newer.

```bash
python -m venv .venv
.venv\Scripts\activate             # Windows; on macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
pytest

cd problem-statement-1
python books_to_sqlite.py
python csv_to_sqlite.py data/users.csv --show
python mock_scores_api.py          # leave this running, then in a second terminal:
python scores_report.py
```

### 4. Most complex Python code I've written

**[SatQuery ARC, backend](https://github.com/MS-Shamanth/SatQuery-ARC/tree/main/backend/app)**, built for Smart India Hackathon problem SIH26227. It does semantic search and verified change detection over an archive of satellite images. For a selected site it compares two acquisitions, measures the change across spectral indices, and runs a confounder check (seasonality, cloud and haze, misregistration, radiometric drift) before it returns a *supported*, *refuted* or *inconclusive* verdict with a confidence breakdown. The core is in [`tools/change.py`](https://github.com/MS-Shamanth/SatQuery-ARC/blob/main/backend/app/tools/change.py), [`tools/confounders.py`](https://github.com/MS-Shamanth/SatQuery-ARC/blob/main/backend/app/tools/confounders.py), [`tools/verdict.py`](https://github.com/MS-Shamanth/SatQuery-ARC/blob/main/backend/app/tools/verdict.py) and [`core/orchestrator.py`](https://github.com/MS-Shamanth/SatQuery-ARC/blob/main/backend/app/core/orchestrator.py).

### 5. Most complex database code I've written

**[TaskForge, `JobRepository.java`](https://github.com/MS-Shamanth/TaskForge/blob/main/src/main/java/com/shamanth/taskforge/job/JobRepository.java)**, a background job engine that uses PostgreSQL as its queue. Workers claim jobs with `UPDATE ... FOR UPDATE SKIP LOCKED`, so two workers never get the same job and never wait on each other. A lease reaper hands jobs from crashed workers back to the queue. Completion updates are fenced on the worker ID and attempt number, so a worker whose lease expired can't overwrite a newer result. `INSERT ... ON CONFLICT DO NOTHING` makes submissions idempotent, and [`V2__add_claim_index.sql`](https://github.com/MS-Shamanth/TaskForge/blob/main/src/main/resources/db/migration/V2__add_claim_index.sql) adds a partial index that matches the claim query's sort order.

That project is Java. For database code in Python, see the [InternPilot AI backend](https://github.com/MS-Shamanth/InternPilot-AI/tree/main/backend/app): SQLAlchemy 2 models, a repository layer and [Alembic migrations](https://github.com/MS-Shamanth/InternPilot-AI/tree/main/backend/alembic/versions) on PostgreSQL 16.

## Assignment 2

The answers are in [`assignment-2/README.md`](assignment-2/README.md):

1. Self-rating: LLM **A**, Deep Learning **B**, AI **A**, ML **A**, with the reasons.
2. The key components of an LLM chatbot, walked through for an internal help-desk bot, and the security risks that come with them.
3. How vector databases work, and which one I'd pick for an alert triage assistant in a runtime security product (Qdrant, with pgvector as the runner-up), and why.

## Assignment 3

**Project:** [Neuro-Symbolic System-2 Reasoning Architecture](https://github.com/MS-Shamanth/Neuro-Symbolic-Agent). It wraps an LLM in an ACT-R-style symbolic controller that checks every reasoning step before the next one is generated, and rejects or repairs the bad ones.

**Why it's hard:**

1. An LLM's reasoning step is free text, so before it can be checked it has to be forced into a structured form and translated into a symbolic one, and that translation is one more place for errors to hide.
2. Catching wrong arithmetic is the easy layer. The hard one is goal alignment: noticing a step whose math is right but which solves the wrong problem, like computing cost when the question asks for profit.
3. Every step has to be accepted, rejected or repaired before the next one is generated, with deterministic rule selection and an append-only proof trace, so any run can be replayed and audited.

The same idea carries over to runtime security for AI agents: check each step or action before it takes effect, and keep a trace you can audit afterwards.
