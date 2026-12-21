"""Append events to the audit log and verify its hash chain.

Each event's hash is sha256(prev_hash + canonical_json(event)), where prev_hash is the
hash of the event before it (the empty string for the first event). Rewriting any event,
or removing one from the middle, breaks every hash from that point on.

audit_events is also append-only in the database (trigger in migration 0002).

TODO(phase-2): deleting the newest events (tail truncation) is not detectable by the chain
alone; anchor the head hash externally.
"""

import hashlib
import json
import uuid
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from needtoknow.db.models import AuditEvent

# One global chain. Writers serialise on this transaction-scoped advisory lock, so two
# concurrent transactions can never both extend the same prev_hash (fork the chain).
# The lock is released at commit/rollback. The value is arbitrary but fixed ("ntkaudit").
AUDIT_CHAIN_LOCK_KEY = 0x6E746B6175646974

_VERIFY_BATCH = 1000


def canonical_json(value: Any) -> str:
    """Deterministic JSON: sorted keys, no whitespace, no NaN/Infinity."""
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    )


def _event_payload(
    *,
    ts: datetime,
    tenant_id: uuid.UUID | None,
    actor_id: uuid.UUID | None,
    action: str,
    target_type: str | None,
    target_id: str | None,
    decision: str | None,
    request_id: str | None,
    details: Mapping[str, Any],
) -> dict[str, Any]:
    # The id is not hashed: it comes from a sequence after the hash is computed. Order is
    # still protected, because each hash covers the previous one.
    return {
        "ts": ts.astimezone(UTC).isoformat(timespec="microseconds"),
        "tenant_id": str(tenant_id) if tenant_id is not None else None,
        "actor_id": str(actor_id) if actor_id is not None else None,
        "action": action,
        "target_type": target_type,
        "target_id": target_id,
        "decision": decision,
        "request_id": request_id,
        "details": dict(details),
    }


def compute_hash(prev_hash: str | None, payload: Mapping[str, Any]) -> str:
    data = (prev_hash or "") + canonical_json(payload)
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def append_event(
    session: Session,
    *,
    action: str,
    tenant_id: uuid.UUID | None = None,
    actor_id: uuid.UUID | None = None,
    target_type: str | None = None,
    target_id: str | None = None,
    decision: str | None = None,
    request_id: str | None = None,
    details: Mapping[str, Any] | None = None,
) -> AuditEvent:
    """Append one event in the caller's transaction; it is kept only if that commits."""
    session.execute(select(func.pg_advisory_xact_lock(AUDIT_CHAIN_LOCK_KEY)))
    prev_hash = session.execute(
        select(AuditEvent.hash).order_by(AuditEvent.id.desc()).limit(1)
    ).scalar_one_or_none()

    # Set here, not by the column default, so it can be hashed. Python and timestamptz
    # both have microsecond precision, so the stored value hashes the same way.
    ts = datetime.now(UTC)
    details = dict(details or {})
    payload = _event_payload(
        ts=ts,
        tenant_id=tenant_id,
        actor_id=actor_id,
        action=action,
        target_type=target_type,
        target_id=target_id,
        decision=decision,
        request_id=request_id,
        details=details,
    )
    event = AuditEvent(
        ts=ts,
        tenant_id=tenant_id,
        actor_id=actor_id,
        action=action,
        target_type=target_type,
        target_id=target_id,
        decision=decision,
        request_id=request_id,
        details=details,
        prev_hash=prev_hash,
        hash=compute_hash(prev_hash, payload),
    )
    session.add(event)
    session.flush()
    return event


def verify_chain(session: Session) -> int | None:
    """Return the id of the first event whose link or hash is wrong, or None if intact."""
    # Select columns, not entities: the ORM identity map could hand back cached objects
    # that do not reflect what is actually stored.
    stmt = select(
        AuditEvent.id,
        AuditEvent.ts,
        AuditEvent.tenant_id,
        AuditEvent.actor_id,
        AuditEvent.action,
        AuditEvent.target_type,
        AuditEvent.target_id,
        AuditEvent.decision,
        AuditEvent.request_id,
        AuditEvent.details,
        AuditEvent.prev_hash,
        AuditEvent.hash,
    ).order_by(AuditEvent.id)

    expected_prev: str | None = None
    for row in session.execute(stmt.execution_options(yield_per=_VERIFY_BATCH)):
        payload = _event_payload(
            ts=row.ts,
            tenant_id=row.tenant_id,
            actor_id=row.actor_id,
            action=row.action,
            target_type=row.target_type,
            target_id=row.target_id,
            decision=row.decision,
            request_id=row.request_id,
            details=row.details,
        )
        if row.prev_hash != expected_prev or row.hash != compute_hash(row.prev_hash, payload):
            return int(row.id)
        expected_prev = row.hash
    return None
