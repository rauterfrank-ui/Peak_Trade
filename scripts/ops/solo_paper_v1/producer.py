"""Document the host sequence from its tail, before any review certificate exists."""

from copy import deepcopy

from scripts.ops import offline_paper_study_v1 as study
from scripts.ops.paper_evidence_v1 import audit

from . import capture as evidence
from .common import _decide


def document(case, capture, approvals, *, snapshot, sign):
    capture, approvals = deepcopy((capture, approvals))

    def collect(case, now):
        folder, order, body, _, _, deadline = evidence.originals(case, capture, approvals, now)
        points, first = study._points(folder, body["completion"])
        events = audit.read_results(folder, order, body, points)
        return evidence.statement(
            case, capture, approvals, folder, order, body, points, events, first, deadline
        )

    return _decide(case, "producer", "CAPTURE", collect, snapshot=snapshot, sign=sign)
