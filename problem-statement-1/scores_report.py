"""Fetch student test scores from an API, work out the averages and save a bar chart.

Start the mock API first (python mock_scores_api.py), then in another terminal:

    python scores_report.py
    python scores_report.py --url http://127.0.0.1:8000/api/students --out output/scores_chart.png
"""

import argparse
import math
import statistics
import sys
from dataclasses import dataclass
from pathlib import Path

import requests
from matplotlib.figure import Figure  # Figure directly, no pyplot: works without a display

DEFAULT_URL = "http://127.0.0.1:8000/api/students"


@dataclass(frozen=True)
class Student:
    name: str
    scores: dict[str, float]

    @property
    def average(self) -> float:
        return statistics.fmean(self.scores.values())


def fetch_dataset(url: str) -> dict:
    response = requests.get(url, timeout=10)
    response.raise_for_status()
    return response.json()


def parse_students(payload: dict) -> tuple[list[Student], list[str]]:
    """Validate the records. Returns the usable students and a note for each skipped record."""
    if not isinstance(payload, dict) or not isinstance(payload.get("students"), list):
        raise ValueError("response has no 'students' list")
    max_score = payload.get("max_score", 100)
    if isinstance(max_score, bool) or not isinstance(max_score, (int, float)) or max_score <= 0:
        raise ValueError(f"invalid max_score: {max_score!r}")

    students, skipped = [], []
    for number, record in enumerate(payload["students"], start=1):
        problem = find_problem(record, max_score)
        if problem:
            skipped.append(f"record {number}: {problem}")
        else:
            students.append(Student(record["name"].strip(), dict(record["scores"])))
    return students, skipped


def find_problem(record: object, max_score: float) -> str | None:
    if not isinstance(record, dict):
        return "not a JSON object"
    name = record.get("name")
    if not isinstance(name, str) or not name.strip():
        return "missing name"
    scores = record.get("scores")
    if not isinstance(scores, dict) or not scores:
        return f"{name}: no scores"
    for subject, score in scores.items():
        # bool is a subclass of int, so without this check `true` would count as a score of 1.
        if isinstance(score, bool) or not isinstance(score, (int, float)) or not math.isfinite(score):
            return f"{name}: {subject} score {score!r} is not a number"
        if not 0 <= score <= max_score:
            return f"{name}: {subject} score {score} is outside 0-{max_score}"
    return None


def subject_averages(students: list[Student]) -> dict[str, float]:
    by_subject: dict[str, list[float]] = {}
    for student in students:
        for subject, score in student.scores.items():
            by_subject.setdefault(subject, []).append(score)
    return {subject: statistics.fmean(scores) for subject, scores in by_subject.items()}


def class_average(students: list[Student]) -> float:
    """Mean of every individual score in the class."""
    return statistics.fmean(score for s in students for score in s.scores.values())


def print_report(students: list[Student], heading: str) -> None:
    per_subject = subject_averages(students)
    subjects = list(per_subject)
    name_width = max(len(label) for label in ["Subject average", *(s.name for s in students)])
    widths = [max(len(subject), 7) for subject in subjects]

    def row(label: str, cells: list[str], average: str) -> str:
        middle = "  ".join(f"{cell:>{w}}" for cell, w in zip(cells, widths))
        return f"{label:<{name_width}}  {middle}  {average:>7}".rstrip()

    rule = row("-" * name_width, ["-" * w for w in widths], "-" * 7)
    print(heading, end="\n\n")
    print(row("Student", subjects, "Average"))
    print(rule)
    for s in students:
        cells = [f"{s.scores[subject]:g}" if subject in s.scores else "-" for subject in subjects]
        print(row(s.name, cells, f"{s.average:.1f}"))
    print(rule)
    print(row("Subject average", [f"{per_subject[subject]:.1f}" for subject in subjects], ""))

    best = max(students, key=lambda s: s.average)
    worst = min(students, key=lambda s: s.average)
    print(f"\nClass average: {class_average(students):.1f}")
    print(f"Highest: {best.name} ({best.average:.1f})    Lowest: {worst.name} ({worst.average:.1f})")


def build_chart(students: list[Student], title: str, max_score: float) -> Figure:
    ranked = sorted(students, key=lambda s: s.average, reverse=True)
    positions = range(len(ranked))
    average = class_average(students)

    fig = Figure(figsize=(10, 5.5), layout="constrained")
    ax = fig.subplots()
    bars = ax.bar(positions, [s.average for s in ranked], color="#4C72B0")
    # White box behind each label so a value close to the average stays readable over the line.
    ax.bar_label(bars, fmt="%.1f", padding=2, fontsize=8,
                 bbox={"facecolor": "white", "edgecolor": "none", "pad": 0.5})
    ax.axhline(average, color="#C44E52", linestyle="--", linewidth=1.5,
               label=f"Class average: {average:.1f}")
    ax.set_xticks(positions, labels=[s.name for s in ranked], rotation=35, ha="right")
    ax.set_ylim(0, max_score * 1.08)  # headroom so a label on a full-marks bar doesn't hit the title
    ax.set_ylabel("Average score")
    ax.set_title(title)
    ax.legend(loc="upper right")
    ax.spines[["top", "right"]].set_visible(False)
    return fig


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Average student test scores from an API and plot them.")
    parser.add_argument("--url", default=DEFAULT_URL, help="scores API endpoint (default: %(default)s)")
    parser.add_argument("--out", type=Path, default=Path("output/scores_chart.png"),
                        help="where to save the chart (default: %(default)s)")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")  # names the Windows console can't encode

    try:
        payload = fetch_dataset(args.url)
        students, skipped = parse_students(payload)
    except requests.ConnectionError:
        hint = " Start it with: python mock_scores_api.py" if args.url == DEFAULT_URL else ""
        print(f"error: could not connect to {args.url}.{hint}", file=sys.stderr)
        return 1
    except requests.RequestException as exc:
        print(f"error: request to {args.url} failed: {exc}", file=sys.stderr)
        return 1
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    for note in skipped:
        print(f"warning: skipped {note}", file=sys.stderr)
    if not students:
        print("error: no valid student records to report on", file=sys.stderr)
        return 1

    test_name = payload.get("test", "Test scores")
    group = payload.get("class")
    max_score = payload.get("max_score", 100)
    heading = f"{test_name}" + (f", {group}" if group else "")
    print_report(students, f"{heading} ({len(students)} students, scores out of {max_score:g})")

    title = f"{test_name}: average score per student" + (f"\n{group}" if group else "")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    build_chart(students, title, max_score).savefig(args.out, dpi=150)
    print(f"Chart saved to {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
