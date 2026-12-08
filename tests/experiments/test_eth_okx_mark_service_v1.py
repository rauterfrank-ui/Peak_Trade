import json
from datetime import datetime, timedelta, timezone

import pytest

from src.experiments import eth_okx_mark_service_v1 as service


def test_reconnect_rebinds_context_and_checks_persisted_capture(tmp_path, monkeypatch):
    plan = service.plan_for("experiment-A", "a" * 40, 2)
    snapshots = []
    deliveries = []

    def context():
        ts = service.now()
        snapshot = {}
        for key, url in service.URLS.items():
            row = {
                "instId": "ETH-USDT" if key == "index" else service.INSTRUMENT,
                "bidPx": "3000",
                "askPx": "3001",
                "oi": "1",
                "fundingRate": "0",
                "vol24h": "10",
            }
            data = [["0", "1"]] if key in ("marks", "candles") else [row]
            snapshot[key] = dict(url=url, received=ts, raw=json.dumps(dict(code="0", data=data)))
        snapshots.append(snapshot)
        return snapshot

    def capture(count):
        if len(snapshots) == 1:
            raise ConnectionError("peer closed")
        start = datetime.now(timezone.utc)
        rows = []
        for i in range(count):
            at = start + timedelta(milliseconds=200 * i)
            data = dict(
                instId=service.INSTRUMENT,
                instType="SWAP",
                markPx="3001",
                ts=str(int(at.timestamp() * 1000)),
            )
            msg = dict(arg=dict(channel=service.CHANNEL, instId=service.INSTRUMENT), data=[data])
            rows.append(dict(utc=at.isoformat(), mono=str(1 + i * 200000000), raw=json.dumps(msg)))
        return rows

    def consume(packet, *, experiment_id):
        deliveries.append(packet)
        return dict(experiment_id=experiment_id, packet=service.digest_v1(packet))

    monkeypatch.setattr(service, "context_for_attempt", context)
    monkeypatch.setattr(service, "capture_rows", capture)
    monkeypatch.setattr(service, "replay_eth_mark_entry_v1", consume)
    receipt = service.run(tmp_path, plan, 1)
    root = tmp_path / service.digest_v1(plan["experiment_id"])
    attempt = service.read_v1(root / "selected.json")["attempt"]
    assert len(snapshots) == 2 and len(deliveries) == 1
    assert len(list(root.glob("attempts/*/gap.json"))) == 1
    assert service.run(tmp_path, plan, 0) == receipt and len(snapshots) == 2
    with pytest.raises(ValueError, match="anchor mismatch"):
        service.deliver(root, dict(plan, experiment_id="experiment-B"), attempt)
    path = root / "attempts" / attempt / "capture.json"
    capture = service.read_v1(path)
    capture["rows"].reverse()
    path.unlink()
    service.publish_v1(path, capture)
    with pytest.raises(ValueError, match="anchor mismatch"):
        service.deliver(root, plan, attempt)
    capture["rows"].reverse()
    capture["context"] = snapshots[0]
    path.unlink()
    service.publish_v1(path, capture)
    anchor = root / "anchors" / (attempt + ".json")
    anchor.unlink()
    service.publish_v1(
        anchor,
        dict(plan=service.digest_v1(plan), attempt=attempt, capture=service.digest_v1(capture)),
    )
    with pytest.raises(ValueError, match="context commitment"):
        service.deliver(root, plan, attempt)
    assert len(deliveries) == 2
