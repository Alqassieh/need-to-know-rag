"""Initial schema: tenants, users, documents, chunks, audit_events.

Revision ID: 0001_initial
Revises:
Create Date: 2026-12-21
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0001_initial"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# TODO(phase-2): enable Row-Level Security on every tenant-scoped table
# (tenants, users, documents, chunks, audit_events) with tenant/clearance policies.

UPGRADE = [
    # gen_random_uuid() is built in since PG13; pgvector provides the vector type.
    "CREATE EXTENSION IF NOT EXISTS vector",
    "CREATE TYPE classification AS ENUM ('public', 'internal', 'confidential', 'restricted')",
    "CREATE TYPE integrity AS ENUM ('trusted', 'untrusted')",
    """CREATE TYPE document_status AS ENUM
        ('uploaded', 'scanning', 'quarantined', 'approved', 'indexed', 'failed')""",
    """
    CREATE TABLE tenants (
        id          uuid        NOT NULL DEFAULT gen_random_uuid(),
        slug        text        NOT NULL,
        name        text        NOT NULL,
        created_at  timestamptz NOT NULL DEFAULT now(),
        CONSTRAINT pk_tenants PRIMARY KEY (id),
        CONSTRAINT uq_tenants_slug UNIQUE (slug)
    )
    """,
    """
    CREATE TABLE users (
        id            uuid           NOT NULL DEFAULT gen_random_uuid(),
        tenant_id     uuid           NOT NULL,
        email         text           NOT NULL,
        display_name  text           NOT NULL,
        department    text           NOT NULL,  -- TODO(phase-2): reference/enum
        role          text           NOT NULL,  -- TODO(phase-2): reference/enum
        clearance     classification NOT NULL DEFAULT 'public',
        CONSTRAINT pk_users PRIMARY KEY (id),
        CONSTRAINT uq_users_id_tenant_id UNIQUE (id, tenant_id),
        CONSTRAINT fk_users_tenant_id_tenants FOREIGN KEY (tenant_id)
            REFERENCES tenants (id) ON DELETE RESTRICT
    )
    """,
    # Emails are unique per tenant, case-insensitively ("Maya@x.com" == "maya@x.com").
    "CREATE UNIQUE INDEX uq_users_tenant_id_lower_email ON users (tenant_id, lower(email))",
    """
    CREATE TABLE documents (
        id              uuid            NOT NULL DEFAULT gen_random_uuid(),
        tenant_id       uuid            NOT NULL,
        owner_id        uuid            NOT NULL,
        title           text            NOT NULL,
        source_type     text            NOT NULL,
        department      text            NOT NULL,
        classification  classification  NOT NULL,
        integrity       integrity       NOT NULL DEFAULT 'untrusted',
        status          document_status NOT NULL DEFAULT 'uploaded',
        sha256          text            NOT NULL,
        mime_type       text            NOT NULL,
        size_bytes      bigint          NOT NULL,
        storage_path    text            NOT NULL,
        created_at      timestamptz     NOT NULL DEFAULT now(),
        updated_at      timestamptz     NOT NULL DEFAULT now(),
        CONSTRAINT pk_documents PRIMARY KEY (id),
        CONSTRAINT uq_documents_tenant_id_sha256 UNIQUE (tenant_id, sha256),
        -- Target of the chunks composite FK, so chunk labels can never drift.
        CONSTRAINT uq_documents_id_labels
            UNIQUE (id, tenant_id, department, classification, integrity),
        CONSTRAINT ck_documents_sha256_hex CHECK (sha256 ~ '^[0-9a-f]{64}$'),
        CONSTRAINT ck_documents_size_nonnegative CHECK (size_bytes >= 0),
        CONSTRAINT fk_documents_tenant_id_tenants FOREIGN KEY (tenant_id)
            REFERENCES tenants (id) ON DELETE RESTRICT,
        -- The owner must belong to the same tenant as the document.
        CONSTRAINT fk_documents_owner_id_tenant_id_users FOREIGN KEY (owner_id, tenant_id)
            REFERENCES users (id, tenant_id) ON DELETE RESTRICT
    )
    """,
    """
    CREATE TABLE chunks (
        id              uuid           NOT NULL DEFAULT gen_random_uuid(),
        document_id     uuid           NOT NULL,
        tenant_id       uuid           NOT NULL,
        department      text           NOT NULL,
        classification  classification NOT NULL,
        integrity       integrity      NOT NULL,
        ordinal         integer        NOT NULL,
        page            integer,
        char_start      integer        NOT NULL,
        char_end        integer        NOT NULL,
        text            text           NOT NULL,
        embedding       vector(384),
        tsv             tsvector
                        GENERATED ALWAYS AS (to_tsvector('english'::regconfig, text)) STORED,
        CONSTRAINT pk_chunks PRIMARY KEY (id),
        CONSTRAINT uq_chunks_document_id_ordinal UNIQUE (document_id, ordinal),
        CONSTRAINT ck_chunks_ordinal_nonnegative CHECK (ordinal >= 0),
        CONSTRAINT ck_chunks_char_range CHECK (char_start >= 0 AND char_end >= char_start),
        -- Labels are copied from the document; this FK keeps them identical:
        -- reclassifying a document cascades to its chunks, mismatched inserts fail.
        CONSTRAINT fk_chunks_document_labels
            FOREIGN KEY (document_id, tenant_id, department, classification, integrity)
            REFERENCES documents (id, tenant_id, department, classification, integrity)
            ON UPDATE CASCADE ON DELETE CASCADE
    )
    """,
    """CREATE INDEX ix_chunks_embedding_hnsw ON chunks
        USING hnsw (embedding vector_cosine_ops)""",
    "CREATE INDEX ix_chunks_tsv ON chunks USING gin (tsv)",
    """CREATE INDEX ix_chunks_tenant_id_classification_department
        ON chunks (tenant_id, classification, department)""",
    """
    CREATE TABLE audit_events (
        id           bigserial   NOT NULL,
        ts           timestamptz NOT NULL DEFAULT now(),
        tenant_id    uuid,
        actor_id     uuid,
        action       text        NOT NULL,
        target_type  text,
        target_id    text,
        decision     text,
        request_id   text,
        details      jsonb       NOT NULL DEFAULT '{}'::jsonb,
        prev_hash    text,
        hash         text        NOT NULL,
        CONSTRAINT pk_audit_events PRIMARY KEY (id)
    )
    """,
    "CREATE INDEX ix_audit_events_tenant_id_ts ON audit_events (tenant_id, ts)",
    # TODO(phase-3): append-only trigger (block UPDATE/DELETE) and hash-chain verification.
]

DOWNGRADE = [
    "DROP TABLE IF EXISTS audit_events",
    "DROP TABLE IF EXISTS chunks",
    "DROP TABLE IF EXISTS documents",
    "DROP TABLE IF EXISTS users",
    "DROP TABLE IF EXISTS tenants",
    "DROP TYPE IF EXISTS document_status",
    "DROP TYPE IF EXISTS integrity",
    "DROP TYPE IF EXISTS classification",
    # The vector extension is left installed: other database objects may depend on it.
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
