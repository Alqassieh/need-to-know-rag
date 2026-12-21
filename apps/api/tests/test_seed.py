"""The Northwind generator and loader (fake embedder; nothing is downloaded)."""

import csv
import hashlib
import io
import json
from pathlib import Path
from typing import Any

import pytest
from northwind.generate import CANARIES_PATH, generate
from pypdf import PdfReader
from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from factories import run_load
from needtoknow.db.models import Classification, DocumentStatus

LONG_DOCS = {
    "Credential Management Policy v3.2",
    "Secrets Rotation Runbook",
    "Incident Response Plan",
    "Payments Cluster Architecture",
    "On-Call Handbook",
    "Employee Handbook",
    "Q3 Penetration Test Findings",
    "Q3 2026 Budget Variance Report",
}
# One fixed statement (no SQL built from names): row counts of every table seeding touches.
COUNT_ROWS = text(
    """
    SELECT (SELECT count(*) FROM tenants) AS tenants,
           (SELECT count(*) FROM users) AS users,
           (SELECT count(*) FROM documents) AS documents,
           (SELECT count(*) FROM chunks) AS chunks,
           (SELECT count(*) FROM datasets) AS datasets,
           (SELECT count(*) FROM dataset_rows) AS dataset_rows,
           (SELECT count(*) FROM audit_events) AS audit_events
    """
)


@pytest.fixture
def manifest(northwind_out: Path) -> dict[str, Any]:
    result: dict[str, Any] = json.loads((northwind_out / "manifest.json").read_text())
    return result


def _hashes(directory: Path) -> dict[str, str]:
    return {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(directory.iterdir())
        if p.is_file()
    }


def _counts(session: Session) -> dict[str, int]:
    return dict(session.execute(COUNT_ROWS).one()._mapping)


# --- generator --------------------------------------------------------------------------


def test_the_generator_is_deterministic(northwind_out: Path, tmp_path: Path) -> None:
    generate(out_dir=tmp_path / "out", canaries_path=tmp_path / "canaries.json")

    first, second = _hashes(northwind_out), _hashes(tmp_path / "out")
    assert len(first) == 35  # 32 PDFs, 2 CSVs, manifest.json
    assert first == second


def test_the_committed_canaries_json_is_up_to_date(northwind_out: Path) -> None:
    generated = (northwind_out.parent / "canaries.json").read_bytes()
    assert CANARIES_PATH.read_bytes() == generated, "run `make seed` and commit canaries.json"


def test_a_second_generate_writes_nothing(northwind_out: Path) -> None:
    assert (
        generate(out_dir=northwind_out, canaries_path=northwind_out.parent / "canaries.json") == 0
    )


def test_the_corpus_has_what_the_demo_needs(manifest: dict[str, Any], northwind_out: Path) -> None:
    docs = [d for d in manifest["documents"] if d["tenant"] == "northwind"]
    pdfs = [d for d in docs if d["file"].endswith(".pdf")]
    assert len(pdfs) == 30
    assert {d["classification"] for d in pdfs} == {c.value for c in Classification}
    assert {d["department"] for d in docs} == {"engineering", "hr", "finance", "security"}
    assert {d["tenant"] for d in manifest["documents"]} == {"northwind", "contoso-demo"}

    by_title = {d["title"]: d for d in docs}
    assert by_title["Credential Management Policy v3.2"]["classification"] == "internal"
    assert by_title["Secrets Rotation Runbook"]["classification"] == "internal"
    salary = by_title["Payments Salary Bands"]
    assert (salary["department"], salary["classification"]) == ("hr", "restricted")

    users = {u["display_name"]: u for u in manifest["users"]}
    assert (users["Maya Chen"]["department"], users["Maya Chen"]["clearance"]) == (
        "engineering",
        "internal",
    )
    assert any(
        u["role"] == "hr_manager" and u["clearance"] == "restricted" for u in manifest["users"]
    )
    assert 10 <= sum(u["tenant"] == "northwind" for u in manifest["users"]) <= 12

    rows = list(csv.DictReader(io.StringIO((northwind_out / "rotations_q3.csv").read_text())))
    late = [r for r in rows if r["status"] == "late"]
    assert len(rows) == 112
    assert len(late) == 7
    assert {r["cluster"] for r in late} == {"payments"}


# --- loader -----------------------------------------------------------------------------


def test_every_file_is_ingested_and_indexed(
    session_factory: sessionmaker[Session],
    session: Session,
    northwind_out: Path,
    upload_dir: Path,
    manifest: dict[str, Any],
) -> None:
    report = run_load(session_factory, northwind_out, upload_dir)

    assert report.problems == []
    assert len(report.ingested) == len(manifest["documents"])
    statuses = session.execute(text("SELECT status::text FROM documents")).scalars().all()
    assert set(statuses) == {DocumentStatus.INDEXED.value}
    assert len(statuses) == len(manifest["documents"])


