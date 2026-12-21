import itertools

import pytest

from needtoknow.db.models import DocumentStatus as S
from needtoknow.domains.knowledge import InvalidStatusTransitionError, check_transition

# Written out by hand (not derived from ALLOWED_TRANSITIONS) so the test checks the spec.
ALLOWED = {
    (S.UPLOADED, S.SCANNING),
    (S.SCANNING, S.APPROVED),
    (S.APPROVED, S.INDEXED),
    (S.SCANNING, S.QUARANTINED),
    (S.UPLOADED, S.FAILED),
    (S.SCANNING, S.FAILED),
    (S.APPROVED, S.FAILED),
    (S.INDEXED, S.FAILED),
    (S.QUARANTINED, S.FAILED),
}
ALL_PAIRS = list(itertools.product(S, S))
FORBIDDEN = [pair for pair in ALL_PAIRS if pair not in ALLOWED]


def test_every_pair_is_covered() -> None:
    assert len(ALL_PAIRS) == 36
    assert len(ALLOWED) + len(FORBIDDEN) == 36


@pytest.mark.parametrize(("current", "target"), sorted(ALLOWED))
def test_allowed_transition(current: S, target: S) -> None:
    check_transition(current, target)


@pytest.mark.parametrize(("current", "target"), FORBIDDEN)
def test_forbidden_transition_raises(current: S, target: S) -> None:
    with pytest.raises(InvalidStatusTransitionError) as info:
        check_transition(current, target)
    assert (info.value.current, info.value.target) == (current, target)
