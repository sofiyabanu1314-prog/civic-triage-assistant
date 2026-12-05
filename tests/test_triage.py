"""Unit and API tests for the triage assistant."""
import os
import sys

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import triage_engine  # noqa: E402
from main import app  # noqa: E402
from schemas import TriageRequest  # noqa: E402

client = TestClient(app)


@pytest.fixture(autouse=True)
def no_api_key(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)


def payload(**over):
    base = {"location_or_area": "Velachery, Chennai", "issue_type": "flooding",
            "urgency_level": "medium", "user_situation": "alone", "additional_details": ""}
    base.update(over)
    return base


def test_critical_vs_low():
    crit = client.post("/api/triage", json=payload(urgency_level="critical")).json()
    low = client.post("/api/triage", json=payload(urgency_level="low", issue_type="road_traffic")).json()
    assert crit["priority_level"] == "critical" and crit["call_emergency_now"] is True
    assert low["priority_level"] == "low" and low["call_emergency_now"] is False
    assert crit["priority_score"] > low["priority_score"]


def test_user_context_changes_output():
    elderly = client.post("/api/triage", json=payload(user_situation="elderly")).json()
    student = client.post("/api/triage", json=payload(user_situation="student")).json()
    assert elderly["priority_score"] > student["priority_score"]
    assert any("elderly" in a.lower() for a in elderly["immediate_actions"])
    assert any("warden" in a.lower() for a in student["immediate_actions"])


def test_keywords_escalate_medical():
    r = client.post("/api/triage", json=payload(
        issue_type="medical_safety", urgency_level="high", additional_details="chest pain and fainted")).json()
    assert r["priority_level"] == "critical"
    assert any("Risk keywords" in f for f in r["context_factors"])


def test_response_shape_and_disclaimer():
    r = client.post("/api/triage", json=payload()).json()
    assert r["source"] == "rules" and "112" in r["disclaimer"]
    assert r["immediate_actions"] and r["avoid"] and r["next_steps"]


@pytest.mark.parametrize("bad", [
    payload(location_or_area=""), payload(location_or_area="x" * 101),
    payload(issue_type="alien"), payload(urgency_level="extreme"),
    payload(additional_details="y" * 501), {"foo": "bar"},
])
def test_validation_errors(bad):
    r = client.post("/api/triage", json=bad)
    assert r.status_code == 422 and "error" in r.json()


def test_html_is_sanitized():
    req = TriageRequest(**payload(location_or_area="<script>alert(1)</script>Adyar",
                                  additional_details="<img src=x onerror=1> flooding"))
    assert "<" not in req.location_or_area and ">" not in req.additional_details
    assert "Adyar" in req.location_or_area


def test_fallback_on_gemini_failure(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "fake")

    async def boom(*a, **k):
        raise TimeoutError("timeout")

    monkeypatch.setattr(triage_engine, "_call_gemini", boom)
    r = client.post("/api/triage", json=payload(urgency_level="high"))
    assert r.status_code == 200 and r.json()["source"] == "rules"


def test_gemini_enrichment_never_lowers_priority(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "fake")

    async def ok(*a, **k):
        return {"summary": "<b>Stay calm</b> and move up.", "additional_actions": ["Keep a whistle ready."],
                "additional_avoid": [], "priority_level": "low"}

    monkeypatch.setattr(triage_engine, "_call_gemini", ok)
    r = client.post("/api/triage", json=payload(urgency_level="critical")).json()
    assert r["source"] == "gemini" and r["priority_level"] == "critical"
    assert "<" not in r["summary"] and "Keep a whistle ready." in r["immediate_actions"]


def test_health_index_and_headers():
    assert client.get("/health").json() == {"status": "ok"}
    page = client.get("/")
    assert page.status_code == 200 and "aria-live" in page.text
    assert page.headers["X-Content-Type-Options"] == "nosniff"