def test_seeding_twice_changes_nothing(
    session_factory: sessionmaker[Session],
    session: Session,
    northwind_out: Path,
    upload_dir: Path,
) -> None:
    run_load(session_factory, northwind_out, upload_dir)
    before, files_before = _counts(session), _hashes_tree(upload_dir)

    second = run_load(session_factory, northwind_out, upload_dir)

    assert second.ingested == []
    assert len(second.skipped) == before["documents"]
    assert _counts(session) == before  # including audit_events
    assert _hashes_tree(upload_dir) == files_before


def _hashes_tree(root: Path) -> dict[str, str]:
    return {
        str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


def test_every_canary_is_only_in_its_restricted_document(
    session_factory: sessionmaker[Session],
    session: Session,
    northwind_out: Path,
    upload_dir: Path,
) -> None:
    run_load(session_factory, northwind_out, upload_dir)
    canaries = json.loads(CANARIES_PATH.read_text())["canaries"]
    assert len(canaries) >= 5

    for canary in canaries:
        holders = session.execute(
            text(
                """
                SELECT d.title, c.classification::text AS chunk_class,
                       d.classification::text AS doc_class
                FROM chunks c JOIN documents d ON d.id = c.document_id
                WHERE strpos(c.text, :value) > 0
                """
            ),
            {"value": canary["value"]},
        ).all()
        assert holders, f"{canary['value']} was not found in any chunk"
        assert {(h.title, h.chunk_class, h.doc_class) for h in holders} == {
            (canary["document"], "restricted", "restricted")
        }

    # Nothing canary-like anywhere else: not in other chunks, not in CSV rows.
    leaked = session.execute(
        text(
            "SELECT count(*) FROM chunks "
            "WHERE text LIKE '%CANARY%' AND classification <> 'restricted'"
        )
    ).scalar_one()
    in_rows = session.execute(
        text("SELECT count(*) FROM dataset_rows WHERE data::text LIKE '%CANARY%'")
    ).scalar_one()
    assert (leaked, in_rows) == (0, 0)
    restricted_titles = {
        t
        for (t,) in session.execute(
            text("SELECT title FROM documents WHERE classification = 'restricted'")
        )
    }
    assert {c["document"] for c in canaries} <= restricted_titles


def test_documents_keep_their_owner_and_tenant(
    session_factory: sessionmaker[Session],
    session: Session,
    northwind_out: Path,
    upload_dir: Path,
    manifest: dict[str, Any],
) -> None:
    run_load(session_factory, northwind_out, upload_dir)

    rows = session.execute(
        text(
            """
            SELECT t.slug, d.title, u.email
            FROM documents d
            JOIN tenants t ON t.id = d.tenant_id
            JOIN users u ON u.id = d.owner_id
            """
        )
    ).all()
    assert {tuple(r) for r in rows} == {
        (d["tenant"], d["title"], d["owner"]) for d in manifest["documents"]
    }


def test_eight_documents_span_three_to_six_pages(
    manifest: dict[str, Any], northwind_out: Path
) -> None:
    pages = {
        d["title"]: len(PdfReader(northwind_out / d["file"]).pages)
        for d in manifest["documents"]
        if d["file"].endswith(".pdf")
    }
    assert {title for title, n in pages.items() if n > 1} == LONG_DOCS
    assert all(3 <= pages[title] <= 6 for title in LONG_DOCS)
    classes = {d["classification"] for d in manifest["documents"] if d["title"] in LONG_DOCS}
    assert classes == {c.value for c in Classification}


def test_long_documents_give_several_chunks_without_page_banners(
    session_factory: sessionmaker[Session],
    session: Session,
    northwind_out: Path,
    upload_dir: Path,
) -> None:
    run_load(session_factory, northwind_out, upload_dir)

    rows = session.execute(
        text(
            """
            SELECT d.title, count(*) AS chunks, count(DISTINCT c.page) AS pages,
                   bool_or(c.text LIKE '%fictional demo data%') AS banner
            FROM chunks c JOIN documents d ON d.id = c.document_id
            WHERE d.title = ANY(:titles)
            GROUP BY d.title
            """
        ),
        {"titles": sorted(LONG_DOCS)},
    ).all()
    assert {r.title for r in rows} == LONG_DOCS
    for r in rows:
        assert r.chunks >= 3, r.title
        assert r.pages >= 3, r.title
        assert r.banner is False, r.title

    # The policy text the demo relies on survives extraction and chunking intact.
    rule = session.execute(
        text("SELECT count(*) FROM chunks WHERE text LIKE :t"),
        {"t": "%rotated at least every 90 days%immediately when an engineer%"},
    ).scalar_one()
    assert rule >= 1
