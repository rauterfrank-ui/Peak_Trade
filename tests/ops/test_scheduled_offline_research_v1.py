"""Two offline scheduler deliveries through the native research and archive owners."""

import hashlib
import json
import math
import subprocess

import pandas as pd
import pytest

from scripts.ops import run_scheduled_offline_research_v1 as runner
from scripts.ops import scheduled_research_market_data_v1 as market
from scripts.ops.run_scheduled_offline_research_v1 import read_delivery, run_research


def synthetic_public_page(path, params, limiter):
    if path.endswith("instruments"):
        data = [
            {
                "instId": market.NATIVE,
                "instType": "SWAP",
                "uly": "ETH-USDT",
                "settleCcy": "USDT",
                "ctType": "linear",
            }
        ]
    else:
        after = int(params["after"])
        if path.endswith("funding-rate-history"):
            step = 8 * 60 * 60 * 1000
            stamps = range((after - 1) // step * step, after - 5 * step, -step)
            data = [
                {"instId": market.NATIVE, "fundingTime": str(t), "fundingRate": "0.0001"}
                for t in stamps
            ]
        else:
            data = []
            for t in range(after - 60_000, after - 101 * 60_000, -60_000):
                price = 2000 + 50 * math.sin(t / 600_000)
                row = [str(t), str(price), str(price + 2), str(price - 2), str(price)]
                if path.endswith("/history-candles"):
                    row.extend(["5", "0.5", "1000"])
                data.append(row + ["1"])
    return json.dumps({"code": "0", "data": data}).encode(), data


def test_two_scheduled_deliveries_and_integrity(tmp_path, monkeypatch):
    monkeypatch.setattr(market, "read_page", synthetic_public_page)
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    previous = tmp_path / "legacy"
    runner.publish_v1(previous / "result.json", legacy())
    for run_id, day in (("101", "2026-08-02"), ("102", "2026-08-03")):
        folder = tmp_path / ("data-" + run_id)
        market.collect(folder, run_id=run_id, revision=revision, run_created_at=day + "T16:23:00Z")
        manifest, bars = read_delivery(folder, run_id, revision)
        assert len(bars) == 1440
        assert bars.index[0] == pd.Timestamp(manifest["start"]) + pd.Timedelta(minutes=1)
        assert bars["decision_time"].equals(bars.index.to_series())
        output = tmp_path / run_id
        result = run_research(
            bars,
            manifest,
            output,
            evidence_class="TEST_ONLY_SYNTHETIC",
            previous=previous,
            previous_run=str(int(run_id) - 1),
        )
        assert result["evaluation"]["mechanism_status"] == "PASS"
        assert result["evaluation"]["economic_status"] == "BLOCKED"
        assert result["follow_up_status"] == "EXECUTED_AND_ARCHIVED"
        assert (
            len(
                {
                    result["first_hypothesis"],
                    result["next_hypothesis"],
                    result["follow_up_hypothesis"],
                }
            )
            == 3
        )
        assert result["authority"] == "NONE"
        assert result["campaign"]["start"] == "2026-08-01T00:00:00Z"
        if run_id == "101":
            assert result["prior_experiments_read"] == []
            assert result["previous_run_id"] is None
            assert result["archived_predecessor_run_id"] == "100"
            assert len(result["history_ids"]) == 3
            new_ids = result["history_ids"]
            expected = [
                runner.NativeResearchExecutionArchiveV1(output / "archive")
                .get(key)
                .evidence["experiment_id"]
                for key in new_ids
            ]
        else:
            assert result["previous_run_id"] == "101"
            assert result["archived_predecessor_run_id"] is None
            assert result["prior_experiments_read"] == expected
            assert len(result["history_ids"]) == 6
            assert result["history_ids"][:3] == new_ids
        previous = output

    raw = folder / "mark_p0000.json"
    page = json.loads(raw.read_bytes())
    page["data"].pop(0)
    raw.write_text(json.dumps(page))
    with pytest.raises(ValueError, match="SOURCE_PAGE_BINDING_MISMATCH"):
        read_delivery(folder, run_id, revision)
    entry = next(page for page in manifest["pages"] if page["name"] == raw.name)
    entry["sha256"] = hashlib.sha256(raw.read_bytes()).hexdigest()
    (folder / "source.json").write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="SOURCE_MINUTES_INCOMPLETE"):
        read_delivery(folder, run_id, revision)


def legacy():
    # Deliberately unavailable artifacts and unusable Mark tail behind the boundary.
    return dict(
        source_run_id="100",
        instrument=runner.INSTRUMENT,
        source_class="TEST_ONLY_SYNTHETIC",
        authority="NONE",
        evaluation={"mechanism_status": "PASS"},
        window_end="2026-07-31T23:59:00Z",
        history_ids=[f"{n:064x}" for n in range(12)],
        mark_reference={"legacy": True},
    )


def history(folder, config=None):
    return runner.load_history(
        folder, "100", "2026-08-01T00:00:00Z", "TEST_ONLY_SYNTHETIC", config or {}
    )


def test_cutover_and_config_change_exclude_both_inputs(tmp_path):
    fresh = runner.load_history(None, None, "2026-08-01T00:00:00Z", "TEST_ONLY_SYNTHETIC", {})
    assert fresh[1:] == ({}, None)
    runner.publish_v1(tmp_path / "legacy/result.json", legacy())
    assert history(tmp_path / "legacy") == fresh
    original = dict(fresh[0], start="2026-07-30T00:00:00Z")
    runner.publish_v1(tmp_path / "old/result.json", dict(legacy(), campaign=original))
    campaign, experiments, reference = history(tmp_path / "old", {"search_seed": 123})
    assert campaign["config_sha256"] != original["config_sha256"]
    assert campaign["start"] == fresh[0]["start"]
    assert experiments == {} and reference is None


@pytest.mark.parametrize(
    "change",
    [
        dict(source_run_id="101"),
        dict(source_class="DECLARED_OFFLINE_DATA"),
        dict(instrument="other"),
        dict(window_end="2026-08-01T00:00:00Z"),
        dict(authority="APPLY"),
        dict(evaluation={"mechanism_status": "BLOCKED"}),
        dict(campaign=None),
        dict(archived_predecessor_run_id=None),
    ],
)
def test_cutover_does_not_bypass_predecessor_checks(tmp_path, change):
    runner.publish_v1(tmp_path / "result.json", dict(legacy(), **change))
    with pytest.raises(ValueError, match="PREVIOUS_"):
        history(tmp_path)
