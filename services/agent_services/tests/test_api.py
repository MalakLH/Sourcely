import pytest
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


@pytest.mark.parametrize(
    "endpoint,query_field",
    [
        ("/api/v1/chat", "message"),
        ("/api/query", "query"),
    ],
)
@pytest.mark.parametrize(
    "payload",
    [
        {"code": "print(42)"},
        {"code": "print(42)", "execute_code": False},
        {"execute_code": True},
        {"code": "   ", "execute_code": True},
    ],
)
def test_reject_unauthorized_execution(
    endpoint,
    query_field,
    payload,
):
    response = client.post(
        endpoint,
        json={
            query_field: "Process this code",
            **payload,
        },
    )

    assert response.status_code == 400


def test_health():

    response = client.get("/health")

    assert response.status_code == 200

    assert response.json()["status"] == "healthy"


def test_chat():

    response = client.post(
        "/api/v1/chat",
        json={"message": "Explain Kubernetes Pods"},
    )

    assert response.status_code == 200

    data = response.json()

    assert data["tool_used"] == "docs"
    assert isinstance(data["answer"], str)
    assert data["answer"].strip() != ""


def test_empty_message():

    response = client.post(
        "/api/v1/chat",
        json={"message": ""},
    )

    assert response.status_code == 422
