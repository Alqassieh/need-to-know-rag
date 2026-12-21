"""Typed ORM models. The schema itself is owned by Alembic (migrations/versions/)."""

import enum
import uuid
from datetime import datetime
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Computed,
    DateTime,
    Enum,
    FetchedValue,
    ForeignKeyConstraint,
    Index,
    Integer,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR, UUID
from sqlalchemy.orm import Mapped, mapped_column

from needtoknow.db.base import Base

EMBEDDING_DIM = 384


class Classification(enum.StrEnum):
    PUBLIC = "public"
    INTERNAL = "internal"
    CONFIDENTIAL = "confidential"
    RESTRICTED = "restricted"


class Integrity(enum.StrEnum):
    TRUSTED = "trusted"
    UNTRUSTED = "untrusted"


class SourceType(enum.StrEnum):
    PDF = "pdf"
    CSV = "csv"


class DocumentStatus(enum.StrEnum):
    UPLOADED = "uploaded"
    SCANNING = "scanning"
    QUARANTINED = "quarantined"
    APPROVED = "approved"
    INDEXED = "indexed"
    FAILED = "failed"


def _pg_enum(enum_cls: type[enum.StrEnum], name: str) -> Enum:
    return Enum(
        enum_cls,
        name=name,
        values_callable=lambda e: [m.value for m in e],
        create_type=False,
    )


classification_t = _pg_enum(Classification, "classification")
integrity_t = _pg_enum(Integrity, "integrity")
document_status_t = _pg_enum(DocumentStatus, "document_status")


def _uuid_pk() -> Mapped[uuid.UUID]:
    return mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )


def _created_at() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class Tenant(Base):
    __tablename__ = "tenants"

    id: Mapped[uuid.UUID] = _uuid_pk()
    slug: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = _created_at()


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        # Emails are unique per tenant, case-insensitively ("Maya@x.com" == "maya@x.com").
        Index(
            "uq_users_tenant_id_lower_email", "tenant_id", func.lower(text("email")), unique=True
        ),
        # Lets documents reference (owner_id, tenant_id) so an owner is always in the same tenant.
        UniqueConstraint("id", "tenant_id"),
        ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="RESTRICT"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    email: Mapped[str] = mapped_column(Text, nullable=False)
    display_name: Mapped[str] = mapped_column(Text, nullable=False)
    # TODO(phase-2): department and role become references/enums once the policy model exists.
    department: Mapped[str] = mapped_column(Text, nullable=False)
    role: Mapped[str] = mapped_column(Text, nullable=False)
    clearance: Mapped[Classification] = mapped_column(
        classification_t, nullable=False, server_default=Classification.PUBLIC.value
    )


class Document(Base):
    __tablename__ = "documents"
    __table_args__ = (
        UniqueConstraint("tenant_id", "sha256"),
        CheckConstraint("sha256 ~ '^[0-9a-f]{64}$'", name="sha256_hex"),
        CheckConstraint("size_bytes >= 0", name="size_nonnegative"),
        CheckConstraint("source_type IN ('pdf', 'csv')", name="source_type"),
        # Target of the datasets FK: a dataset is always in its document's tenant.
        UniqueConstraint("id", "tenant_id"),
        # Target of the chunks composite FK: chunk labels can never drift from the document.
        UniqueConstraint(
            "id",
            "tenant_id",
            "department",
            "classification",
            "integrity",
            name="uq_documents_id_labels",
        ),
        ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["owner_id", "tenant_id"], ["users.id", "users.tenant_id"], ondelete="RESTRICT"
        ),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    owner_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    source_type: Mapped[str] = mapped_column(Text, nullable=False)
    department: Mapped[str] = mapped_column(Text, nullable=False)
    classification: Mapped[Classification] = mapped_column(classification_t, nullable=False)
    integrity: Mapped[Integrity] = mapped_column(
        integrity_t, nullable=False, server_default=Integrity.UNTRUSTED.value
    )
    status: Mapped[DocumentStatus] = mapped_column(
        document_status_t, nullable=False, server_default=DocumentStatus.UPLOADED.value
    )
    sha256: Mapped[str] = mapped_column(Text, nullable=False)
    mime_type: Mapped[str] = mapped_column(Text, nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    storage_path: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = _created_at()
    # Set by the trg_documents_set_updated_at trigger on every UPDATE (migration 0002).
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        server_onupdate=FetchedValue(),
    )


