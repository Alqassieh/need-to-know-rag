"""Accept an upload: validate, deduplicate, store, and create the document row."""

import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, BinaryIO

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from needtoknow.db.models import Classification, Document, DocumentStatus
from needtoknow.domains.audit import append_event
from needtoknow.domains.ingestion import storage
from needtoknow.domains.ingestion.validation import (
    MIME_TYPES,
    UploadRejectedError,
    claimed_type,
    stage_upload,
    validate_content,
)


@dataclass(frozen=True)
class Uploader:
    """Who is uploading, and into which tenant."""

    tenant_id: uuid.UUID
    tenant_slug: str
    user_id: uuid.UUID


@dataclass(frozen=True)
class UploadResult:
    document: Document
    created: bool  # False: the same file already existed in this tenant


def _find_existing(session: Session, tenant_id: uuid.UUID, sha256: str) -> Document | None:
    return session.scalars(
        select(Document).where(Document.tenant_id == tenant_id, Document.sha256 == sha256)
    ).one_or_none()


def accept_upload(
    session: Session,
    *,
    uploader: Uploader,
    src: BinaryIO,
    filename: str | None,
    title: str,
    department: str,
    classification: Classification,
    upload_dir: Path,
    max_bytes: int,
    request_id: str | None = None,
) -> UploadResult:
    """Works in the caller's transaction; the caller commits.

    On rejection an audit event is added to the session and UploadRejectedError is re-raised:
    the caller should still commit so the rejection is recorded.
    """

    def audit(action: str, decision: str, target_id: str | None = None, **details: Any) -> None:
        append_event(
            session,
            action=action,
            tenant_id=uploader.tenant_id,
            actor_id=uploader.user_id,
            target_type="document",
            target_id=target_id,
            decision=decision,
            request_id=request_id,
            details=details,
        )

    try:
        claimed = claimed_type(filename)
        staged = stage_upload(src, storage.staging_dir(upload_dir), max_bytes)
        try:
            validate_content(staged.path, claimed)
        except BaseException:
            staged.path.unlink(missing_ok=True)
            raise
    except UploadRejectedError as exc:
        audit("document.upload_rejected", "deny", reason=exc.reason)
        raise

    existing = _find_existing(session, uploader.tenant_id, staged.sha256)
    if existing is not None:
        # TODO(phase-2): duplicate returns existing doc metadata even if the uploader cannot
        # read it (existence oracle); return it only if the reference monitor allows read,
        # otherwise a generic response.
        staged.path.unlink(missing_ok=True)
        audit("document.upload_duplicate", "allow", str(existing.id))
        return UploadResult(document=existing, created=False)

    stored_path = storage.relative_path(uploader.tenant_slug, staged.sha256, claimed)
    # Content-addressed, so a file left behind by a failed commit is harmless and is
    # reused by the next upload of the same content.
    # TODO(phase-3): sweep stored files that no document references.
    storage.store(staged.path, upload_dir, stored_path)

    document = Document(
        tenant_id=uploader.tenant_id,
        owner_id=uploader.user_id,
        title=title,
        source_type=claimed.value,
        department=department,
        classification=classification,
        status=DocumentStatus.UPLOADED,
        sha256=staged.sha256,
        mime_type=MIME_TYPES[claimed],
        size_bytes=staged.size,
        storage_path=stored_path,
    )
    try:
        with session.begin_nested():
            session.add(document)
            session.flush()
    except IntegrityError:
        # A concurrent upload of the same file won the race: return its document.
        existing = _find_existing(session, uploader.tenant_id, staged.sha256)
        if existing is None:
            raise
        return UploadResult(document=existing, created=False)

    audit(
        "document.uploaded",
        "allow",
        str(document.id),
        source_type=claimed.value,
        size_bytes=staged.size,
    )
    return UploadResult(document=document, created=True)
