import hashlib
import uuid
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from factories import CSV_BYTES, PNG_BYTES, TEST_MAX_UPLOAD_BYTES, RecordingEnqueuer, make_pdf
from needtoknow.config import Settings
from needtoknow.db.models import AuditEvent, Document
from needtoknow.main import create_app

PDF_BYTES = make_pdf([["The first page."], ["The second page."]])


def _upload(
    api: TestClient,
    filename: str,
    data: bytes,
    *,
    title: str = "Q3 report",
    department: str = "finance",
    classification: str = "internal",
) -> Any:
    return api.post(
        "/api/v1/documents",
        files={"file": (filename, data, "application/octet-stream")},
        data={"title": title, "department": department, "classification": classification},
    )


def _stored_files(upload_dir: Path) -> list[Path]:
    return sorted(p for p in upload_dir.rglob("*") if p.is_file() and ".staging" not in p.parts)


@pytest.mark.parametrize(
    ("filename", "data", "source_type", "mime_type"),
    [
        ("../../etc/report.pdf", PDF_BYTES, "pdf", "application/pdf"),
        ("figures.csv", CSV_BYTES, "csv", "text/csv"),
    ],
)
def test_a_real_file_is_accepted_and_queued(
    api: TestClient,
    enqueuer: RecordingEnqueuer,
    upload_dir: Path,
    filename: str,
    data: bytes,
    source_type: str,
    mime_type: str,
) -> None:
    response = _upload(api, filename, data)

    assert response.status_code == 202
    body = response.json()
    sha = hashlib.sha256(data).hexdigest()
    assert body["status"] == "uploaded"
    assert body["source_type"] == source_type
    assert body["mime_type"] == mime_type
    assert body["sha256"] == sha
    assert body["size_bytes"] == len(data)
    assert body["integrity"] == "untrusted"
    assert enqueuer.ingest_calls == [uuid.UUID(body["id"])]
    # Stored by tenant and content hash; the client's filename is never used.
    assert _stored_files(upload_dir) == [upload_dir / "dev" / f"{sha}.{source_type}"]
    assert (upload_dir / "dev" / f"{sha}.{source_type}").read_bytes() == data


@pytest.mark.parametrize(
    ("filename", "data", "status", "reason"),
    [
        ("notes.pdf", b"This is plain text pretending to be a PDF.\n", 415, "unsupported_type"),
        ("data.csv", PNG_BYTES, 415, "unsupported_type"),
        ("data.csv", b"a,b\n1,\x002\n", 422, "invalid_csv"),
        ("image.png", PNG_BYTES, 415, "unsupported_type"),
    ],
)
def test_files_that_are_not_what_they_claim_are_rejected(
    api: TestClient,
    enqueuer: RecordingEnqueuer,
    upload_dir: Path,
    session: Session,
    filename: str,
    data: bytes,
    status: int,
    reason: str,
) -> None:
    response = _upload(api, filename, data)

    assert response.status_code == status
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json()["reason"] == reason
    assert enqueuer.ingest_calls == []
    assert _stored_files(upload_dir) == []
    assert session.scalars(select(Document)).all() == []
    # The rejection is audited.
    rejected = session.scalars(
        select(AuditEvent).where(AuditEvent.action == "document.upload_rejected")
    ).one()
    assert (rejected.decision, rejected.details) == ("deny", {"reason": reason})


def test_an_oversized_file_is_rejected(
    api: TestClient, enqueuer: RecordingEnqueuer, upload_dir: Path
) -> None:
    big = make_pdf([["x" * 80] * 10]) + b"%" * TEST_MAX_UPLOAD_BYTES

    response = _upload(api, "big.pdf", big)

    assert response.status_code == 413
    assert response.headers["content-type"] == "application/problem+json"
    assert enqueuer.ingest_calls == []
    # Nothing stored, and the partial staging file was removed.
    assert [p for p in upload_dir.rglob("*") if p.is_file()] == []


def test_a_duplicate_upload_returns_the_same_document(
    api: TestClient, enqueuer: RecordingEnqueuer, session: Session
) -> None:
    first = _upload(api, "a.pdf", PDF_BYTES, title="First")
    second = _upload(api, "b.pdf", PDF_BYTES, title="Second")

    assert first.status_code == 202
    assert second.status_code == 200
    assert second.json()["id"] == first.json()["id"]
    assert second.json()["title"] == "First"
    assert len(enqueuer.ingest_calls) == 1
    assert len(session.scalars(select(Document)).all()) == 1


def test_get_returns_status_and_metadata(api: TestClient) -> None:
    created = _upload(api, "a.pdf", PDF_BYTES).json()

    response = api.get(f"/api/v1/documents/{created['id']}")

    assert response.status_code == 200
    assert response.json() == created
    assert "storage_path" not in response.json()


def test_get_unknown_document_is_404_problem(api: TestClient) -> None:
    response = api.get(f"/api/v1/documents/{uuid.uuid4()}")

    assert response.status_code == 404
    assert response.headers["content-type"] == "application/problem+json"


@pytest.mark.parametrize(
    ("field", "value"),
    [("classification", "top-secret"), ("department", "../etc"), ("title", "   ")],
)
def test_invalid_form_fields_are_422(
    api: TestClient, enqueuer: RecordingEnqueuer, field: str, value: str
) -> None:
    response = _upload(api, "a.pdf", PDF_BYTES, **{field: value})

    assert response.status_code == 422
    assert enqueuer.ingest_calls == []


def test_dev_identity_is_refused_outside_dev_and_test(settings: Settings) -> None:
    prod = settings.model_copy(
        update={
            "app_env": "prod",
            "database_url": "postgresql+psycopg://u:a-real-password@127.0.0.1:1/nodb",
        }
    )
    with TestClient(create_app(prod)) as client:
        response = client.get(f"/api/v1/documents/{uuid.uuid4()}")

    assert response.status_code == 401
    assert response.headers["content-type"] == "application/problem+json"
