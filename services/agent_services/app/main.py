import logging

from fastapi import FastAPI, HTTPException

from app.agent.graph import agent_graph
from app.api.routes import router as api_router
from app.core.config import settings
from app.schemas.request import ChatRequest
from app.schemas.response import ChatResponse

logging.basicConfig(
    level=settings.log_level.upper()
)

app = FastAPI(
    title=settings.app_name,
    description="Sourcely AI Developer Agent",
    version="0.1.0",
)

# Register API routes
app.include_router(api_router)


@app.get("/")
async def root():
    return {
        "message": "Welcome to Sourcely!",
        "status": "running",
    }


@app.get("/health")
def health_check():
    return {
        "status": "healthy",
        "service": "agent-service",
    }


@app.post("/api/v1/chat", response_model=ChatResponse)
async def chat(request: ChatRequest):

    if request.code is not None and not request.execute_code:
        raise HTTPException(
            status_code=400,
            detail=(
                "Code execution requires explicit authorization. "
                "Use the Scanner service for security analysis."
            ),
        )

    if request.execute_code and not (request.code or "").strip():
        raise HTTPException(
            status_code=400,
            detail="Python code is required for execution.",
        )

    initial_state = {
        "query": request.message,
        "code": request.code,
        "timeout": request.timeout,
        "selected_tool": "",
        "tool_result": None,
        "answer": "",
    }

    result = await agent_graph.ainvoke(initial_state)

    return ChatResponse(
        answer=result["answer"],
        tool_used=result["selected_tool"],
        tool_result=result["tool_result"],
    )