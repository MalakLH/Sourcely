#!/usr/bin/env python3

"""Sourcely integration verification for Docker Compose and Kubernetes."""

import argparse
import json
import subprocess
import sys
import time
import urllib.error
import urllib.request

SERVICES = {
    "agent-service": (8000, "/health"),
    "sandbox-service": (8001, "/health"),
    "docs-service": (8002, "/health"),
    "webguide-service": (8003, "/health"),
    "scanner-service": (8004, "/health"),
    "searxng": (8080, "/"),
    "ui-service": (8501, "/_stcore/health"),
}

RESULTS = {}


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def kubectl(*args):
    result = subprocess.run(
        ["k3s", "kubectl", *args],
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    )
    return result.stdout.strip()


def request(url, payload=None, timeout=30):
    body = None
    headers = {}

    if payload is not None:
        body = json.dumps(payload).encode()
        headers["Content-Type"] = "application/json"

    req = urllib.request.Request(
        url,
        data=body,
        headers=headers,
        method="POST" if body is not None else "GET",
    )

    with urllib.request.urlopen(req, timeout=timeout) as response:
        return response.status, response.read()


def request_json(url, payload=None, timeout=30):
    status, body = request(url, payload, timeout)

    require(status == 200, f"Unexpected HTTP status: {status}")

    return json.loads(body)


def run_test(name, function):
    start = time.monotonic()

    try:
        details = function()
        duration = time.monotonic() - start

        RESULTS[name] = True

        print(f"[PASS] {name} ({duration:.2f}s)")

        if details:
            print(f"       {details}")

    except Exception as error:
        RESULTS[name] = False
        print(f"[FAIL] {name}: {error}")


def discover_services(backend):
    if backend == "compose":
        return {
            name: f"http://127.0.0.1:{port}" for name, (port, _) in SERVICES.items()
        }

    data = json.loads(kubectl("get", "services", "-n", "sourcely", "-o", "json"))

    addresses = {
        item["metadata"]["name"]: item["spec"].get("clusterIP")
        for item in data["items"]
    }

    urls = {}

    for name, (port, _) in SERVICES.items():
        ip = addresses.get(name)

        require(
            ip and ip != "None",
            f"Kubernetes Service not found: {name}",
        )

        urls[name] = f"http://{ip}:{port}"

    return urls


def check_health(url):
    status, _ = request(url, timeout=15)
    require(status == 200, f"HTTP {status}")
    return "HTTP 200"


def check_gitops():
    app = json.loads(
        kubectl(
            "get",
            "application",
            "sourcely",
            "-n",
            "argocd",
            "-o",
            "json",
        )
    )

    status = app["status"]

    sync = status["sync"]["status"]
    health = status["health"]["status"]
    revision = status["sync"].get("revision", "unknown")

    require(sync == "Synced", f"Sync status: {sync}")
    require(health == "Healthy", f"Health status: {health}")

    return f"{sync}, {health}, revision={revision}"


def check_storage():
    data = json.loads(kubectl("get", "pvc", "-n", "sourcely", "-o", "json"))

    claims = {
        item["metadata"]["name"]: item["status"]["phase"] for item in data["items"]
    }

    expected = (
        "docs-data",
        "docs-model-cache",
        "sandbox-ledger",
    )

    for name in expected:
        require(
            claims.get(name) == "Bound",
            f"PVC {name} is not bound",
        )

    return "All three application PVCs are bound"


def check_docs_stats(url):
    data = request_json(f"{url}/stats")

    store = data.get("vector_store", {})

    require(store.get("exists"), "Vector store does not exist")
    require(store.get("count", 0) > 0, "Documentation corpus is empty")

    return f"{store['count']} indexed chunks"


def check_docs_retrieval(url):
    data = request_json(
        f"{url}/retrieve",
        {
            "query": "What is a Kubernetes Pod?",
            "top_k": 3,
        },
        timeout=60,
    )

    results = data.get("results", [])

    require(bool(results), "No documentation retrieved")

    require(
        all(item.get("content") and item.get("source_url") for item in results),
        "Missing document content or citation",
    )

    return f"{len(results)} results, confidence={data.get('confidence')}"


def check_web_search(url):
    data = request_json(
        f"{url}/search",
        {
            "query": "FastAPI",
            "max_results": 5,
            "sources": ["searxng", "github"],
            "include_github": True,
        },
        timeout=60,
    )

    results = data.get("results", [])

    require(bool(results), "No search results")
    require(len(results) <= 5, "Result limit exceeded")

    require(
        all(result.get("url") and result.get("title") for result in results),
        "Missing search result metadata",
    )

    return f"{len(results)} results, sources={data.get('sources_used')}"


def check_scanner(url, explanations):
    data = request_json(
        f"{url}/scan",
        {
            "code": "def calculate(expr):\n    return eval(expr)",
            "language": "python",
            "scanners": ["bandit"],
            "include_explanations": explanations,
        },
        timeout=180,
    )

    require(data.get("status") == "success", "Scan unsuccessful")
    require(data.get("total_findings", 0) > 0, "No findings detected")
    require(not data.get("scanner_errors"), "Scanner errors reported")

    finding = next(
        (item for item in data["findings"] if item.get("rule_id") == "B307"),
        None,
    )

    require(finding is not None, "Expected Bandit finding B307 missing")

    if explanations:
        require(
            finding.get("explanation_source") == "llm",
            "LLM explanation was not generated",
        )
        require(
            bool(finding.get("explanation")),
            "Empty LLM explanation",
        )
        require(
            bool(finding.get("fix_suggestion")),
            "Empty remediation suggestion",
        )

    return f"B307 detected; severity={finding.get('severity')}"


