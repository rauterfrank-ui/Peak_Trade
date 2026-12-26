"""The mandate service can attest a proposed observation only."""

from .common import _decide, proposal


def assess(case, *, snapshot, sign):
    return _decide(case, "mandate", "REQUEST", proposal, snapshot=snapshot, sign=sign)