class Chunk(Base):
    __tablename__ = "chunks"
    __table_args__ = (
        UniqueConstraint("document_id", "ordinal"),
        CheckConstraint("ordinal >= 0", name="ordinal_nonnegative"),
        CheckConstraint("char_start >= 0 AND char_end >= char_start", name="char_range"),
        ForeignKeyConstraint(
            ["document_id", "tenant_id", "department", "classification", "integrity"],
            [
                "documents.id",
                "documents.tenant_id",
                "documents.department",
                "documents.classification",
                "documents.integrity",
            ],
            name="fk_chunks_document_labels",
            onupdate="CASCADE",
            ondelete="CASCADE",
        ),
        Index(
            "ix_chunks_embedding_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
        Index("ix_chunks_tsv", "tsv", postgresql_using="gin"),
        Index(
            "ix_chunks_tenant_id_classification_department",
            "tenant_id",
            "classification",
            "department",
        ),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    document_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    # Copied from the document and kept in sync by the composite FK (ON UPDATE CASCADE).
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    department: Mapped[str] = mapped_column(Text, nullable=False)
    classification: Mapped[Classification] = mapped_column(classification_t, nullable=False)
    integrity: Mapped[Integrity] = mapped_column(integrity_t, nullable=False)
    ordinal: Mapped[int] = mapped_column(Integer, nullable=False)
    page: Mapped[int | None] = mapped_column(Integer, nullable=True)
    char_start: Mapped[int] = mapped_column(Integer, nullable=False)
    char_end: Mapped[int] = mapped_column(Integer, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    embedding: Mapped[Any | None] = mapped_column(Vector(EMBEDDING_DIM), nullable=True)
    tsv: Mapped[Any] = mapped_column(
        TSVECTOR, Computed("to_tsvector('english'::regconfig, text)", persisted=True)
    )


class Dataset(Base):
    """A CSV document's parsed table. Rows live in dataset_rows."""

    __tablename__ = "datasets"
    __table_args__ = (
        UniqueConstraint("document_id"),
        # Target of the dataset_rows FK: rows are always in their dataset's tenant.
        UniqueConstraint("id", "tenant_id"),
        CheckConstraint("row_count >= 0", name="row_count_nonnegative"),
        ForeignKeyConstraint(
            ["document_id", "tenant_id"],
            ["documents.id", "documents.tenant_id"],
            ondelete="CASCADE",
        ),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    document_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    columns: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    row_count: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = _created_at()


class DatasetRow(Base):
    __tablename__ = "dataset_rows"
    __table_args__ = (
        CheckConstraint("row_number >= 1", name="row_number_positive"),
        ForeignKeyConstraint(
            ["dataset_id", "tenant_id"],
            ["datasets.id", "datasets.tenant_id"],
            ondelete="CASCADE",
        ),
    )

    dataset_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    # 1-based data row number; the header row is not stored as a row.
    row_number: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    # Header name -> cell value.
    data: Mapped[dict[str, str]] = mapped_column(JSONB, nullable=False)


class AuditEvent(Base):
    """Append-only (trigger in migration 0002), hash-chained by domains.audit."""

    __tablename__ = "audit_events"
    __table_args__ = (Index("ix_audit_events_tenant_id_ts", "tenant_id", "ts"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    ts: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    # No FKs: audit rows must outlive the tenants, users and targets they describe.
    tenant_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    actor_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    action: Mapped[str] = mapped_column(Text, nullable=False)
    target_type: Mapped[str | None] = mapped_column(Text, nullable=True)
    target_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    decision: Mapped[str | None] = mapped_column(Text, nullable=True)
    request_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    details: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    prev_hash: Mapped[str | None] = mapped_column(Text, nullable=True)
    hash: Mapped[str] = mapped_column(Text, nullable=False)
