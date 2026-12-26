"""Read-only, single-owner decisions over offline Paper evidence. No dispatch."""

from . import mandate, producer, reviewer


def assess_request(case, *, snapshot, mandate_sign, reviewer_sign):
    """Obtain both decisions without handing one role the other's signer."""
    first = mandate.assess(case, snapshot=snapshot, sign=mandate_sign)
    second = reviewer.assess(case, first, snapshot=snapshot, sign=reviewer_sign)
    return dict(mandate=first, reviewer=second)


def assess_capture(case, capture, approvals, *, snapshot, producer_sign, reviewer_sign):
    """Require independent replay, both signatures and a fresh read before returning."""
    first = producer.document(case, capture, approvals, snapshot=snapshot, sign=producer_sign)
    second = reviewer.confirm(
        case, capture, approvals, first, snapshot=snapshot, sign=reviewer_sign
    )
    proofs = dict(producer=first, reviewer=second)
    report = reviewer.readback(case, capture, approvals, proofs, snapshot=snapshot)
    return proofs, report
