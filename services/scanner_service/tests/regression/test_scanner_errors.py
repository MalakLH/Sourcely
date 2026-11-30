import subprocess

import pytest

from app.scanners.bandit_scanner import BanditScanner
from app.scanners.exceptions import ScannerExecutionError
from app.scanners.scanner_orchestrator import ScannerOrchestrator
from app.scanners.semgrep_scanner import SemgrepScanner


VULNERABLE_CODE = """
def calculate(expr):
    return eval(expr)
"""

SAFE_CODE = """
def add(a, b):
    return a + b
"""


# ===== Scanner execution failures =====


@pytest.mark.parametrize(
    "scanner_class",
    [BanditScanner, SemgrepScanner],
)
def test_missing_scanner_executable(scanner_class, monkeypatch):
    """A missing executable must not produce an empty successful scan."""

    def missing_executable(*args, **kwargs):
        raise FileNotFoundError("Scanner executable not found")

    monkeypatch.setattr(subprocess, "run", missing_executable)

    scanner = scanner_class()

    with pytest.raises(ScannerExecutionError):
        scanner.scan_code(VULNERABLE_CODE)


@pytest.mark.parametrize(
    "scanner_class",
    [BanditScanner, SemgrepScanner],
)
def test_scanner_timeout(scanner_class, monkeypatch):
    """A timed-out scanner must report an execution failure."""

    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired(
            cmd="scanner",
            timeout=60,
        )

    monkeypatch.setattr(subprocess, "run", timeout)

    scanner = scanner_class()

    with pytest.raises(ScannerExecutionError):
        scanner.scan_code(VULNERABLE_CODE)


@pytest.mark.parametrize(
    "scanner_class",
    [BanditScanner, SemgrepScanner],
)
@pytest.mark.parametrize(
    "output",
    ["", "invalid JSON", "[]"],
)
def test_invalid_scanner_output(
    scanner_class,
    output,
    monkeypatch,
):
    """Invalid scanner output must not be interpreted as clean code."""

    def invalid_output(*args, **kwargs):
        return subprocess.CompletedProcess(
            args=["scanner"],
            returncode=0,
            stdout=output,
            stderr="",
        )

    monkeypatch.setattr(subprocess, "run", invalid_output)

    scanner = scanner_class()

    with pytest.raises(ScannerExecutionError):
        scanner.scan_code(VULNERABLE_CODE)


# ===== Orchestrator failure handling =====


def test_partial_success_preserves_real_findings(monkeypatch):
    """A Semgrep failure must not discard valid Bandit findings."""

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

    orchestrator = ScannerOrchestrator()

    response = orchestrator.scan_code(
        code=VULNERABLE_CODE,
        scanners=["bandit", "semgrep"],
        language="python",
    )

    assert response.status == "partial_success"
    assert response.scanners_used == ["bandit"]
    assert "semgrep" in response.scanner_errors
    assert response.total_findings > 0

    assert all(
        finding.scanner == "bandit"
        for finding in response.findings
    )

    assert any(
        finding.rule_id == "B307"
        for finding in response.findings
    )


def test_all_scanners_fail(monkeypatch):
    """Failure of every scanner must produce an error status."""

    def fail_bandit(*args, **kwargs):
        raise ScannerExecutionError(
            "bandit",
            "Simulated Bandit failure",
        )

    def fail_semgrep(*args, **kwargs):
        raise ScannerExecutionError(
            "semgrep",
            "Simulated Semgrep failure",
        )

    monkeypatch.setattr(
        BanditScanner,
        "scan_code",
        fail_bandit,
    )

    monkeypatch.setattr(
        SemgrepScanner,
        "scan_code",
        fail_semgrep,
    )

    orchestrator = ScannerOrchestrator()

    response = orchestrator.scan_code(
        code=VULNERABLE_CODE,
        scanners=["bandit", "semgrep"],
        language="python",
    )

    assert response.status == "error"
    assert response.scanners_used == []
    assert response.findings == []
    assert response.total_findings == 0

    assert set(response.scanner_errors) == {
        "bandit",
        "semgrep",
    }


def test_unknown_scanner():
    """Unknown scanners must be reported as errors."""

    orchestrator = ScannerOrchestrator()

    response = orchestrator.scan_code(
        code=SAFE_CODE,
        scanners=["unknown-scanner"],
        language="python",
    )

    assert response.status == "error"
    assert response.scanners_used == []
    assert "unknown-scanner" in response.scanner_errors


def test_bandit_skipped_for_javascript():
    """Bandit must not attempt to scan unsupported languages."""

    orchestrator = ScannerOrchestrator()

    response = orchestrator.scan_code(
        code="const value = 42;",
        scanners=["bandit"],
        language="javascript",
    )

    assert response.status == "error"
    assert response.scanners_used == []
    assert "bandit" in response.scanners_skipped
    assert response.scanner_errors == {}


def test_empty_scanner_selection():
    """A request with no scanners must not report success."""

    orchestrator = ScannerOrchestrator()

    response = orchestrator.scan_code(
        code=SAFE_CODE,
        scanners=[],
        language="python",
    )

    assert response.status == "error"
    assert response.scanners_used == []
    assert response.total_findings == 0


def test_successful_clean_scan():
    """A genuine clean scan must remain distinguishable from failure."""

    orchestrator = ScannerOrchestrator()

    response = orchestrator.scan_code(
        code=SAFE_CODE,
        scanners=["bandit"],
        language="python",
    )

    assert response.status == "success"
    assert response.scanners_used == ["bandit"]
    assert response.findings == []
    assert response.total_findings == 0
    assert response.scanner_errors == {}
    assert response.scanners_skipped == {}


def test_duplicate_scanner_selection():
    """Duplicate scanner names must not duplicate findings."""

    orchestrator = ScannerOrchestrator()

    single = orchestrator.scan_code(
        code=VULNERABLE_CODE,
        scanners=["bandit"],
        language="python",
    )

    duplicate = orchestrator.scan_code(
        code=VULNERABLE_CODE,
        scanners=["bandit", "bandit"],
        language="python",
    )

    assert single.status == "success"
    assert duplicate.status == "success"
    assert single.total_findings > 0
    assert duplicate.scanners_used == ["bandit"]
    assert duplicate.total_findings == single.total_findings