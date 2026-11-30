import json
import logging
import subprocess
import tempfile
from pathlib import Path

from app.core.config import settings
from app.models.schemas import ScanFinding, SeverityLevel
from app.scanners.exceptions import ScannerExecutionError

logger = logging.getLogger(__name__)


class BanditScanner:
    """
    Wrapper for Bandit security scanner.

    Executes bandit CLI and parses JSON output into unified ScanFinding schema.
    """

    def __init__(self):
        self.scanner_name = "bandit"

    def _map_severity(self, bandit_severity: str) -> SeverityLevel:
        """Map Bandit severity levels to unified severity."""
        severity_map = {
            "LOW": SeverityLevel.LOW,
            "MEDIUM": SeverityLevel.MEDIUM,
            "HIGH": SeverityLevel.HIGH,
        }
        return severity_map.get(bandit_severity.upper(), SeverityLevel.MEDIUM)

    def scan_code(self, code: str, language: str = "python") -> list[ScanFinding]:
        """
        Scan code content using Bandit.

        Args:
            code: Python code content to scan
            language: Programming language (must be python for Bandit)

        Returns:
            List of ScanFinding objects
        """
        if language and language.lower() != "python":
            raise ScannerExecutionError(
                self.scanner_name,
                f"Bandit does not support language: {language}",
            )

        # Write code to temporary file
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".py", delete=False, encoding="utf-8"
        ) as temp_file:
            temp_file.write(code)
            temp_path = Path(temp_file.name)

        try:
            return self.scan_file(str(temp_path))
        finally:
            # Clean up temporary file
            temp_path.unlink(missing_ok=True)

    def scan_file(self, file_path: str) -> list[ScanFinding]:
        """Scan a Python file or directory using Bandit."""
        path = Path(file_path)

        if not path.exists():
            raise ScannerExecutionError(
                self.scanner_name,
                "Scan target does not exist",
            )

        cmd = ["bandit"]

        if path.is_dir():
            cmd.append("-r")

        cmd.extend(["-f", "json", str(path)])

        try:
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=settings.scan_timeout_seconds,
            )

        except subprocess.TimeoutExpired as e:
            raise ScannerExecutionError(
                self.scanner_name,
                f"Scan timed out after {settings.scan_timeout_seconds}s",
            ) from e

        except FileNotFoundError as e:
            raise ScannerExecutionError(
                self.scanner_name,
                "Bandit executable not found",
            ) from e

        except OSError as e:
            raise ScannerExecutionError(
                self.scanner_name,
                "Unable to execute Bandit",
            ) from e

        if result.returncode not in (0, 1):
            logger.error("Bandit execution failed: %s", result.stderr)

            raise ScannerExecutionError(
                self.scanner_name,
                f"Bandit exited with code {result.returncode}",
            )

        if not result.stdout.strip():
            raise ScannerExecutionError(
                self.scanner_name,
                "Bandit returned no output",
            )

        return self._parse_bandit_output(result.stdout, file_path)

    def _parse_bandit_output(self, output: str, scanned_path: str) -> list[ScanFinding]:
        """
        Parse Bandit JSON output into ScanFinding objects.

        Args:
            output: JSON output from Bandit
            scanned_path: Path that was scanned

        Returns:
            List of ScanFinding objects
        """
        try:
            data = json.loads(output)
        except json.JSONDecodeError as e:
            raise ScannerExecutionError(
                self.scanner_name,
                "Bandit returned invalid JSON",
            ) from e

        if not isinstance(data, dict) or not isinstance(data.get("results"), list):
            raise ScannerExecutionError(
                self.scanner_name,
                "Bandit returned an invalid response structure",
            )

        if data.get("errors"):
            logger.error("Bandit analysis errors: %s", data["errors"])

            raise ScannerExecutionError(
                self.scanner_name,
                "Bandit could not analyze all requested files",
            )

        findings = []
        results = data.get("results", [])

        for result in results:
            # Extract code snippet
            code_snippet = result.get("code", "")
            if isinstance(code_snippet, str):
                code_snippet = code_snippet.strip()

            # Map CWE if available
            cwe_id = None
            if "issue_cwe" in result and result["issue_cwe"]:
                cwe_data = result["issue_cwe"]
                if isinstance(cwe_data, dict):
                    cwe_id = f"CWE-{cwe_data.get('id', '')}"
                elif isinstance(cwe_data, (int, str)):
                    cwe_id = f"CWE-{cwe_data}"

            finding = ScanFinding(
                file=result.get("filename", scanned_path),
                line=result.get("line_number", 0),
                column=result.get("col_offset"),
                rule_id=result.get("test_id", "unknown"),
                severity=self._map_severity(result.get("issue_severity", "MEDIUM")),
                description=result.get("issue_text", "No description available"),
                scanner=self.scanner_name,
                code_snippet=code_snippet,
                cwe_id=cwe_id,
                confidence=result.get("issue_confidence"),
            )
            findings.append(finding)

        return findings