def check_agent_route(url, query, expected_tools):
    data = request_json(
        f"{url}/api/query",
        {"query": query},
        timeout=360,
    )

    require(data.get("status") == "success", "Agent request unsuccessful")

    require(
        data.get("tool_used") in expected_tools,
        f"Unexpected routing: {data.get('tool_used')}",
    )

    require(bool(data.get("answer", "").strip()), "Empty answer")
    require(bool(data.get("sources")), "No sources returned")

    return f"tool={data['tool_used']}, sources={len(data['sources'])}"


def check_sandbox_execution(url):
    data = request_json(
        f"{url}/api/query",
        {
            "query": "Execute this Python code",
            "code": "print(21 * 2)",
            "execute_code": True,
            "timeout": 5,
        },
        timeout=120,
    )

    require(data.get("tool_used") == "sandbox", "Incorrect routing")
    require(data.get("status") == "success", "Sandbox tool failed")

    metadata = data.get("metadata", {})

    require(
        metadata.get("execution_status") == "success",
        "Code execution unsuccessful",
    )

    require(metadata.get("exit_code") == 0, "Nonzero exit code")

    require(
        metadata.get("stdout", "").strip() == "42",
        "Unexpected execution output",
    )

    return "Authorized execution returned 42"


def check_execution_authorization(url):
    endpoints = [
        ("/api/query", "query"),
        ("/api/v1/chat", "message"),
    ]

    for endpoint, field in endpoints:
        payload = {
            field: "Execute this code",
            "code": "print(42)",
        }

        try:
            request(f"{url}{endpoint}", payload, timeout=30)

        except urllib.error.HTTPError as error:
            require(
                error.code == 400,
                f"{endpoint}: expected HTTP 400, got {error.code}",
            )
        else:
            raise AssertionError(f"{endpoint}: unauthorized execution was accepted")

    return "Both Agent endpoints rejected execution without authorization"


def check_ledger():
    output = kubectl(
        "exec",
        "deployment/sandbox-service",
        "-n",
        "sourcely",
        "--",
        "python",
        "-c",
        (
            "from app.ledger.storage import ExecutionLedger\n"
            "from app.ledger.integrity import verify_ledger\n"
            "ledger = ExecutionLedger('/data/execution_ledger.db')\n"
            "report = verify_ledger(ledger)\n"
            "print(report)\n"
            "raise SystemExit(0 if report.valid else 1)"
        ),
    )

    return output


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--backend",
        choices=["compose", "kubernetes"],
        default="compose",
    )

    parser.add_argument(
        "--llm-explanations",
        action="store_true",
        help="Also require real scanner LLM explanations",
    )

    args = parser.parse_args()

    print("=" * 60)
    print("Sourcely Integration Verification")
    print(f"Backend: {args.backend}")
    print("=" * 60)

    urls = discover_services(args.backend)

    print("\n1. Infrastructure")

    if args.backend == "kubernetes":
        run_test("Argo CD GitOps", check_gitops)
        run_test("Persistent storage", check_storage)

    print("\n2. Service health")

    for name, (_, path) in SERVICES.items():
        # Sandbox is internal in Docker Compose.
        if args.backend == "compose" and name == "sandbox-service":
            print("[SKIP] Direct sandbox health (internal service)")
            continue

        run_test(
            f"{name} health",
            lambda url=urls[name] + path: check_health(url),
        )

    if not all(RESULTS.values()):
        print("\nInfrastructure checks failed. Fix them before continuing.")
        return 1

    print("\n3. Functional integration")

    run_test(
        "Documentation database",
        lambda: check_docs_stats(urls["docs-service"]),
    )

    run_test(
        "Documentation retrieval",
        lambda: check_docs_retrieval(urls["docs-service"]),
    )

    run_test(
        "Web and GitHub search",
        lambda: check_web_search(urls["webguide-service"]),
    )

    run_test(
        "Security scanner",
        lambda: check_scanner(
            urls["scanner-service"],
            args.llm_explanations,
        ),
    )

    run_test(
        "Agent documentation routing",
        lambda: check_agent_route(
            urls["agent-service"],
            "What is a Kubernetes Pod?",
            {"docs", "docs+web"},
        ),
    )

    run_test(
        "Agent web routing",
        lambda: check_agent_route(
            urls["agent-service"],
            "Find FastAPI tutorials",
            {"web"},
        ),
    )

    run_test(
        "Authorized sandbox execution",
        lambda: check_sandbox_execution(urls["agent-service"]),
    )

    run_test(
        "Execution authorization",
        lambda: check_execution_authorization(urls["agent-service"]),
    )

    if args.backend == "kubernetes":
        run_test("Execution ledger integrity", check_ledger)

    print("\n" + "=" * 60)
    print("FINAL VERIFICATION SUMMARY")
    print("=" * 60)

    for name, result in RESULTS.items():
        print(f"{'PASS' if result else 'FAIL'} - {name}")

    passed = sum(RESULTS.values())
    total = len(RESULTS)

    print(f"\nFINAL RESULT: {passed}/{total} tests passed")

    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())
