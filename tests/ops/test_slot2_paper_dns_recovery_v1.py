"""Re-use the frozen Slot 2 funding scenario with a transient DNS outage."""

import pytest

from tests.ops import test_slot2_paper_v1 as original
from tests.ops._paper_dns_outage import OccupiedPaperDnsOutage


@pytest.mark.usefixtures("n1_path_reservation")
def test_slot2_dns_outage_retains_booked_position_and_funding(tmp_path, monkeypatch, capsys):
    verify = original.verify_funding_resume

    def verify_after_gap(root, start, capture, patch, direction, fault, rate):
        outage = OccupiedPaperDnsOutage(root)
        elapsed = 0
        wall = original.paper.time
        monotonic = original.paper.monotonic
        patch.setattr(original.paper, "monotonic", lambda: monotonic() + elapsed)

        def advance(seconds):
            nonlocal elapsed
            elapsed += seconds
            patch.setattr(original.paper, "time", lambda: wall() + elapsed)

        def capture_after_gap(policy, **kwargs):
            outage.poll(kwargs["output"], advance)
            patch.setattr(original.paper, "time", wall)
            return capture(policy, **kwargs)

        verify(root, start, capture_after_gap, patch, direction, fault, rate)
        assert len(list((root / "public").glob("*/blocked.json"))) == 2

    monkeypatch.setattr(original, "verify_funding_resume", verify_after_gap)
    original.test_slot2_alone_from_published_n5_through_paper_host(
        tmp_path, monkeypatch, capsys, "funding-long"
    )
