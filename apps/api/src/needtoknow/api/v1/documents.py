"""Document upload and status."""

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, StringConstraints
from sqlalchemy import select
from sqlalchemy.orm import Session

from needtoknow.api.identity import get_identity
from needtoknow.config import Settings
from needtoknow.db.models import Classification, Document, DocumentStatus, Integrity
from needtoknow.db.session import get_session
from needtoknow.domains.ingestion.upload import Uploader, UploadResult, accept_upload
from needtoknow.domains.ingestion.validation import FileTooLargeError, UploadRejectedError
from needtoknow.errors import PROBLEM_JSON, ProblemResponse, problem
from needtoknow.jobs import Enqueuer, get_enqueuer

router = APIRouter(prefix="/documents", tags=["documents"])

# Room for the multipart boundaries and the other form fields.
_MULTIPART_OVERHEAD = 64 * 1024

Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
Department = Annotated[
    str,
    StringConstraints(strip_whitespace=True, to_lower=True, pattern=r"^[a-z0-9][a-z0-9_-]{0,63}$"),
]


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    title: str
    source_type: str
    department: str
    classification: Classification
    integrity: Integrity
    status: DocumentStatus
    sha256: str
    mime_type: str
    size_bytes: int
    created_at: datetime
    updated_at: datetime


_PROBLEMS: dict[int | str, dict[str, object]] = {
    code: {"content": {PROBLEM_JSON: {}}} for code in (401, 404, 413, 415, 422)
}


@router.post(
    "",
    status_code=202,
    response_model=DocumentOut,
    responses={200: {"model": DocumentOut, "description": "Duplicate: existing document"}}
    | _PROBLEMS,
)
async def upload_document(
    request: Request,
    file: Annotated[UploadFile, File()],
    title: Annotated[Title, Form()],
    department: Annotated[Department, Form()],
    classification: Annotated[Classification, Form()],
    session: Annotated[Session, Depends(get_session)],
    uploader: Annotated[Uploader, Depends(get_identity)],
    enqueuer: Annotated[Enqueuer, Depends(get_enqueuer)],
) -> DocumentOut | JSONResponse:
    # TODO(phase-2): classification chosen by the uploader must be checked against their
    # clearance (BLP no write-down); declassification needs a separate permission.
    settings: Settings = request.app.state.settings
    request_id = getattr(request.state, "request_id", None)

    # Starlette has already spooled the body by now; this refuses an obviously
    # oversized request early. The streamed byte count below is the real limit.
    # TODO(phase-2): enforce a body-size limit at the reverse proxy as well.
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > settings.max_upload_bytes + _MULTIPART_OVERHEAD:
        return problem(
            request,
            413,
            detail=f"The file is larger than the {settings.max_upload_bytes}-byte limit.",
        )

    def _accept() -> UploadResult:
        try:
            result = accept_upload(
                session,
                uploader=uploader,
                src=file.file,
                filename=file.filename,
                title=title,
                department=department,
                classification=classification,
                upload_dir=settings.upload_dir,
                max_bytes=settings.max_upload_bytes,
                request_id=request_id,
            )
        except UploadRejectedError:
            # Keep the audit event that records the rejection.
            session.commit()
            raise
        session.commit()
        return result

    try:
        result = await run_in_threadpool(_accept)
    except FileTooLargeError as exc:
        return problem(request, 413, detail=str(exc))
    except UploadRejectedError as exc:
        status = 422 if exc.reason == "invalid_csv" else 415
        return problem(request, status, detail=str(exc), reason=exc.reason)

    body = DocumentOut.model_validate(result.document)
    if not result.created:
        return JSONResponse(body.model_dump(mode="json"), status_code=200)
    await enqueuer.enqueue_ingest(result.document.id)
    return body


@router.get("/{document_id}", response_model=DocumentOut, responses=_PROBLEMS)
def get_document(
    request: Request,
    document_id: uuid.UUID,
    session: Annotated[Session, Depends(get_session)],
    uploader: Annotated[Uploader, Depends(get_identity)],
) -> DocumentOut | ProblemResponse:
    # TODO(phase-2): also filter by the caller's clearance and department.
    document = session.scalars(
        select(Document).where(Document.id == document_id, Document.tenant_id == uploader.tenant_id)
    ).one_or_none()
    if document is None:
        return problem(request, 404, detail="Document not found.")
    return DocumentOut.model_validate(document)
