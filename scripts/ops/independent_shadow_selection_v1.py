"""Original independent Shadow 1 and 4 nomination surface."""

from scripts.ops import independent_test_selection_v1 as selection
from scripts.ops.scheduled_test_slots_v1.journal import SURFACES


def _screen(native, bundle, observed):
    return selection._screen(native, bundle, observed, lane=1)


def _shadow(number):
    if type(number) is not int or SURFACES.get(number) != "SHADOW":
        raise ValueError("SHADOW_SELECTION_SCOPE")


def nominate(rank, number, running, raw, observed, session):
    _shadow(number)
    return selection._nominate(rank, number, running, raw, observed, session)


def publish_membership(root, rank, raw, observed, session, number):
    _shadow(number)
    return selection._publish_membership(root, rank, raw, observed, session, number)
