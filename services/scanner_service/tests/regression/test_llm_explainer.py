import json

import pytest

from app.scanners.bandit_scanner import BanditScanner
from app.scanners.llm_explainer import LLMExplainer


VULNERABLE_CODE = """
def calculate(expr):
    return eval(expr)
"""

VALID_LLM_RESPONSE = {
    "explanation": "The eval function can execute arbitrary code.",
    "remediation": "Use ast.literal_eval for Python literals.",
    "severity_rationale": "Bandit classified this issue as medium severity.",
}


@pytest.fixture
def explainer():
    """Create an explainer without making an inference request."""
    return LLMExplainer()


@pytest.fixture
def security_finding():
    """Generate a real security finding using Bandit."""
    scanner = BanditScanner()
    findings = scanner.scan_code(VULNERABLE_CODE)

    finding = next(
        (f for f in findings if f.rule_id == "B307"),
        None,
    )

    assert finding is not None

    return finding


# ===== JSON response validation =====


def test_parse_valid_llm_response(explainer):
    """Valid structured model output must be parsed correctly."""
    response = json.dumps(VALID_LLM_RESPONSE)

    parsed = explainer._parse_llm_response(response)

    assert parsed == VALID_LLM_RESPONSE


@pytest.mark.parametrize(
    "response",
    [
        "",
        "This is not JSON",
        "{}",
        "[]",
        "null",
        '{"explanation": "Missing fields"}',
        '{"explanation": 123, "remediation": "Fix", '
        '"severity_rationale": "Medium"}',
        '{"explanation": "", "remediation": "Fix", '
        '"severity_rationale": "Medium"}',
        '{"explanation": "   ", "remediation": "Fix", '
        '"severity_rationale": "Medium"}',
        '{"explanation": "Issue", "remediation": "", '
        '"severity_rationale": "Medium"}',
        '{"explanation": "Issue", "remediation": "Fix", '
        '"severity_rationale": ""}',
    ],
)
def test_reject_invalid_llm_response(explainer, response):
    """Malformed or incomplete model output must be rejected."""
    with pytest.raises(ValueError):
        explainer._parse_llm_response(response)


# ===== Security references =====


def test_cwe_reference_generation(explainer, security_finding):
    """CWE references must correspond to scanner metadata."""
    references = explainer._build_references(security_finding)

    cwe_number = security_finding.cwe_id.removeprefix("CWE-")

    expected_url = (
        f"https://cwe.mitre.org/data/definitions/{cwe_number}.html"
    )

    assert expected_url in references

    assert (
        "https://owasp.org/www-project-top-ten/"
        in references
    )


def test_references_without_cwe(explainer, security_finding):
    """Missing CWE metadata must not generate invalid references."""
    finding = security_finding.model_copy(
        update={"cwe_id": None}
    )

    references = explainer._build_references(finding)

    assert (
        "https://owasp.org/www-project-top-ten/"
        in references
    )

    assert not any(
        "cwe.mitre.org" in reference
        for reference in references
    )


# ===== Fallback explanation =====


def test_fallback_explanation(explainer, security_finding):
    """Fallback guidance must contain all required fields."""
    result = explainer._fallback_explanation(security_finding)

    assert result.explanation
    assert result.remediation
    assert result.severity_rationale
    assert result.references
    assert result.finding_id
    assert result.explanation_source == "fallback"


# ===== LLM failure recovery =====


def test_ollama_connection_failure(
    explainer,
    security_finding,
    monkeypatch,
):
    """An unavailable Ollama server must trigger fallback guidance."""

    def connection_failure(*args, **kwargs):
        raise ConnectionError("Ollama is unavailable")

    monkeypatch.setattr(
        type(explainer.llm),
        "invoke",
        connection_failure,
    )

    result = explainer.explain_finding(
        security_finding,
        VULNERABLE_CODE,
    )

    assert result.explanation_source == "fallback"
    assert result.explanation
    assert result.remediation
    assert result.severity_rationale
    assert result.references


def test_invalid_model_output_triggers_fallback(
    explainer,
    security_finding,
    monkeypatch,
):
    """Invalid model output must not break explanation generation."""

    from langchain_core.messages import AIMessage

    def invalid_response(*args, **kwargs):
        return AIMessage(content="Invalid JSON response")

    monkeypatch.setattr(
        type(explainer.llm),
        "invoke",
        invalid_response,
    )

    result = explainer.explain_finding(
        security_finding,
        VULNERABLE_CODE,
    )

    assert result.explanation_source == "fallback"
    assert result.explanation
    assert result.remediation


def test_valid_model_output(
    explainer,
    security_finding,
    monkeypatch,
):
    """Valid model output must populate the explanation response."""

    from langchain_core.messages import AIMessage

    def valid_response(*args, **kwargs):
        return AIMessage(
            content=json.dumps(VALID_LLM_RESPONSE)
        )

    monkeypatch.setattr(
        type(explainer.llm),
        "invoke",
        valid_response,
    )

    result = explainer.explain_finding(
        security_finding,
        VULNERABLE_CODE,
    )

    assert result.explanation_source == "llm"

    assert result.explanation == (
        VALID_LLM_RESPONSE["explanation"]
    )

    assert result.remediation == (
        VALID_LLM_RESPONSE["remediation"]
    )

    assert result.severity_rationale == (
        VALID_LLM_RESPONSE["severity_rationale"]
    )

    assert result.references

    # The explanation must not change the scanner's severity.
    assert security_finding.severity.value == "MEDIUM"


# ===== Batch explanation =====


@pytest.mark.asyncio
async def test_batch_explanation_preserves_findings(
    explainer,
    security_finding,
    monkeypatch,
):
    """Batch processing must return one explanation per finding."""

    from langchain_core.messages import AIMessage

    def valid_response(*args, **kwargs):
        return AIMessage(
            content=json.dumps(VALID_LLM_RESPONSE)
        )

    monkeypatch.setattr(
        type(explainer.llm),
        "invoke",
        valid_response,
    )

    findings = [
        security_finding,
        security_finding.model_copy(
            update={"line": security_finding.line + 1}
        ),
    ]

    results = await explainer.explain_findings_batch(
        findings,
        VULNERABLE_CODE,
    )

    assert len(results) == len(findings)

    assert all(
        result.explanation_source == "llm"
        for result in results
    )

    assert results[0].finding_id != results[1].finding_id