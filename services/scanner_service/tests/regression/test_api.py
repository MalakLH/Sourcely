import json

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage

from app.main import app
from app.scanners.exceptions import ScannerExecutionError
from app.scanners.llm_explainer import LLMExplainer
from app.scanners.semgrep_scanner import SemgrepScanner


VULNERABLE_CODE = """
def calculate(expr):
    return eval(expr)
"""

SAFE_CODE = """
def add(a, b):
    return a + b
"""

VALID_LLM_RESPONSE = {
    "explanation": "The eval function can execute arbitrary code.",
    "remediation": "Use ast.literal_eval for Python literals.",
    "severity_rationale": "Bandit classified this issue as medium severity.",
}


@pytest.fixture
def client():
    """Create a client for testing the real FastAPI application."""
    with TestClient(app) as test_client:
        yield test_client


# ===== Health endpoint =====


def test_health(client):
    """The scanner service must expose a working health endpoint."""
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json()["status"] == "healthy"


# ===== API security validation =====


@pytest.mark.parametrize(
    "file_path",
    [
        "/etc/passwd",
        "../../.env",
        "C:/Windows/System32/config/SAM",
    ],
)
def test_reject_server_file_scanning(client, file_path):
    """Clients must not be allowed to scan arbitrary server files."""
    response = client.post(
        "/scan",
        json={
            "file_path": file_path,
            "language": "python",
            "scanners": ["bandit"],
            "include_explanations": False,
        },
    )

    assert response.status_code == 400
    assert "file scanning" in response.json()["detail"].lower()


def test_reject_file_path_even_with_code(client):
    """Providing source code must not bypass file-path restrictions."""
    response = client.post(
        "/scan",
        json={
            "file_path": "/etc/passwd",
            "code": SAFE_CODE,
            "language": "python",
            "scanners": ["bandit"],
            "include_explanations": False,
        },
    )

    assert response.status_code == 400


@pytest.mark.parametrize("code", [None, "", "   ", "\n\t"])
def test_reject_empty_code(client, code):
    """Missing or whitespace-only source code must be rejected."""
    response = client.post(
        "/scan",
        json={
            "code": code,
            "language": "python",
            "scanners": ["bandit"],
            "include_explanations": False,
        },
    )

    assert response.status_code == 400
    assert "code" in response.json()["detail"].lower()


# ===== Real scanner API tests =====


def test_scan_vulnerable_code(client):
    """The API must return real Bandit findings."""
    response = client.post(
        "/scan",
        json={
            "code": VULNERABLE_CODE,
            "language": "python",
            "scanners": ["bandit"],
            "include_explanations": False,
        },
    )

    assert response.status_code == 200

    data = response.json()

    assert data["status"] == "success"
    assert data["total_findings"] > 0
    assert data["scanners_used"] == ["bandit"]
    assert data["scanner_errors"] == {}

    assert any(
        finding["rule_id"] == "B307"
        for finding in data["findings"]
    )


def test_scan_safe_code(client):
    """Known safe code must produce a successful clean scan."""
    response = client.post(
        "/scan",
        json={
            "code": SAFE_CODE,
            "language": "python",
            "scanners": ["bandit"],
            "include_explanations": False,
        },
    )

    assert response.status_code == 200

    data = response.json()

    assert data["status"] == "success"
    assert data["findings"] == []
    assert data["total_findings"] == 0
    assert data["scanner_errors"] == {}


def test_partial_success_returned_by_api(client, monkeypatch):
    """Partial scanner failures must be visible to API consumers."""

    def fail_semgrep(*args, **kwargs):
        raise ScannerExecutionError(
            "semgrep",
            "Simulated Semgrep failure",
        )

    monkeypatch.setattr(
        SemgrepScanner,
        "scan_code",
        fail_semgrep,
    )

    response = client.post(
        "/scan",
        json={
            "code": VULNERABLE_CODE,
            "language": "python",
            "scanners": ["bandit", "semgrep"],
            "include_explanations": False,
        },
    )

    assert response.status_code == 200

    data = response.json()

    assert data["status"] == "partial_success"
    assert data["total_findings"] > 0
    assert data["scanners_used"] == ["bandit"]
    assert "semgrep" in data["scanner_errors"]


# ===== Explanation delivery =====


def test_scan_attaches_llm_explanations(client, monkeypatch):
    """Generated explanations must be included in the API response."""

    def valid_response(*args, **kwargs):
        return AIMessage(
            content=json.dumps(VALID_LLM_RESPONSE)
        )

    monkeypatch.setattr(
        type(LLMExplainer().llm),
        "invoke",
        valid_response,
    )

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

    for finding in data["findings"]:
        assert finding["explanation"] == (
            VALID_LLM_RESPONSE["explanation"]
        )

        assert finding["fix_suggestion"] == (
            VALID_LLM_RESPONSE["remediation"]
        )

        assert finding["severity_rationale"] == (
            VALID_LLM_RESPONSE["severity_rationale"]
        )

        assert finding["references"]
        assert finding["explanation_source"] == "llm"
        assert finding["severity"] == "MEDIUM"


def test_scan_attaches_fallback_explanations(client, monkeypatch):
    """Ollama failure must not discard scanner findings."""

    def connection_failure(*args, **kwargs):
        raise ConnectionError("Ollama unavailable")

    monkeypatch.setattr(
        type(LLMExplainer().llm),
        "invoke",
        connection_failure,
    )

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

    for finding in data["findings"]:
        assert finding["explanation"]
        assert finding["fix_suggestion"]
        assert finding["severity_rationale"]
        assert finding["references"]
        assert finding["explanation_source"] == "fallback"


def test_scan_without_explanations_does_not_call_llm(
    client,
    monkeypatch,
):
    """Disabling explanations must prevent unnecessary inference."""

    calls = []

    def unexpected_inference(*args, **kwargs):
        calls.append(True)
        raise RuntimeError("LLM should not be called")

    monkeypatch.setattr(
        type(LLMExplainer().llm),
        "invoke",
        unexpected_inference,
    )

    response = client.post(
        "/scan",
        json={
            "code": VULNERABLE_CODE,
            "language": "python",
            "scanners": ["bandit"],
            "include_explanations": False,
        },
    )

    assert response.status_code == 200

    data = response.json()

    assert data["status"] == "success"
    assert data["total_findings"] > 0
    assert calls == []

    for finding in data["findings"]:
        assert finding["explanation"] is None
        assert finding["explanation_source"] is None


def test_explain_endpoint(client, monkeypatch):
    """The standalone explanation endpoint must return structured advice."""

    def valid_response(*args, **kwargs):
        return AIMessage(
            content=json.dumps(VALID_LLM_RESPONSE)
        )

    monkeypatch.setattr(
        type(LLMExplainer().llm),
        "invoke",
        valid_response,
    )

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

    assert data["explanation"] == VALID_LLM_RESPONSE["explanation"]
    assert data["remediation"] == VALID_LLM_RESPONSE["remediation"]
    assert data["severity_rationale"] == (
        VALID_LLM_RESPONSE["severity_rationale"]
    )
    assert data["references"]
    assert data["finding_id"]
    assert data["explanation_source"] == "llm"