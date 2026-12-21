"""Load the generated Northwind corpus through the real ingestion pipeline.

Tenants and users are upserted; every file goes through accept_upload and then
ingest_document, never by inserting rows directly. A file whose content is already
stored for its tenant is skipped before anything is called, so a second run writes
nothing: no rows and no audit events.

Reads only out/manifest.json and the files next to it (no reportlab needed), so it can
run inside the worker container: `make seed` does that.
"""

import hashlib
import json
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from needtoknow.config import get_settings
from needtoknow.db.models import Classification, Document, DocumentStatus, Tenant, User
from needtoknow.db.session import make_engine, make_session_factory
from needtoknow.domains.ingestion.embedder import Embedder, make_embedder
from needtoknow.domains.ingestion.pipeline import ingest_document
from needtoknow.domains.ingestion.upload import Uploader, accept_upload

OUT_DIR = Path(__file__).resolve().parent / "out"

SessionFactory = Callable[[], Session]


@dataclass
class LoadReport:
    ingested: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)  # files not indexed


def _upsert_identities(session: Session, manifest: dict[str, Any]) -> None:
    for t in manifest["tenants"]:
        session.execute(
            insert(Tenant)
            .values(slug=t["slug"], name=t["name"])
            .on_conflict_do_nothing(index_elements=["slug"])
        )
    tenant_ids = dict(session.execute(select(Tenant.slug, Tenant.id)).tuples().all())
    for u in manifest["users"]:
        session.execute(
            insert(User)
            .values(
                tenant_id=tenant_ids[u["tenant"]],
                email=u["email"],
                display_name=u["display_name"],
                department=u["department"],
                role=u["role"],
                clearance=Classification(u["clearance"]),
            )
            .on_conflict_do_nothing()
        )


def _uploader(session: Session, tenant_slug: str, email: str) -> Uploader:
    tenant = session.scalars(select(Tenant).where(Tenant.slug == tenant_slug)).one()
    user_id = session.scalars(
        select(User.id).where(User.tenant_id == tenant.id, func.lower(User.email) == email.lower())
    ).one()
    return Uploader(tenant_id=tenant.id, tenant_slug=tenant.slug, user_id=user_id)


def load(
    session_factory: SessionFactory,
    *,
    seed_dir: Path,
    upload_dir: Path,
    max_upload_bytes: int,
    embedder: Embedder,
    log: Callable[[str], None] = print,
) -> LoadReport:
    manifest = json.loads((seed_dir / "manifest.json").read_text(encoding="utf-8"))
    report = LoadReport()

    with session_factory() as session, session.begin():
        _upsert_identities(session, manifest)

    for entry in manifest["documents"]:
        path = seed_dir / entry["file"]
        data = path.read_bytes()
        sha256 = hashlib.sha256(data).hexdigest()
        if sha256 != entry["sha256"]:
            raise RuntimeError(f"{entry['file']} does not match manifest.json; regenerate")

        with session_factory() as session, session.begin():
            uploader = _uploader(session, entry["tenant"], entry["owner"])
            existing = session.scalars(
                select(Document).where(
                    Document.tenant_id == uploader.tenant_id, Document.sha256 == sha256
                )
            ).one_or_none()
            if existing is not None:
                document = existing
            else:
                with path.open("rb") as src:
                    document = accept_upload(
                        session,
                        uploader=uploader,
                        src=src,
                        filename=entry["file"],
                        title=entry["title"],
                        department=entry["department"],
                        classification=Classification(entry["classification"]),
                        upload_dir=upload_dir,
                        max_bytes=max_upload_bytes,
                    ).document
            document_id, status = document.id, document.status

        if existing is not None and status is not DocumentStatus.UPLOADED:
            report.skipped.append(entry["file"])
            continue
        # New, or uploaded by an earlier run that stopped before ingesting it.
        final = ingest_document(
            session_factory, document_id=document_id, upload_dir=upload_dir, embedder=embedder
        )
        report.ingested.append(entry["file"])
        if final is not DocumentStatus.INDEXED:
            report.problems.append(f"{entry['file']}: {final.value}")
        log(f"  {final.value:<11} {entry['tenant']}/{entry['file']}")
    return report


def main() -> int:
    settings = get_settings()
    if settings.app_env == "prod":
        print("Refusing to seed demo data with APP_ENV=prod.", file=sys.stderr)
        return 2
    if not (OUT_DIR / "manifest.json").exists():
        print("No generated files: run `make seed` (it generates them first).", file=sys.stderr)
        return 1
    engine = make_engine(settings.database_url)
    try:
        report = load(
            make_session_factory(engine),
            seed_dir=OUT_DIR,
            upload_dir=settings.upload_dir,
            max_upload_bytes=settings.max_upload_bytes,
            embedder=make_embedder(settings),
        )
    finally:
        engine.dispose()
    print(f"northwind seed: {len(report.ingested)} ingested, {len(report.skipped)} already present")
    for problem in report.problems:
        print(f"  not indexed: {problem}", file=sys.stderr)
    return 1 if report.problems else 0


if __name__ == "__main__":
    sys.exit(main())
