import os

import pytest
from fastapi.testclient import TestClient

from app.main import app


pytestmark = [
    pytest.mark.ollama,
    pytest.mark.skipif(
        os.getenv("RUN_OLLAMA_TESTS") != "1",
        reason="Set RUN_OLLAMA_TESTS=1 to enable real Ollama inference",
    ),
]


VULNERABLE_CODE = """
def calculate(expr):
    return eval(expr)
"""


@pytest.fixture
def client():
    """Create a client for the real Scanner API."""
    with TestClient(app) as test_client:
        yield test_client


def test_real_llm_scan_integration(client):
    """Verify real Bandit detection and real Ollama explanations."""

    response = client.post(
        "/scan",
        json={
            "code": VULNERABLE_CODE,
            "language": "python",
            "scanners": ["bandit"],
            "include_explanations": True,
        },
    )

    assert response.status_code == 200

    data = response.json()

    assert data["status"] == "success"
    assert data["total_findings"] > 0
    assert data["scanners_used"] == ["bandit"]
    assert data["scanner_errors"] == {}

    finding = next(
        (
            f for f in data["findings"]
            if f["rule_id"] == "B307"
        ),
        None,
    )

    assert finding is not None
    assert finding["severity"] == "MEDIUM"
    assert finding["explanation"]
    assert finding["fix_suggestion"]
    assert finding["severity_rationale"]
    assert finding["references"]

    assert finding["explanation_source"] == "llm", (
        "Expected real LLM inference, but received fallback guidance"
    )


def test_real_llm_explain_endpoint(client):
    """Verify real inference through the standalone explanation endpoint."""

    scan_response = client.post(
        "/scan",
        json={
            "code": VULNERABLE_CODE,
            "language": "python",
            "scanners": ["bandit"],
            "include_explanations": False,
        },
    )

    assert scan_response.status_code == 200

    findings = scan_response.json()["findings"]

    assert findings

    response = client.post(
        "/explain",
        json={
            "finding": findings[0],
            "code_context": VULNERABLE_CODE,
        },
    )

    assert response.status_code == 200

    data = response.json()

    assert data["finding_id"]
    assert data["explanation"]
    assert data["remediation"]
    assert data["severity_rationale"]
    assert data["references"]
    assert data["explanation_source"] == "llm"