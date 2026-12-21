"""Document status state machine.

uploaded -> scanning -> approved -> indexed
            scanning -> quarantined
any state other than failed -> failed   (failed is terminal)
"""

import uuid
from collections.abc import Mapping
from typing import Any

from sqlalchemy.orm import Session

from needtoknow.db.models import Document, DocumentStatus
from needtoknow.domains.audit import append_event

S = DocumentStatus

ALLOWED_TRANSITIONS: Mapping[DocumentStatus, frozenset[DocumentStatus]] = {
    S.UPLOADED: frozenset({S.SCANNING, S.FAILED}),
    S.SCANNING: frozenset({S.APPROVED, S.QUARANTINED, S.FAILED}),
    S.APPROVED: frozenset({S.INDEXED, S.FAILED}),
    S.INDEXED: frozenset({S.FAILED}),
    S.QUARANTINED: frozenset({S.FAILED}),
    S.FAILED: frozenset(),
}


class InvalidStatusTransitionError(Exception):
    def __init__(self, current: DocumentStatus, target: DocumentStatus) -> None:
        super().__init__(f"document status cannot change from {current} to {target}")
        self.current = current
        self.target = target


def check_transition(current: DocumentStatus, target: DocumentStatus) -> None:
    if target not in ALLOWED_TRANSITIONS[current]:
        raise InvalidStatusTransitionError(current, target)


def change_status(
    session: Session,
    document: Document,
    target: DocumentStatus,
    *,
    actor_id: uuid.UUID | None = None,
    request_id: str | None = None,
    details: Mapping[str, Any] | None = None,
) -> None:
    """Move a document to `target` and audit it, in the caller's transaction."""
    current = document.status
    check_transition(current, target)
    document.status = target
    session.flush()
    append_event(
        session,
        action="document.status_changed",
        tenant_id=document.tenant_id,
        actor_id=actor_id,
        target_type="document",
        target_id=str(document.id),
        decision="allow",
        request_id=request_id,
        details={"from": current.value, "to": target.value, **(details or {})},
    )
