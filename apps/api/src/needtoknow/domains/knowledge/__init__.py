"""Documents and their lifecycle."""

from needtoknow.domains.knowledge.status import (
    ALLOWED_TRANSITIONS,
    InvalidStatusTransitionError,
    change_status,
    check_transition,
)

__all__ = [
    "ALLOWED_TRANSITIONS",
    "InvalidStatusTransitionError",
    "change_status",
    "check_transition",
]
