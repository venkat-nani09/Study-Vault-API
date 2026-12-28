from fastapi.testclient import TestClient

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import main
from evaluator import EvaluationReport, RubricCheck

client = TestClient(main.app)


def test_health_check():
    resp = client.get("/")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


def test_list_tracks_returns_10():
    resp = client.get("/tracks")
    assert resp.status_code == 200
    tracks = resp.json()
    assert len(tracks) == 10
    slugs = [t["slug"] for t in tracks]
    assert "ai-engineer" in slugs


def test_unknown_track_returns_404():
    resp = client.get("/tracks/does-not-exist/roadmap")
    assert resp.status_code == 404
    assert resp.json()["detail"] == "Track not found"


def test_quiz_hides_correct_answers():
    # Find Python Basics topic_id dynamically
    roadmap = client.get("/tracks/ai-engineer/roadmap").json()
    python_topic = roadmap["phases"][0]["topics"][0]
    resp = client.get(f"/topics/{python_topic['id']}/quiz")
    assert resp.status_code == 200
    questions = resp.json()["questions"]
    assert len(questions) == 10
    assert "correct_option_index" not in questions[0]


def test_evaluate_endpoint_with_mocked_gemini(monkeypatch):
    # Replace real Gemini call with a fast fake report
    def fake_evaluate(project_title: str, rubric: list[str], repo_url: str):
        return EvaluationReport(
            score=85,
            passed=True,
            summary="Clean structure and good docs.",
            checks=[RubricCheck(item=rubric[0], met=True, evidence="Verified in README")],
            next_steps=["Add one more edge-case test."],
        )

    monkeypatch.setattr(main, "evaluate_project_with_gemini", fake_evaluate)

    capstone = client.get("/tracks/ai-engineer/capstone/random").json()["project"]
    resp = client.post(
        f"/projects/{capstone['id']}/evaluate",
        json={"repo_url": "https://github.com/venkat-nani09/ai-restaurant-review-analyzer"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["evaluation"]["score"] == 85
    assert data["evaluation"]["passed"] is True