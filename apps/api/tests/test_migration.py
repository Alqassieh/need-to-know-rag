import uuid
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import IntegrityError

EXPECTED_TABLES = {
    "tenants",
    "users",
    "documents",
    "chunks",
    "audit_events",
    "datasets",
    "dataset_rows",
}
EXPECTED_ENUMS = {
    "classification": ["public", "internal", "confidential", "restricted"],
    "integrity": ["trusted", "untrusted"],
    "document_status": ["uploaded", "scanning", "quarantined", "approved", "indexed", "failed"],
}
EXPECTED_CHUNK_INDEXES = {
    "ix_chunks_embedding_hnsw": "USING hnsw (embedding vector_cosine_ops)",
    "ix_chunks_tsv": "USING gin (tsv)",
    "ix_chunks_tenant_id_classification_department": (
        "USING btree (tenant_id, classification, department)"
    ),
}


def test_migration_creates_every_table(db: Connection) -> None:
    rows = db.execute(text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")).scalars()
    assert set(rows) >= EXPECTED_TABLES


def test_migration_creates_every_enum_with_values_in_order(db: Connection) -> None:
    rows = db.execute(
        text(
            """
            SELECT t.typname, array_agg(e.enumlabel ORDER BY e.enumsortorder)
            FROM pg_type t JOIN pg_enum e ON e.enumtypid = t.oid
            GROUP BY t.typname
            """
        )
    ).all()
    assert {name: list(labels) for name, labels in rows} == EXPECTED_ENUMS


def test_migration_creates_chunk_indexes(db: Connection) -> None:
    result = db.execute(
        text("SELECT indexname, indexdef FROM pg_indexes WHERE tablename = 'chunks'")
    )
    rows: dict[str, str] = {name: definition for name, definition in result}
    for name, fragment in EXPECTED_CHUNK_INDEXES.items():
        assert name in rows
        assert fragment in rows[name]


def test_alembic_version_is_head(db: Connection) -> None:
    assert db.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == (
        "0002_ingestion"
    )


# --- label consistency between documents and chunks ---------------------------------


def _seed_document(db: Connection) -> dict[str, Any]:
    tenant_id = db.execute(
        text("INSERT INTO tenants (slug, name) VALUES ('acme', 'Acme') RETURNING id")
    ).scalar_one()
    owner_id = db.execute(
        text(
            """
            INSERT INTO users (tenant_id, email, display_name, department, role, clearance)
            VALUES (:t, 'a@acme.test', 'Alice', 'finance', 'analyst', 'confidential')
            RETURNING id
            """
        ),
        {"t": tenant_id},
    ).scalar_one()
    doc_id = db.execute(
        text(
            """
            INSERT INTO documents (tenant_id, owner_id, title, source_type, department,
                                   classification, integrity, sha256, mime_type,
                                   size_bytes, storage_path)
            VALUES (:t, :o, 'Q3 report', 'pdf', 'finance', 'internal', 'trusted',
                    :sha, 'application/pdf', 1024, 'acme/q3.pdf')
            RETURNING id
            """
        ),
        {"t": tenant_id, "o": owner_id, "sha": "a" * 64},
    ).scalar_one()
    for ordinal in range(2):
        db.execute(
            text(
                """
                INSERT INTO chunks (document_id, tenant_id, department, classification,
                                    integrity, ordinal, char_start, char_end, text)
                VALUES (:d, :t, 'finance', 'internal', 'trusted', :n, 0, 10, 'revenue up')
                """
            ),
            {"d": doc_id, "t": tenant_id, "n": ordinal},
        )
    return {"tenant_id": tenant_id, "doc_id": doc_id}


def test_reclassifying_a_document_updates_its_chunks(db: Connection) -> None:
    seeded = _seed_document(db)

    db.execute(
        text(
            """
            UPDATE documents
            SET classification = 'restricted', department = 'legal', integrity = 'untrusted'
            WHERE id = :d
            """
        ),
        {"d": seeded["doc_id"]},
    )

    labels = db.execute(
        text(
            "SELECT DISTINCT department, classification::text, integrity::text "
            "FROM chunks WHERE document_id = :d"
        ),
        {"d": seeded["doc_id"]},
    ).all()
    assert [tuple(r) for r in labels] == [("legal", "restricted", "untrusted")]


def test_chunk_with_labels_different_from_document_is_rejected(db: Connection) -> None:
    seeded = _seed_document(db)

    with pytest.raises(IntegrityError, match="fk_chunks_document_labels"), db.begin_nested():
        db.execute(
            text(
                """
                INSERT INTO chunks (document_id, tenant_id, department, classification,
                                    integrity, ordinal, char_start, char_end, text)
                VALUES (:d, :t, 'finance', 'public', 'trusted', 99, 0, 1, 'x')
                """
            ),
            {"d": seeded["doc_id"], "t": seeded["tenant_id"]},
        )


def test_deleting_a_document_deletes_its_chunks(db: Connection) -> None:
    seeded = _seed_document(db)

    db.execute(text("DELETE FROM documents WHERE id = :d"), {"d": seeded["doc_id"]})

    remaining = db.execute(
        text("SELECT count(*) FROM chunks WHERE document_id = :d"), {"d": seeded["doc_id"]}
    ).scalar_one()
    assert remaining == 0


def test_updating_a_document_bumps_updated_at(db: Connection) -> None:
    seeded = _seed_document(db)
    db.execute(text("ALTER TABLE documents DISABLE TRIGGER trg_documents_set_updated_at"))
    db.execute(
        text("UPDATE documents SET updated_at = '2000-01-01' WHERE id = :d"),
        {"d": seeded["doc_id"]},
    )
    db.execute(text("ALTER TABLE documents ENABLE TRIGGER trg_documents_set_updated_at"))

    # A plain SQL update (no ORM involved) still sets updated_at.
    db.execute(
        text("UPDATE documents SET title = 'Q3 final' WHERE id = :d"), {"d": seeded["doc_id"]}
    )

    updated_at = db.execute(
        text("SELECT updated_at > '2001-01-01' FROM documents WHERE id = :d"),
        {"d": seeded["doc_id"]},
    ).scalar_one()
    assert updated_at is True


def test_source_type_must_be_pdf_or_csv(db: Connection) -> None:
    seeded = _seed_document(db)

    with pytest.raises(IntegrityError, match="ck_documents_source_type"), db.begin_nested():
        db.execute(
            text("UPDATE documents SET source_type = 'docx' WHERE id = :d"),
            {"d": seeded["doc_id"]},
        )


def test_ids_default_to_server_generated_uuids(db: Connection) -> None:
    tenant_id = db.execute(
        text("INSERT INTO tenants (slug, name) VALUES ('uuidcheck', 'U') RETURNING id")
    ).scalar_one()
    assert isinstance(tenant_id, uuid.UUID)


# --- users ------------------------------------------------------------------------------


def test_emails_differing_only_by_case_conflict_within_a_tenant(db: Connection) -> None:
    tenant_id = db.execute(
        text("INSERT INTO tenants (slug, name) VALUES ('casecheck', 'C') RETURNING id")
    ).scalar_one()
    insert_user = text(
        """
        INSERT INTO users (tenant_id, email, display_name, department, role)
        VALUES (:t, :email, 'Maya', 'finance', 'analyst')
        """
    )
    db.execute(insert_user, {"t": tenant_id, "email": "Maya@x.com"})

    with (
        pytest.raises(IntegrityError, match="uq_users_tenant_id_lower_email"),
        db.begin_nested(),
    ):
        db.execute(insert_user, {"t": tenant_id, "email": "maya@x.com"})


# --- downgrade -> upgrade round trip ----------------------------------------------------

_SCHEMA_SNAPSHOT = """
    SELECT 'table', tablename, '' FROM pg_tables WHERE schemaname = 'public'
    UNION ALL
    SELECT 'index', indexname, indexdef FROM pg_indexes WHERE schemaname = 'public'
    UNION ALL
    SELECT 'constraint', conname, pg_get_constraintdef(oid)
      FROM pg_constraint WHERE connamespace = 'public'::regnamespace
    UNION ALL
    SELECT 'column', table_name || '.' || column_name,
           concat_ws(' ', data_type, udt_name, is_nullable, column_default, generation_expression)
      FROM information_schema.columns WHERE table_schema = 'public'
    UNION ALL
    SELECT 'enum', t.typname, string_agg(e.enumlabel, ',' ORDER BY e.enumsortorder)
      FROM pg_type t JOIN pg_enum e ON e.enumtypid = t.oid GROUP BY t.typname
"""


def _schema(engine: Engine) -> set[tuple[str, str, str]]:
    with engine.connect() as conn:
        return {(k, n, d) for k, n, d in conn.execute(text(_SCHEMA_SNAPSHOT))}


def test_downgrade_to_base_then_upgrade_restores_the_same_schema(
    engine: Engine, alembic_config: Config
) -> None:
    before = _schema(engine)
    try:
        command.downgrade(alembic_config, "base")

        after_downgrade = {(kind, name) for kind, name, _ in _schema(engine)}
        app_tables = {("table", t) for t in EXPECTED_TABLES}
        app_enums = {("enum", e) for e in EXPECTED_ENUMS}
        assert not after_downgrade & (app_tables | app_enums)
    finally:
        # Always leave the shared test database at head for the other tests.
        command.upgrade(alembic_config, "head")

    assert _schema(engine) == before
