from fastapi.testclient import TestClient

from needtoknow.config import Settings
from needtoknow.main import create_app


def test_health_ok_when_db_and_redis_up(client: TestClient) -> None:
    response = client.get("/api/v1/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "checks": {"database": "ok", "redis": "ok"}}
    assert response.headers["X-Request-ID"]


def test_health_503_problem_when_db_down(settings: Settings) -> None:
    # Port 1 on localhost refuses connections immediately.
    broken = settings.model_copy(
        update={"database_url": "postgresql+psycopg://nobody:nopass@127.0.0.1:1/nodb"}
    )
    with TestClient(create_app(broken)) as client:
        response = client.get("/api/v1/health")

    assert response.status_code == 503
    assert response.headers["content-type"] == "application/problem+json"
    body = response.json()
    assert body["status"] == 503
    assert body["checks"] == {"database": "error", "redis": "ok"}
