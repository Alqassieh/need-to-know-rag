"""vector_search: tenant isolation and result shape (fake embedder)."""

import uuid
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from factories import run_load
from needtoknow.domains.ingestion.embedder import FakeEmbedder
from needtoknow.domains.retrieval.search import vector_search


@pytest.fixture
def tenants(
    session_factory: sessionmaker[Session],
    session: Session,
    northwind_out: Path,
    upload_dir: Path,
) -> dict[str, uuid.UUID]:
    run_load(session_factory, northwind_out, upload_dir)
    return dict(session.execute(text("SELECT slug, id FROM tenants")).tuples().all())


def _chunk_tenants(session: Session, chunk_ids: list[uuid.UUID]) -> set[uuid.UUID]:
    return set(
        session.execute(
            text("SELECT tenant_id FROM chunks WHERE id = ANY(:ids)"), {"ids": chunk_ids}
        ).scalars()
    )


def _a_chunk_of(session: Session, title: str) -> tuple[uuid.UUID, str]:
    row = session.execute(
        text(
            "SELECT c.id, c.text FROM chunks c JOIN documents d ON d.id = c.document_id "
            "WHERE d.title = :title ORDER BY c.ordinal LIMIT 1"
        ),
        {"title": title},
    ).one()
    return row.id, row.text


def test_search_only_returns_chunks_of_the_requested_tenant(
    session: Session, tenants: dict[str, uuid.UUID]
) -> None:
    # A query copied word for word from a contoso document: the best possible match for it.
    contoso_chunk, contoso_text = _a_chunk_of(session, "Contoso Credential Rotation Standard")
    embedder = FakeEmbedder()

    as_contoso = vector_search(session, tenants["contoso-demo"], contoso_text, 5, embedder)
    as_northwind = vector_search(session, tenants["northwind"], contoso_text, 50, embedder)

    assert as_contoso[0].chunk_id == contoso_chunk
    assert as_contoso[0].score == pytest.approx(1.0)
    assert _chunk_tenants(session, [h.chunk_id for h in as_contoso]) == {tenants["contoso-demo"]}
    # The maximum k: a full page of northwind chunks and nothing else.
    northwind_chunks = session.execute(
        text("SELECT count(*) FROM chunks WHERE tenant_id = :t"), {"t": tenants["northwind"]}
    ).scalar_one()
    assert len(as_northwind) == min(northwind_chunks, 50)
    assert _chunk_tenants(session, [h.chunk_id for h in as_northwind]) == {tenants["northwind"]}
    assert contoso_chunk not in {h.chunk_id for h in as_northwind}


def test_hits_carry_title_page_classification_and_ordered_scores(
    session: Session, tenants: dict[str, uuid.UUID]
) -> None:
    chunk_id, chunk_text = _a_chunk_of(session, "Credential Management Policy v3.2")

    hits = vector_search(session, tenants["northwind"], chunk_text, 5, FakeEmbedder())

    assert len(hits) == 5
    top = hits[0]
    assert (top.chunk_id, top.title, top.page, top.classification.value) == (
        chunk_id,
        "Credential Management Policy v3.2",
        1,
        "internal",
    )
    assert top.text == chunk_text
    assert [h.score for h in hits] == sorted((h.score for h in hits), reverse=True)


def test_an_unknown_tenant_gets_nothing(session: Session, tenants: dict[str, uuid.UUID]) -> None:
    assert vector_search(session, uuid.uuid4(), "credential rotation", 5, FakeEmbedder()) == []


@pytest.mark.parametrize("k", [0, -1, 51])
def test_k_must_be_in_range(session: Session, k: int) -> None:
    with pytest.raises(ValueError, match="k must be"):
        vector_search(session, uuid.uuid4(), "q", k, FakeEmbedder())
