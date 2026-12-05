"""Offline loss of public market data after the original simulated opening fill."""

import json
import socket


class OccupiedPaperDnsOutage:
    def __init__(self, root):
        self.root = root
        self.failed_polls = []
        self.before = None
        self.recovered = False

    def poll(self, output, advance):
        opening = self.root / "opening-fill.json"
        if self.recovered or not opening.is_file():
            return
        if self.before is None and any((self.root / "funding").glob("*.json")):
            return  # A separate resume has already crossed the funding cut.
        current = (opening.read_bytes(), (self.root / "window.json").read_bytes())
        if self.before is None:
            self.before = current
        assert current == self.before
        assert not any((self.root / "funding").glob("*.json"))
        assert not any((self.root / "reversals").glob("*.json"))
        if self.failed_polls:
            previous = json.loads((self.failed_polls[-1] / "blocked.json").read_bytes())
            assert "offline DNS outage" in previous["reason"]
        if len(self.failed_polls) < 2:
            advance((25, 24)[len(self.failed_polls)])
            self.failed_polls.append(output)
            raise socket.gaierror(socket.EAI_AGAIN, "offline DNS outage")
        self.recovered = True
