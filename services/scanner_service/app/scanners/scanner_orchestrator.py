import logging
import time

from app.models.schemas import ScanFinding, ScanResponse
from app.scanners.bandit_scanner import BanditScanner
from app.scanners.exceptions import ScannerExecutionError
from app.scanners.semgrep_scanner import SemgrepScanner

logger = logging.getLogger(__name__)


class ScannerOrchestrator:
    """Coordinates security scanners and aggregates their results."""

    def __init__(self):
        self.available_scanners = {
            "bandit": BanditScanner(),
            "semgrep": SemgrepScanner(),
        }

    def scan_code(
        self,
        code: str,
        scanners: list[str],
        language: str | None = None,
    ) -> ScanResponse:
        """Scan source code using the requested scanners."""
        return self._run_scanners(
            target=code,
            scanners=scanners,
            language=language or "python",
            is_file=False,
        )

    def scan_file(
        self,
        file_path: str,
        scanners: list[str],
        language: str | None = None,
    ) -> ScanResponse:
        """Scan a file or directory using the requested scanners."""
        return self._run_scanners(
            target=file_path,
            scanners=scanners,
            language=language,
            is_file=True,
        )

    def _run_scanners(
        self,
        target: str,
        scanners: list[str],
        language: str | None,
        is_file: bool,
    ) -> ScanResponse:
        """Execute scanners and track successful, failed and skipped scans."""
        start_time = time.monotonic()

        all_findings: list[ScanFinding] = []
        scanners_used: list[str] = []
        scanner_errors: dict[str, str] = {}
        scanners_skipped: dict[str, str] = {}

        requested_scanners = list(
            dict.fromkeys(name.lower().strip() for name in scanners)
        )

        for scanner_name in requested_scanners:
            scanner = self.available_scanners.get(scanner_name)

            if scanner is None:
                scanner_errors[scanner_name] = "Unknown scanner"
                continue

            if (
                scanner_name == "bandit"
                and language
                and language.lower() != "python"
            ):
                scanners_skipped[scanner_name] = (
                    "Bandit only supports Python"
                )
                continue

            try:
                logger.info("Running %s scanner", scanner_name)

                if is_file:
                    findings = scanner.scan_file(target)
                else:
                    findings = scanner.scan_code(
                        target,
                        language or "python",
                    )

                all_findings.extend(findings)
                scanners_used.append(scanner_name)

                logger.info(
                    "%s found %d issues",
                    scanner_name,
                    len(findings),
                )

            except ScannerExecutionError as e:
                scanner_errors[scanner_name] = str(e)

                logger.error(
                    "%s scan failed: %s",
                    scanner_name,
                    e,
                )

            except (OSError, ValueError) as e:
                scanner_errors[scanner_name] = (
                    "Unexpected scanner processing error"
                )

                logger.exception(
                    "Unexpected error running %s: %s",
                    scanner_name,
                    e,
                )

        if not scanners_used:
            status = "error"
        elif scanner_errors:
            status = "partial_success"
        else:
            status = "success"

        return ScanResponse(
            status=status,
            findings=all_findings,
            total_findings=len(all_findings),
            findings_by_severity=self._count_by_severity(
                all_findings
            ),
            scan_duration_seconds=round(
                time.monotonic() - start_time,
                2,
            ),
            scanners_used=scanners_used,
            scanner_errors=scanner_errors,
            scanners_skipped=scanners_skipped,
        )

    def _count_by_severity(
        self,
        findings: list[ScanFinding],
    ) -> dict[str, int]:
        """Count findings by severity level."""
        counts = {
            "LOW": 0,
            "MEDIUM": 0,
            "HIGH": 0,
            "CRITICAL": 0,
        }

        for finding in findings:
            severity = finding.severity.value
            counts[severity] = counts.get(severity, 0) + 1

        return counts