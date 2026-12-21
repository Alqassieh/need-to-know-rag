"""Vector search over a tenant's chunks."""

import uuid
from dataclasses import dataclass

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from needtoknow.db.models import Chunk, Classification, Document
from needtoknow.domains.ingestion.embedder import Embedder

MAX_K = 50


@dataclass(frozen=True)
class SearchHit:
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    title: str
    page: int | None
    classification: Classification
    text: str
    score: float  # cosine similarity: 1.0 is identical


def vector_search(
    session: Session,
    tenant_id: uuid.UUID,
    query: str,
    k: int,
    embedder: Embedder,
) -> list[SearchHit]:
    """The k chunks of `tenant_id` closest to `query`, best first.

    The tenant filter is part of the SQL query itself, never applied to results afterwards.
    """
    if not 1 <= k <= MAX_K:
        raise ValueError(f"k must be between 1 and {MAX_K}")
    # TODO(phase-2): reference monitor. Filter by the caller's clearance, department and
    # integrity in this same query, not after it.

    # With a WHERE filter, a plain HNSW scan can return fewer than k rows; iterative scans
    # (pgvector >= 0.8) keep searching until k rows pass the filter. Transaction-scoped.
    session.execute(text("SET LOCAL hnsw.iterative_scan = strict_order"))

    distance = Chunk.embedding.cosine_distance(embedder.embed_query(query))
    rows = session.execute(
        select(
            Chunk.id,
            Chunk.document_id,
            Document.title,
            Chunk.page,
            Chunk.classification,
            Chunk.text,
            (1 - distance).label("score"),
        )
        .join(
            Document,
            (Document.id == Chunk.document_id) & (Document.tenant_id == Chunk.tenant_id),
        )
        .where(Chunk.tenant_id == tenant_id, Chunk.embedding.is_not(None))
        .order_by(distance)
        .limit(k)
    ).all()
    return [
        SearchHit(
            chunk_id=r.id,
            document_id=r.document_id,
            title=r.title,
            page=r.page,
            classification=r.classification,
            text=r.text,
            score=float(r.score),
        )
        for r in rows
    ]
