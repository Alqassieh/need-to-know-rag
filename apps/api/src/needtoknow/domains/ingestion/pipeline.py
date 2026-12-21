"""The ingestion job: uploaded -> scanning -> approved -> indexed (or quarantined/failed).

Each step is its own short transaction, so status changes are visible while the slow
parts (parsing, embedding) run outside any transaction. Every status change is audited
in the same transaction as the change itself.
"""

import logging
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pypdf import PdfReader
from pypdf.errors import PyPdfError
from sqlalchemy import insert
from sqlalchemy.orm import Session

from needtoknow.db.models import (
    Chunk,
    Dataset,
    DatasetRow,
    Document,
    DocumentStatus,
    SourceType,
)
from needtoknow.domains.audit import append_event
from needtoknow.domains.ingestion import storage
from needtoknow.domains.ingestion.chunker import (
    PageText,
    TextChunk,
    chunk_pages,
    strip_repeated_lines,
)
from needtoknow.domains.ingestion.embedder import Embedder
from needtoknow.domains.ingestion.validation import ParsedCsv, UploadRejectedError, parse_csv
from needtoknow.domains.knowledge import ALLOWED_TRANSITIONS, change_status

logger = logging.getLogger(__name__)

S = DocumentStatus
SessionFactory = Callable[[], Session]
EMBED_BATCH = 64
# TODO(phase-3): parse untrusted PDFs in a sandboxed process with CPU/memory limits.


class QuarantineError(Exception):
    """The content is not safe or not usable as-is and needs review."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class _Doc:
    id: uuid.UUID
    source_type: SourceType
    storage_path: str


def _lock(session: Session, document_id: uuid.UUID) -> Document:
    document = session.get(Document, document_id, with_for_update=True)
    if document is None:
        raise LookupError(f"document {document_id} does not exist")
    return document


def _read_pdf(path: Path) -> list[PageText]:
    try:
        reader = PdfReader(path)
        if reader.is_encrypted:
            raise QuarantineError("encrypted_pdf")
        # NUL is not allowed in Postgres text; replacing it 1:1 keeps offsets stable.
        pages = [
            PageText(page=i, text=(p.extract_text() or "").replace("\x00", " "))
            for i, p in enumerate(reader.pages, start=1)
        ]
    except PyPdfError as exc:
        raise QuarantineError("unreadable_pdf") from exc
    # Running headers/footers (classification banners, page numbers) are noise in chunks.
    pages = strip_repeated_lines(pages)
    if not any(p.text.strip() for p in pages):
        # e.g. a scanned PDF with no text layer.
        # TODO(phase-3): OCR.
        raise QuarantineError("no_extractable_text")
    return pages


def _read_csv(path: Path) -> ParsedCsv:
    try:
        return parse_csv(path.read_bytes())
    except UploadRejectedError as exc:
        raise QuarantineError(exc.reason) from exc


def _embed(embedder: Embedder, chunks: list[TextChunk]) -> list[list[float]]:
    vectors: list[list[float]] = []
    for i in range(0, len(chunks), EMBED_BATCH):
        vectors.extend(embedder.embed([c.text for c in chunks[i : i + EMBED_BATCH]]))
    return vectors


def _store_chunks(
    session: Session, document: Document, chunks: list[TextChunk], vectors: list[list[float]]
) -> None:
    if not chunks:
        return
    # Labels are copied from the locked document row; the composite FK keeps them equal.
    session.execute(
        insert(Chunk),
        [
            {
                "document_id": document.id,
                "tenant_id": document.tenant_id,
                "department": document.department,
                "classification": document.classification,
                "integrity": document.integrity,
                "ordinal": ordinal,
                "page": chunk.page,
                "char_start": chunk.char_start,
                "char_end": chunk.char_end,
                "text": chunk.text,
                "embedding": vector,
            }
            for ordinal, (chunk, vector) in enumerate(zip(chunks, vectors, strict=True))
        ],
    )


def _store_dataset(session: Session, document: Document, table: ParsedCsv) -> None:
    dataset = Dataset(
        tenant_id=document.tenant_id,
        document_id=document.id,
        columns=table.columns,
        row_count=len(table.rows),
    )
    session.add(dataset)
    session.flush()
    if table.rows:
        session.execute(
            insert(DatasetRow),
            [
                {
                    "dataset_id": dataset.id,
                    "tenant_id": document.tenant_id,
                    "row_number": number,
                    "data": dict(zip(table.columns, row, strict=True)),
                }
                for number, row in enumerate(table.rows, start=1)
            ],
        )


def _fail(session_factory: SessionFactory, document_id: uuid.UUID, exc: BaseException) -> None:
    error: dict[str, Any] = {"error": type(exc).__name__}
    with session_factory() as session, session.begin():
        document = session.get(Document, document_id, with_for_update=True)
        if document is not None and S.FAILED in ALLOWED_TRANSITIONS[document.status]:
            change_status(session, document, S.FAILED, details=error)
        else:
            append_event(
                session,
                action="document.ingestion_failed",
                tenant_id=document.tenant_id if document else None,
                target_type="document",
                target_id=str(document_id),
                decision="error",
                details=error,
            )


def ingest_document(
    session_factory: SessionFactory,
    *,
    document_id: uuid.UUID,
    upload_dir: Path,
    embedder: Embedder,
) -> DocumentStatus:
    """Run ingestion for one document and return its final status. Never raises."""
    try:
        with session_factory() as session, session.begin():
            document = _lock(session, document_id)
            if document.status is not S.UPLOADED:
                # Already processed (e.g. a re-delivered job): nothing to do.
                logger.info("Skipping document %s in status %s", document_id, document.status)
                return document.status
            change_status(session, document, S.SCANNING)
            doc = _Doc(
                id=document.id,
                source_type=SourceType(document.source_type),
                storage_path=document.storage_path,
            )

        path = storage.resolve(upload_dir, doc.storage_path)
        try:
            content: list[PageText] | ParsedCsv = (
                _read_pdf(path) if doc.source_type is SourceType.PDF else _read_csv(path)
            )
        except QuarantineError as q:
            with session_factory() as session, session.begin():
                change_status(
                    session, _lock(session, doc.id), S.QUARANTINED, details={"reason": q.reason}
                )
            return S.QUARANTINED

        with session_factory() as session, session.begin():
            change_status(session, _lock(session, doc.id), S.APPROVED)

        chunks: list[TextChunk] = []
        vectors: list[list[float]] = []
        if isinstance(content, list):
            chunks = chunk_pages(content)
            vectors = _embed(embedder, chunks)

        with session_factory() as session, session.begin():
            document = _lock(session, doc.id)
            if isinstance(content, ParsedCsv):
                _store_dataset(session, document, content)
                details = {"rows": len(content.rows)}
            else:
                _store_chunks(session, document, chunks, vectors)
                details = {"chunks": len(chunks)}
            change_status(session, document, S.INDEXED, details=details)
        return S.INDEXED
    except Exception as exc:
        logger.exception("Ingestion failed for document %s", document_id)
        _fail(session_factory, document_id, exc)
        return S.FAILED
