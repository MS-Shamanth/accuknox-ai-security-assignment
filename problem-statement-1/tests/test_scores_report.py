import json
import socket
import threading
from pathlib import Path

import pytest
import requests

import mock_scores_api
import scores_report
from scores_report import Student

DATA = Path(__file__).parents[1] / "data" / "students.json"


@pytest.fixture
def api_url():
    server = mock_scores_api.make_server(port=0)  # port 0: let the OS pick a free port
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}/api/students"
    server.shutdown()
    server.server_close()


def test_api_serves_the_dataset(api_url):
    assert scores_report.fetch_dataset(api_url) == json.loads(DATA.read_text(encoding="utf-8"))


def test_api_returns_404_for_other_paths(api_url):
    response = requests.get(api_url.replace("/api/students", "/api/teachers"), timeout=5)
    assert response.status_code == 404


def test_averages():
    students = [
        Student("A", {"math": 80, "physics": 90}),
        Student("B", {"math": 60, "physics": 70}),
    ]
    assert students[0].average == 85
    assert scores_report.subject_averages(students) == {"math": 70, "physics": 80}
    assert scores_report.class_average(students) == 75


def test_class_average_of_the_sample_dataset():
    students, skipped = scores_report.parse_students(json.loads(DATA.read_text(encoding="utf-8")))
    assert skipped == []
    assert len(students) == 12
    assert scores_report.class_average(students) == pytest.approx(74.0)


def test_bad_records_are_skipped_not_averaged():
    payload = {"max_score": 100, "students": [
        {"name": "Good", "scores": {"math": 80}},
        {"name": "", "scores": {"math": 80}},
        {"name": "Too high", "scores": {"math": 101}},
        {"name": "Negative", "scores": {"math": -5}},
        {"name": "Text", "scores": {"math": "eighty"}},
        {"name": "Bool", "scores": {"math": True}},
        {"name": "NaN", "scores": {"math": float("nan")}},
        {"name": "Empty", "scores": {}},
        "not an object",
    ]}
    students, skipped = scores_report.parse_students(payload)
    assert students == [Student("Good", {"math": 80})]
    assert len(skipped) == 8


@pytest.mark.parametrize("payload", [[], {"data": []}, {"students": [], "max_score": "100"}])
def test_unexpected_payloads_raise(payload):
    with pytest.raises(ValueError):
        scores_report.parse_students(payload)


def test_main_prints_report_and_saves_chart(api_url, tmp_path, capsys):
    chart = tmp_path / "chart.png"
    assert scores_report.main(["--url", api_url, "--out", str(chart)]) == 0
    assert chart.read_bytes().startswith(b"\x89PNG")
    out = capsys.readouterr().out
    assert "Class average: 74.0" in out
    assert "Highest: Diya Patel (91.3)" in out


def test_main_explains_when_the_api_is_down(tmp_path, capsys):
    with socket.socket() as s:  # grab a free port, then close it so nothing is listening
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    url = f"http://127.0.0.1:{port}/api/students"
    assert scores_report.main(["--url", url, "--out", str(tmp_path / "chart.png")]) == 1
    assert "could not connect" in capsys.readouterr().err
