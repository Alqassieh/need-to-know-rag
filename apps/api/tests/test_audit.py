import itertools
import uuid

import pytest
from sqlalchemy import Connection, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from needtoknow.domains.audit import append_event, verify_chain


def _append_three(session: Session) -> list[int]:
    tenant = uuid.uuid4()
    events = [
        append_event(session, action="document.uploaded", tenant_id=tenant, details={"n": 1}),
        append_event(
            session,
            action="document.status_changed",
            tenant_id=tenant,
            target_type="document",
            target_id="doc-1",
            decision="allow",
            details={"from": "uploaded", "to": "scanning", "nested": {"b": 2, "a": [1, "x"]}},
        ),
        append_event(session, action="document.status_changed", details={}),
    ]
    return [e.id for e in events]


def test_a_valid_chain_verifies(session: Session) -> None:
    ids = _append_three(session)

    assert verify_chain(session) is None
    rows = session.execute(text("SELECT id, prev_hash, hash FROM audit_events ORDER BY id")).all()
    assert [r.id for r in rows][-3:] == ids
    # Each event links to the one before it.
    for previous, current in itertools.pairwise(rows):
        assert current.prev_hash == previous.hash


def test_a_tampered_event_is_detected(session: Session, db: Connection) -> None:
    ids = _append_three(session)

    # The trigger blocks UPDATE; disabling it is undone when the test transaction rolls back.
    db.execute(text("ALTER TABLE audit_events DISABLE TRIGGER trg_audit_events_append_only"))
    db.execute(text("UPDATE audit_events SET decision = 'deny' WHERE id = :id"), {"id": ids[1]})
    db.execute(text("ALTER TABLE audit_events ENABLE TRIGGER trg_audit_events_append_only"))

    assert verify_chain(session) == ids[1]


def test_a_removed_event_is_detected(session: Session, db: Connection) -> None:
    ids = _append_three(session)

    db.execute(text("ALTER TABLE audit_events DISABLE TRIGGER trg_audit_events_append_only"))
    db.execute(text("DELETE FROM audit_events WHERE id = :id"), {"id": ids[1]})
    db.execute(text("ALTER TABLE audit_events ENABLE TRIGGER trg_audit_events_append_only"))

    assert verify_chain(session) == ids[2]


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE audit_events SET action = 'x'",
        "DELETE FROM audit_events",
        "TRUNCATE audit_events",
    ],
)
def test_audit_events_are_append_only(session: Session, db: Connection, statement: str) -> None:
    _append_three(session)

    with pytest.raises(DBAPIError, match="append-only"), db.begin_nested():
        db.execute(text(statement))
