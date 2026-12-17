from unittest.mock import MagicMock

import httpx
import pytest

from app.agent import router
from app.tools import docs_tool
from app.tools.base import ToolName


@pytest.mark.parametrize(
    "exception_type",
    [
        httpx.ConnectTimeout,
        httpx.ConnectError,
        httpx.ReadTimeout,
    ],
)
@pytest.mark.parametrize(
    ("query", "expected_tool"),
    [
        ("What is a Kubernetes Pod?", ToolName.DOCS),
        ("Find tutorials about FastAPI", ToolName.WEB),
    ],
)
def test_router_handles_ollama_network_failure(
    monkeypatch,
    exception_type,
    query,
    expected_tool,
):
    mock_llm = MagicMock()

    mock_llm.with_structured_output.return_value.invoke.side_effect = (
        exception_type("Simulated Ollama failure")
    )

    monkeypatch.setattr(
        router,
        "ChatOllama",
        lambda **kwargs: mock_llm,
    )

    selected_tool, confidence = router.route_request_with_llm(query)

    assert selected_tool == expected_tool
    assert confidence == 0.8


@pytest.mark.parametrize(
    "exception_type",
    [
        httpx.ConnectTimeout,
        httpx.ConnectError,
        httpx.ReadTimeout,
    ],
)
def test_docs_preserve_citations_when_ollama_fails(
    monkeypatch,
    exception_type,
):
    mock_llm = MagicMock()
    mock_llm.invoke.side_effect = exception_type(
        "Simulated Ollama failure"
    )

    monkeypatch.setattr(
        docs_tool,
        "ChatOllama",
        lambda **kwargs: mock_llm,
    )

    source_url = "https://kubernetes.io/docs/concepts/workloads/pods/"

    retrieval_response = {
        "confidence": "high",
        "results": [
            {
                "section_title": "Pods",
                "content": "A Pod is the smallest deployable unit.",
                "source_url": source_url,
                "heading_path": "Kubernetes > Pods",
                "similarity_score": 0.85,
            }
        ],
    }

    answer, sources = docs_tool.generate_grounded_answer(
        "What is a Pod?",
        retrieval_response,
    )

    assert "smallest deployable unit" in answer
    assert source_url in answer
    assert source_url in sources
    assert "[1]" in answer