from typing import Any

import pytest
from fastapi.testclient import TestClient

from needtoknow.config import Settings
from needtoknow.main import create_app

PROBLEM_KEYS = {"type", "title", "status", "instance", "request_id"}


def _assert_problem(response: Any, status: int) -> dict[str, Any]:
    assert response.status_code == status
    assert response.headers["content-type"] == "application/problem+json"
    body: dict[str, Any] = response.json()
    assert body.keys() >= PROBLEM_KEYS
    assert body["status"] == status
    assert body["type"] == "about:blank"
    assert isinstance(body["title"], str)
    assert body["title"]
    assert body["request_id"] == response.headers["X-Request-ID"]
    return body


def test_404_is_problem_json(client: TestClient) -> None:
    body = _assert_problem(client.get("/api/v1/nope"), 404)
    assert body["title"] == "Not Found"
    assert body["instance"] == "/api/v1/nope"


def test_405_is_problem_json(client: TestClient) -> None:
    _assert_problem(client.post("/api/v1/health"), 405)


def test_validation_error_is_problem_json(settings: Settings) -> None:
    app = create_app(settings)

    @app.get("/test/items/{item_id}")
    def _item(item_id: int) -> dict[str, int]:
        return {"item_id": item_id}

    with TestClient(app) as client:
        body = _assert_problem(client.get("/test/items/abc"), 422)
    assert body["errors"][0]["loc"] == ["path", "item_id"]


def test_unhandled_error_is_problem_json_without_leaking(settings: Settings) -> None:
    app = create_app(settings)

    @app.get("/test/boom")
    def _boom() -> None:
        raise RuntimeError("secret internal detail")

    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.get("/test/boom", headers={"X-Request-ID": "req-123"})

    body = _assert_problem(response, 500)
    assert body["request_id"] == "req-123"
    assert "secret" not in response.text


def test_request_id_is_echoed_when_valid(client: TestClient) -> None:
    response = client.get("/api/v1/health", headers={"X-Request-ID": "abc-123"})
    assert response.headers["X-Request-ID"] == "abc-123"


@pytest.mark.parametrize("bad", ["", "x" * 129, "has space", "a/b;c"])
def test_request_id_is_replaced_when_invalid(client: TestClient, bad: str) -> None:
    response = client.get("/api/v1/health", headers={"X-Request-ID": bad})
    assert response.headers["X-Request-ID"] != bad
    assert len(response.headers["X-Request-ID"]) == 32
