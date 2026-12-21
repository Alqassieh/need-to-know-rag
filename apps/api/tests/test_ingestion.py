"""Integration: upload through the API, run the ingestion job, check the result."""

import uuid
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from factories import CSV_BYTES, make_pdf, sentences
from needtoknow.db.models import (
    AuditEvent,
    Chunk,
    Dataset,
    DatasetRow,
    Document,
    DocumentStatus,
)
from needtoknow.domains.audit import verify_chain
from needtoknow.domains.ingestion.embedder import FakeEmbedder
from needtoknow.domains.ingestion.pipeline import ingest_document

# Two pages, long enough for several chunks each.
PDF_BYTES = make_pdf([sentences("Alpha", 60), sentences("Beta", 40)])


def _upload(api: TestClient, filename: str, data: bytes) -> uuid.UUID:
    response = api.post(
        "/api/v1/documents",
        files={"file": (filename, data, "application/octet-stream")},
        data={"title": "Doc", "department": "finance", "classification": "confidential"},
    )
    assert response.status_code == 202, response.text
    return uuid.UUID(response.json()["id"])


def _run_job(
    session_factory: sessionmaker[Session], upload_dir: Path, document_id: uuid.UUID
) -> DocumentStatus:
    return ingest_document(
        session_factory, document_id=document_id, upload_dir=upload_dir, embedder=FakeEmbedder()
    )


def _status_changes(session: Session, document_id: uuid.UUID) -> list[tuple[str, str]]:
    events = session.scalars(
        select(AuditEvent)
        .where(
            AuditEvent.action == "document.status_changed",
            AuditEvent.target_id == str(document_id),
        )
        .order_by(AuditEvent.id)
    ).all()
    return [(e.details["from"], e.details["to"]) for e in events]


def test_pdf_upload_is_chunked_labelled_and_indexed(
    api: TestClient,
    session_factory: sessionmaker[Session],
    session: Session,
    upload_dir: Path,
) -> None:
    document_id = _upload(api, "report.pdf", PDF_BYTES)

    assert _run_job(session_factory, upload_dir, document_id) is DocumentStatus.INDEXED

    document = session.get_one(Document, document_id, populate_existing=True)
    chunks = session.scalars(
        select(Chunk).where(Chunk.document_id == document_id).order_by(Chunk.ordinal)
    ).all()
    assert len(chunks) > 2
    assert {c.page for c in chunks} == {1, 2}
    assert [c.ordinal for c in chunks] == list(range(len(chunks)))
    for c in chunks:
        assert (c.tenant_id, c.department, c.classification, c.integrity) == (
            document.tenant_id,
            document.department,
            document.classification,
            document.integrity,
        )
        assert c.embedding is not None
        assert len(c.embedding) == 384
        assert c.char_end - c.char_start == len(c.text)

    assert api.get(f"/api/v1/documents/{document_id}").json()["status"] == "indexed"
    assert _status_changes(session, document_id) == [
        ("uploaded", "scanning"),
        ("scanning", "approved"),
        ("approved", "indexed"),
    ]
    assert verify_chain(session) is None


def test_csv_upload_is_stored_as_dataset_rows(
    api: TestClient,
    session_factory: sessionmaker[Session],
    session: Session,
    upload_dir: Path,
) -> None:
    document_id = _upload(api, "figures.csv", CSV_BYTES)

    assert _run_job(session_factory, upload_dir, document_id) is DocumentStatus.INDEXED

    dataset = session.scalars(select(Dataset).where(Dataset.document_id == document_id)).one()
    rows = session.scalars(
        select(DatasetRow)
        .where(DatasetRow.dataset_id == dataset.id)
        .order_by(DatasetRow.row_number)
    ).all()
    assert dataset.columns == ["region", "quarter", "revenue"]
    assert dataset.row_count == 3
    assert [r.row_number for r in rows] == [1, 2, 3]
    assert rows[2].data == {"region": "east", "quarter": "Q2", "revenue": "1,200"}
    assert all(r.tenant_id == dataset.tenant_id for r in rows)
    assert session.scalars(select(Chunk).where(Chunk.document_id == document_id)).all() == []
    assert verify_chain(session) is None


def test_an_unreadable_pdf_is_quarantined(
    api: TestClient,
    session_factory: sessionmaker[Session],
    session: Session,
    upload_dir: Path,
) -> None:
    # Right magic bytes, broken body: passes upload validation, fails parsing.
    document_id = _upload(api, "broken.pdf", b"%PDF-1.7\n" + b"garbage " * 50)

    assert _run_job(session_factory, upload_dir, document_id) is DocumentStatus.QUARANTINED

    assert _status_changes(session, document_id) == [
        ("uploaded", "scanning"),
        ("scanning", "quarantined"),
    ]
    assert verify_chain(session) is None


def test_a_missing_file_fails_the_document_and_is_audited(
    api: TestClient,
    session_factory: sessionmaker[Session],
    session: Session,
    upload_dir: Path,
) -> None:
    document_id = _upload(api, "report.pdf", PDF_BYTES)
    for path in upload_dir.rglob("*.pdf"):
        path.unlink()

    assert _run_job(session_factory, upload_dir, document_id) is DocumentStatus.FAILED

    changes = session.scalars(
        select(AuditEvent)
        .where(AuditEvent.target_id == str(document_id))
        .order_by(AuditEvent.id.desc())
        .limit(1)
    ).one()
    assert changes.details == {"from": "scanning", "to": "failed", "error": "FileNotFoundError"}
    assert verify_chain(session) is None


def test_running_the_job_again_does_nothing(
    api: TestClient,
    session_factory: sessionmaker[Session],
    session: Session,
    upload_dir: Path,
) -> None:
    document_id = _upload(api, "report.pdf", PDF_BYTES)
    _run_job(session_factory, upload_dir, document_id)
    count = len(session.scalars(select(Chunk).where(Chunk.document_id == document_id)).all())

    assert _run_job(session_factory, upload_dir, document_id) is DocumentStatus.INDEXED

    assert len(session.scalars(select(Chunk).where(Chunk.document_id == document_id)).all()) == (
        count
    )


def test_running_headers_and_footers_are_not_indexed(
    api: TestClient,
    session_factory: sessionmaker[Session],
    session: Session,
    upload_dir: Path,
) -> None:
    pages = [
        ["CONFIDENTIAL - Acme internal", *sentences(f"Part{n}", 12), f"Page {n} of 3"]
        for n in (1, 2, 3)
    ]
    document_id = _upload(api, "banners.pdf", make_pdf(pages))

    assert _run_job(session_factory, upload_dir, document_id) is DocumentStatus.INDEXED

    texts = session.scalars(select(Chunk.text).where(Chunk.document_id == document_id)).all()
    assert len(texts) >= 3
    assert not any("CONFIDENTIAL" in t or "of 3" in t for t in texts)
    assert any("Part2 sentence number 0" in t for t in texts)
