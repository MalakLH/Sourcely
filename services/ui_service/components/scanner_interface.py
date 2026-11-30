"""Scanner interface component for code security analysis."""

import asyncio
import time

import httpx
import streamlit as st
from streamlit_ace import st_ace

from utils.api_client import SourcelyAPIClient


def render_scanner_interface(api_client: SourcelyAPIClient):
    """
    Render the code scanner interface.

    Args:
        api_client: API client for backend communication
    """
    st.header("🔍 Code Security Scanner")

    st.markdown(
        """
        Paste your code below to scan for security vulnerabilities using Bandit (Python)
        and Semgrep (multi-language). Get detailed explanations and remediation advice.
        """
    )

    # Two columns: editor and settings
    col1, col2 = st.columns([3, 1])

    with col2:
        st.subheader("⚙️ Settings")

        # Language selection
        language = st.selectbox(
            "Language",
            ["python", "javascript", "typescript", "java", "go", "ruby"],
            index=0,
        )

        # Scanner selection
        available_scanners = (
            ["bandit", "semgrep"]
            if language == "python"
            else ["semgrep"]
        )
        selected_scanners = st.multiselect(
            "Scanners",
            available_scanners,
            default=available_scanners,
            key=f"scanner_selection_{language}",
        )

        # Include explanations
        include_explanations = st.checkbox("Generate LLM Explanations", value=True, help=(
        "Generate detailed AI explanations and remediation advice. "
        "This may significantly increase scan duration."
        ),
    )

        # Scan button
        scan_button = st.button(
            "🔍 Run Vulnerability Scan", type="primary", use_container_width=True, disabled=not selected_scanners,
        )

    with col1:
        # Code editor
        st.subheader("📝 Code Editor")

        # Sample code based on language
        sample_code = {
            "python": """import os

# Security Issues:
password = "hardcoded_secret_123"  # Hardcoded password
api_key = "sk-1234567890abcdef"    # Hardcoded API key

def get_user(user_id):
    # SQL Injection vulnerability
    query = "SELECT * FROM users WHERE id = '" + user_id + "'"
    return execute_query(query)

def calculate(expression):
    # Use of eval
    return eval(expression)
""",
            "javascript": """// Security Issues:
const password = "admin123";  // Hardcoded password

function getUserData(userId) {
    // SQL Injection
    const query = "SELECT * FROM users WHERE id = '" + userId + "'";
    return db.query(query);
}

// XSS vulnerability
function displayMessage(msg) {
    document.getElementById("output").innerHTML = msg;
}
""",
        }

        # Initialize session state for code
        if "code_content" not in st.session_state:
            st.session_state.code_content = sample_code.get(
                language, "# Enter your code here"
            )

        # Code editor with syntax highlighting
        code_content = st_ace(
            value=st.session_state.code_content,
            language=language,
            theme="monokai",
            height=300,
            key="code_editor",
        )

        st.session_state.code_content = code_content

    # Scan results section
    if scan_button and code_content.strip():
        st.divider()
        st.subheader("📊 Scan Results")

        with st.spinner("Scanning code for vulnerabilities..."):
            try:
                # Run scan
                request_start = time.monotonic()
                scan_result = asyncio.run(
                    api_client.scan_code(
                        code=code_content,
                        language=language,
                        scanners=selected_scanners,
                        include_explanations=include_explanations,
                    )
                )
                request_duration = time.monotonic() - request_start

                # Display scanner execution status
                scan_status = scan_result.get("status", "error")
                scanner_errors = scan_result.get("scanner_errors", {})
                scanners_skipped = scan_result.get("scanners_skipped", {})

                if scan_status == "error":
                    st.error("Scan failed. No scanner completed successfully.")

                elif scan_status == "partial_success":
                    st.warning(
                    "Scan incomplete. Some scanners failed. "
                    "The results may not cover all vulnerabilities."
                    )

                for scanner, reason in scanner_errors.items():
                    st.error(f"{scanner.capitalize()}: {reason}")

                for scanner, reason in scanners_skipped.items():
                    st.info(f"{scanner.capitalize()} skipped: {reason}")

                # Display summary
                col1, col2, col3, col4 = st.columns(4)

                with col1:
                    st.metric("Total Findings", scan_result.get("total_findings", 0))

                with col2:
                    findings_by_severity = scan_result.get("findings_by_severity", {})
                    critical_high = findings_by_severity.get(
                        "CRITICAL", 0
                    ) + findings_by_severity.get("HIGH", 0)
                    st.metric("Critical + High", critical_high)

                with col3:
                    medium = findings_by_severity.get("MEDIUM", 0)
                    st.metric("Medium", medium)

                with col4:
                    low = findings_by_severity.get("LOW", 0)
                    st.metric("Low", low)

                # Display findings
                findings = scan_result.get("findings", [])

                if not findings:
                    if scan_status == "success":
                        st.success(
                            "No security issues detected by the completed scanners."
                        )

                    elif scan_status == "partial_success":
                        st.warning(
                            "No issues detected by the completed scanners, "
                            "but the analysis is incomplete."
                        )

                    else:
                        st.info("No reliable scan results are available.")

                else:
                    # Group findings by severity
                    severity_order = ["CRITICAL", "HIGH", "MEDIUM", "LOW"]
                    findings_by_sev = {}

                    for finding in findings:
                        sev = finding.get("severity", "UNKNOWN")
                        if sev not in findings_by_sev:
                            findings_by_sev[sev] = []
                        findings_by_sev[sev].append(finding)

                    # Display findings by severity
                    for severity in severity_order:
                        if severity not in findings_by_sev:
                            continue

                        sev_findings = findings_by_sev[severity]

                        # Severity header with color
                        severity_colors = {
                            "CRITICAL": "🔴",
                            "HIGH": "🟠",
                            "MEDIUM": "🟡",
                            "LOW": "🟢",
                        }
                        emoji = severity_colors.get(severity, "⚪")

                        st.markdown(
                            f"### {emoji} {severity} ({len(sev_findings)} findings)"
                        )

                        # Display each finding
                        for idx, finding in enumerate(sev_findings, 1):
                            with st.expander(
                                f"{idx}. {finding.get('rule_id', 'Unknown')} - Line {finding.get('line', '?')}"
                            ):
                                # Basic info
                                st.markdown(
                                    f"**Description:** {finding.get('description', 'N/A')}"
                                )
                                st.markdown(
                                    f"**Scanner:** {finding.get('scanner', 'N/A')}"
                                )
                                st.markdown(f"**File:** `{finding.get('file', 'N/A')}`")
                                st.markdown(f"**Line:** {finding.get('line', 'N/A')}")

                                if finding.get("cwe_id"):
                                    st.markdown(f"**CWE:** {finding['cwe_id']}")

                                if finding.get("confidence"):
                                    st.markdown(
                                        f"**Confidence:** {finding['confidence']}"
                                    )

                                # Code snippet
                                if finding.get("code_snippet"):
                                    st.markdown("**Code:**")
                                    st.code(finding["code_snippet"], language=language)

                                
                                # Security explanation
                                if finding.get("explanation"):
                                    st.divider()

                                    explanation_source = finding.get("explanation_source")

                                    if explanation_source == "llm":
                                        st.markdown("**🤖 AI-Generated Explanation**")

                                    elif explanation_source == "fallback":
                                        st.markdown("**🛡️ Scanner-Based Explanation**")
                                        st.warning(
                                            "AI explanation unavailable. "
                                            "Displaying scanner-based guidance instead."
                                        )

                                    else:
                                        st.markdown("**Security Explanation**")

                                    st.info(finding["explanation"])

                                elif include_explanations:
                                    st.caption("No explanation is available for this finding.")

                                # Remediation advice
                                if finding.get("fix_suggestion"):
                                    st.markdown("**💡 Recommended Remediation**")
                                    st.markdown(finding["fix_suggestion"])

                                # Severity rationale
                                if finding.get("severity_rationale"):
                                    st.markdown("**Severity Rationale**")
                                    st.write(finding["severity_rationale"])

                                # Security references
                                if finding.get("references"):
                                    st.markdown("**📚 Security References**")

                                    for reference in finding["references"]:
                                        st.write(reference)

                # Display scan metadata
                st.divider()
                col1, col2 = st.columns(2)
                with col1:
                    st.caption(
                        f"Scanners used: {', '.join(scan_result.get('scanners_used', []))}"
                    )
                with col2:
                    duration = scan_result.get("scan_duration_seconds", 0)
                    st.caption(f"Scan analysis: {duration:.2f}s")
                    st.caption(f"Total request: {request_duration:.2f}s")

            except (httpx.HTTPError, ValueError) as e:
                st.error(f"❌ Scan failed: {e!s}")
                st.exception(e)

    elif scan_button:
        st.warning("⚠️ Please enter some code to scan.")
