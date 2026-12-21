"""Ingestion: updated_at trigger, source_type check, datasets, append-only audit log.

Revision ID: 0002_ingestion
Revises: 0001_initial
Create Date: 2026-12-21
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0002_ingestion"
down_revision: str | None = "0001_initial"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# TODO(phase-2): Row-Level Security on datasets and dataset_rows (tenant policies).

UPGRADE = [
    # --- documents ------------------------------------------------------------------
    """
    CREATE FUNCTION set_updated_at() RETURNS trigger
    LANGUAGE plpgsql AS $$
    BEGIN
        NEW.updated_at := now();
        RETURN NEW;
    END
    $$
    """,
    """CREATE TRIGGER trg_documents_set_updated_at
        BEFORE UPDATE ON documents
        FOR EACH ROW EXECUTE FUNCTION set_updated_at()""",
    """ALTER TABLE documents ADD CONSTRAINT ck_documents_source_type
        CHECK (source_type IN ('pdf', 'csv'))""",
    # Target of the datasets FK, so a dataset is always in its document's tenant.
    "ALTER TABLE documents ADD CONSTRAINT uq_documents_id_tenant_id UNIQUE (id, tenant_id)",
    # --- datasets (CSV files) ---------------------------------------------------------
    """
    CREATE TABLE datasets (
        id           uuid        NOT NULL DEFAULT gen_random_uuid(),
        tenant_id    uuid        NOT NULL,
        document_id  uuid        NOT NULL,
        columns      jsonb       NOT NULL,
        row_count    integer     NOT NULL,
        created_at   timestamptz NOT NULL DEFAULT now(),
        CONSTRAINT pk_datasets PRIMARY KEY (id),
        CONSTRAINT uq_datasets_document_id UNIQUE (document_id),
        -- Target of the dataset_rows FK, so rows are always in their dataset's tenant.
        CONSTRAINT uq_datasets_id_tenant_id UNIQUE (id, tenant_id),
        CONSTRAINT ck_datasets_row_count_nonnegative CHECK (row_count >= 0),
        CONSTRAINT fk_datasets_document_id_tenant_id_documents
            FOREIGN KEY (document_id, tenant_id)
            REFERENCES documents (id, tenant_id) ON DELETE CASCADE
    )
    """,
    """
    CREATE TABLE dataset_rows (
        dataset_id  uuid    NOT NULL,
        tenant_id   uuid    NOT NULL,
        row_number  integer NOT NULL,
        data        jsonb   NOT NULL,
        CONSTRAINT pk_dataset_rows PRIMARY KEY (dataset_id, row_number),
        CONSTRAINT ck_dataset_rows_row_number_positive CHECK (row_number >= 1),
        CONSTRAINT fk_dataset_rows_dataset_id_tenant_id_datasets
            FOREIGN KEY (dataset_id, tenant_id)
            REFERENCES datasets (id, tenant_id) ON DELETE CASCADE
    )
    """,
    # --- audit_events: append-only ----------------------------------------------------
    """
    CREATE FUNCTION audit_events_append_only() RETURNS trigger
    LANGUAGE plpgsql AS $$
    BEGIN
        RAISE EXCEPTION 'audit_events is append-only: % is not allowed', TG_OP
            USING ERRCODE = 'insufficient_privilege';
    END
    $$
    """,
    """CREATE TRIGGER trg_audit_events_append_only
        BEFORE UPDATE OR DELETE ON audit_events
        FOR EACH ROW EXECUTE FUNCTION audit_events_append_only()""",
    """CREATE TRIGGER trg_audit_events_no_truncate
        BEFORE TRUNCATE ON audit_events
        FOR EACH STATEMENT EXECUTE FUNCTION audit_events_append_only()""",
]

DOWNGRADE = [
    "DROP TRIGGER IF EXISTS trg_audit_events_no_truncate ON audit_events",
    "DROP TRIGGER IF EXISTS trg_audit_events_append_only ON audit_events",
    "DROP FUNCTION IF EXISTS audit_events_append_only()",
    "DROP TABLE IF EXISTS dataset_rows",
    "DROP TABLE IF EXISTS datasets",
    "ALTER TABLE documents DROP CONSTRAINT IF EXISTS uq_documents_id_tenant_id",
    "ALTER TABLE documents DROP CONSTRAINT IF EXISTS ck_documents_source_type",
    "DROP TRIGGER IF EXISTS trg_documents_set_updated_at ON documents",
    "DROP FUNCTION IF EXISTS set_updated_at()",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
