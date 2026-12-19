import logging

import httpx
from langchain_core.exceptions import LangChainException
from langchain_ollama import ChatOllama
from pydantic import BaseModel, Field, ValidationError

from app.core.config import settings
from app.tools.base import ToolName

logger = logging.getLogger(__name__)


class IntentClassification(BaseModel):
    """Structured intent classification from LLM."""

    tool: str = Field(description="The tool to use: 'docs_search', 'web_guide', 'sandbox_run'")
    confidence: float = Field(description="Confidence score between 0.0 and 1.0", ge=0.0, le=1.0)
    reasoning: str | None = Field(
        None, description="Brief explanation of why this tool was selected"
    )


def route_request_with_llm(query: str, has_code: bool = False) -> tuple[ToolName, float]:
    """
    Use Ollama with structured output to classify user intent and route to the appropriate tool.

    This function attempts LLM-based intent classification first, then falls back to
    deterministic keyword matching if the LLM response is malformed or unavailable.

    Args:
        query: User query string
        has_code: Whether code snippet is provided

    Returns:
        Tuple of (selected_tool, confidence_score)
    """
    # Explicit code takes priority: it needs the sandbox
    if has_code:
        logger.info("Code detected - routing to SANDBOX")
        return ToolName.SANDBOX, 1.0

    try:
        # Initialize Ollama with structured output
        llm = ChatOllama(
            base_url=settings.ollama_base_url,
            model=settings.ollama_model,
            temperature=0.0,
            reasoning=False,
            num_predict=128,
            client_kwargs={
                "timeout": httpx.Timeout(60.0, connect=5.0),
            },
        )

        # Structured LLM call with guided generation
        llm_with_structure = llm.with_structured_output(
            IntentClassification,
            method="json_mode",
        )

        # Create classification prompt
        prompt = f"""Classify the following user request.

Available tools:
- docs_search: Technical explanations, documentation, APIs and concepts.
- web_guide: Recent information, external resources, GitHub and tutorials.
- sandbox_run: Execute or test Python code.
- code_scan: Analyze code for security vulnerabilities.

Return only a JSON object containing:
- tool: one of the available tools
- confidence: number between 0 and 1
- reasoning: one short sentence

User request: {query}
"""

        # Invoke LLM with timeout
        result = llm_with_structure.invoke(prompt)

        # Map LLM tool names to ToolName enum
        tool_mapping = {
            "docs_search": ToolName.DOCS,
            "web_guide": ToolName.WEB,
            "sandbox_run": ToolName.SANDBOX,
        }

        selected_tool = tool_mapping.get(result.tool, ToolName.DOCS)
        confidence = result.confidence

        logger.info(
            f"LLM routing: tool={result.tool} -> {selected_tool.value}, "
            f"confidence={confidence:.2f}, reasoning={result.reasoning}"
        )

        return selected_tool, confidence

    except (
        LangChainException,
        ValidationError,
        httpx.RequestError,
        OSError,
        TimeoutError,
    ) as e:
        logger.warning(f"LLM routing failed, using keyword fallback: {e}")
        return route_request_keyword_fallback(query, has_code)


def route_request_keyword_fallback(query: str, has_code: bool = False) -> tuple[ToolName, float]:
    """
    Deterministic keyword-based routing fallback when LLM classification fails.

    This ensures the system remains functional even if Ollama is unavailable
    or returns malformed responses.

    Args:
        query: User query string
        has_code: Whether code snippet is provided

    Returns:
        Tuple of (selected_tool, confidence_score)
    """
    # Explicit code takes priority
    if has_code:
        return ToolName.SANDBOX, 1.0

    query_lower = query.lower()

    # Sandbox/Scanner keywords
    sandbox_keywords = [
        "run this code",
        "run code",
        "execute code",
        "test this code",
        "execute this python",
        "run this python",
    ]

    # Web guide keywords
    web_keywords = [
        "find tutorials",
        "search the web",
        "github repository",
        "github repo",
        "latest articles",
        "online resources",
        "blog post",
        "find examples",
        "search for",
        "look up",
    ]

    # Documentation keywords (implicit - anything asking "how", "what", "explain")
    docs_keywords = [
        "how does",
        "what is",
        "explain",
        "documentation",
        "kubernetes",
        "python",
        "docker",
        "fastapi",
        "api reference",
    ]

    # Priority: Sandbox > Web > Docs
    if any(keyword in query_lower for keyword in sandbox_keywords):
        logger.info("Keyword fallback: routing to SANDBOX")
        return ToolName.SANDBOX, 0.8

    if any(keyword in query_lower for keyword in web_keywords):
        logger.info("Keyword fallback: routing to WEB")
        return ToolName.WEB, 0.8

    if any(keyword in query_lower for keyword in docs_keywords):
        logger.info("Keyword fallback: routing to DOCS")
        return ToolName.DOCS, 0.8

    # Default to docs for general queries
    logger.info("Keyword fallback: default routing to DOCS")
    return ToolName.DOCS, 0.5


def route_request(query: str, has_code: bool = False) -> ToolName:
    """
    Main routing function - routes user queries to the appropriate tool.

    This function attempts LLM-based classification first, then falls back
    to keyword matching. Returns only the ToolName for backward compatibility.

    Args:
        query: User query string
        has_code: Whether code snippet is provided

    Returns:
        ToolName enum value (DOCS, WEB, or SANDBOX)
    """
    tool, confidence = route_request_with_llm(query, has_code)
    return tool
