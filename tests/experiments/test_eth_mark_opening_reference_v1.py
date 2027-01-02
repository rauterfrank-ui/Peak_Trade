"""Offline ETH mark window. Only transport, source revision and clock are fixtures."""

import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from scripts.ops import scheduled_eth_mark_window_v1 as runner
from scripts.ops import eth_mark_pilot_units_v1 as units
from src.experiments import eth_mark_opening_reference_v1 as opening

START = datetime(2026, 12, 10, 16, 23, tzinfo=timezone.utc)
WINDOW = "eth-mark-20261210T1623Z"
REV = "a" * 40


def candles(high, *, volume=False):
    rows = []
    for i in range(110):
        price = str(100 + (i % 2 if high else 0))
        stamp = START - timedelta(minutes=i + 2)
        rows.append(
            [
                str(int(stamp.timestamp() * 1000)),
                *([price] * 4),
                *(["10"] * 3 if volume else []),
                "1",
            ]
        )
    return json.dumps(dict(code="0", data=rows))


def capture_window(tmp_path, monkeypatch, high, prices=(), fault=None):
    feed = runner.feed
    plan = dict(feed.plan_for(WINDOW, REV, 32), forecast_rule=runner.forecasts.RULE)
    root = tmp_path / runner.digest_v1(WINDOW)

    class Prestart(datetime):
        @classmethod
        def now(cls, tz):
            return START - timedelta(seconds=15)

    with monkeypatch.context() as m:
        m.setattr(opening, "datetime", Prestart)
        m.setattr(opening.subprocess, "check_output", lambda *a, **k: candles(high))
        opening.prepare(root, plan)
    plan = runner.read_v1(root / "plan.json")
    acquired = START + timedelta(seconds=2)
    ticker = dict(
        instId=feed.INSTRUMENT,
        bidPx="99.99",
        askPx="100.01",
        vol24h="100",
        oi="1",
        fundingRate="0.0001",
        idxPx="100",
        ts=str(int(acquired.timestamp() * 1000)),
    )

    def context():
        return {
            key: dict(
                url=url,
                received=acquired.isoformat(),
                raw=candles(True, volume=key == "candles")
                if key in ("marks", "candles")
                else json.dumps(
                    dict(
                        code="0",
                        data=[
                            dict(ticker, instId="ETH-USDT" if key == "index" else feed.INSTRUMENT)
                        ],
                    )
                ),
            )
            for key, url in feed.URLS.items()
        }

    def frames(count, observer):
        rows = []
        for i in range(count):
            at = acquired + timedelta(milliseconds=400 * i)
            data = dict(
                instId=feed.INSTRUMENT,
                instType="SWAP",
                markPx=prices[i] if i < len(prices) else "100",
                ts=str(int(at.timestamp() * 1000)),
            )
            msg = dict(arg=dict(channel=feed.CHANNEL, instId=feed.INSTRUMENT), data=[data])
            row = dict(utc=at.isoformat(), mono=str(1 + i * 400000000), raw=json.dumps(msg))
            index_at = acquired if fault == "stale" else at
            tick = dict(instId="ETH-USDT", idxPx="100", ts=str(int(index_at.timestamp() * 1000)))
            if i == 31 and fault == "tail":
                tick["ts"] = str(int(acquired.timestamp() * 1000))
            if i == 2 and fault == "regression":
                tick["ts"] = str(int(acquired.timestamp() * 1000))
            if i == 2 and fault == "revision":
                tick.update(ts=str(int(acquired.timestamp() * 1000) + 400), idxPx="101")
            if i == 2 and fault == "forward":
                tick["ts"] = str(int(at.timestamp() * 1000) + 1)
            if i == 2 and fault == "infinite":
                tick["idxPx"] = "Infinity"
            if i == 2 and fault == "wrong":
                tick["instId"] = "BTC-USDT"
            if i == 2 and fault == "clock":
                del tick["ts"]
            if i == 2 and fault == "future":
                index_at += timedelta(seconds=1)
            if not (i == 2 and fault == "missing"):
                row["index"] = dict(
                    url=feed.URLS["index"],
                    received=index_at.isoformat(),
                    raw=json.dumps(dict(code="0", data=[tick])),
                )
            if i == 2 and fault == "competing":
                data["idxPx"] = "100"
                row["raw"] = json.dumps(msg)
            observer(i, row)
            rows.append(row)
        if fault is None:
            unbound = [{k: v for k, v in r.items() if k != "index"} for r in rows]
            bound = feed.bind_observed_index_rows_v1(unbound, [r["index"] for r in rows])
            assert bound == rows and all("index" not in r for r in unbound)
            return bound
        return rows

    monkeypatch.setattr(feed, "now", lambda: START.isoformat())
    monkeypatch.setattr(feed, "context_for_attempt", context)
    monkeypatch.setattr(feed, "capture_rows", frames)
    feed.run(tmp_path, plan, 0, archive_core=True)
    prov = SimpleNamespace(git_sha=REV, working_tree_status="CLEAN", dirty_paths_digest=None)
    eid = runner.handoff(tmp_path, plan, prov)
    assert runner.handoff(tmp_path, plan, prov) == eid
    return eid


@pytest.mark.parametrize("high", [True, False])
def test_opening_through_regular_handoff(tmp_path, monkeypatch, high):
    eid = capture_window(tmp_path, monkeypatch, high)
    root = tmp_path / runner.digest_v1(WINDOW)
    intake = runner.read_v1(tmp_path / "sl08" / eid / "intake.json")
    unit, proof = units.bind(tmp_path, WINDOW, REV)
    assert unit.regime == "unstratified"
    path = tmp_path / "sl11" / eid / "opening.json"
    if high:
        out = runner.read_v1(path)
        assert out["sl08_intake"] == proof["sl08"]
        assert out["meta"]["input_lineage"]["opening_observations"] == [
            dict(
                experiment_id=eid,
                regime="high_vol",
                as_of=START.isoformat(),
                reference_digest=intake["opening_reference_digest"],
            )
        ]
        assert intake["opening_status"] == "HIGH_VOL_AT_START"
    else:
        assert intake["opening_status"] == "OBSERVED_REGIME_OTHER"
        assert not path.exists()
    seal = root / "opening-seal.json"
    body = runner.read_v1(seal)
    original_read = opening.read_v1
    monkeypatch.setattr(
        opening,
        "read_v1",
        lambda path: (
            dict(body, persisted=START.isoformat()) if path == seal else original_read(path)
        ),
    )
    with pytest.raises(ValueError, match="time or window"):
        units.bind(tmp_path, WINDOW, REV)


def test_sl11_checks_decision_evidence_even_with_fresh_digests(tmp_path, monkeypatch):
    from src.experiments import canonical_failure_memory_v1 as failures

    class SignalClock(datetime):
        @classmethod
        def now(cls, tz):
            return START + timedelta(seconds=2.81)

    monkeypatch.setattr(runner.forecasts, "datetime", SignalClock)
    eid = capture_window(tmp_path, monkeypatch, True, ("100", "100.001", "100.002"))
    unit, proof = units.bind(tmp_path, WINDOW, REV)
    intake = runner.read_v1(tmp_path / "sl08" / eid / "intake.json")
    (forecast,) = proof["forecasts"]
    assert forecast["status"] == "INCORRECT"
    ordinal = forecast["signal"]["ordinal"]
    decision = intake["decisions"][ordinal]
    (core,) = [r for r in intake["evidence_refs"] if r["digest"] == decision["core_digest"]]
    link = dict(
        window=WINDOW,
        experiment=eid,
        forecast=forecast,
        decision=decision["decision_id"],
        ordinal=ordinal,
        decisions=len(intake["decisions"]),
        intake_digest=proof["sl08"],
        core_ref=core,
    )

    def evaluate(body, unit=unit):
        sha = runner.digest_v1(body)
        name = f"links/{sha}.json"
        runner.publish_v1(tmp_path / name, body)
        kind = "REJECTED_REGIME_CONCENTRATION"
        record = failures.build_canonical_failure_memory_record_v1(
            failures.CanonicalFailureMemoryRecordRequestV1(
                experiment_identity=unit.experiment_identity,
                hypothesis_id=unit.hypothesis_id,
                failure_class=kind,
                failed_gate=failures.FAILURE_CLASS_TO_FAILED_GATE[kind],
                rejection_reason=kind,
                regime=unit.regime,
                parameter_region=unit.parameter_region,
                cost_sensitivity={"synthetic": 1},
                instability_indicators={"synthetic": 1},
                evidence_refs=[
                    dict(kind="EXPERIMENT_RECORD", ref=eid, digest=proof["sl02"]),
                    dict(kind="STORE_RELATIVE", ref=name, digest=sha),
                ],
                created_at=unit.evidence_created_at,
                robustness_policy_digest=runner.digest_v1("fixture"),
            )
        )
        return units.meta.build_canonical_meta_learning_v1(
            units.meta.CanonicalMetaLearningRequestV1(
                (unit,),
                unit.evidence_created_at,
                units.meta.canonical_meta_learning_policy_v1(),
                failure_records=(record,),
                eth_mark_archive=tmp_path,
                eth_failure_evidence_root=tmp_path,
            )
        )

    result = evaluate(link)
    validate = units.meta.validate_canonical_meta_learning_v1
    archives = dict(eth_mark_archive=tmp_path, eth_failure_evidence_root=tmp_path)
    with pytest.raises(units.meta.MetaLearningValidationError, match="ARCHIVE_REQUIRED"):
        validate(result)
    saved = tmp_path / "offline-sl11.json"
    runner.publish_v1(saved, units.meta.canonical_record_payload_v1(result))
    readback = runner.read_v1(saved)
    validate(readback, **archives)
    assert (
        readback["input_lineage"]["eth_forecast_diagnostic_only"]
        == readback["input_lineage"]["failure_record_ids"]
    )
    assert str(tmp_path) not in saved.read_text()
    artifact = next(
        v
        for v in readback["analysis_inputs"]["failure_records"][0]["evidence_refs"]
        if v["kind"] == "STORE_RELATIVE"
    )
    archive = tmp_path / artifact["ref"]
    backup = archive.with_suffix(".original")
    archive.rename(backup)
    for mode in ("missing", "redirect", "changed"):
        if mode == "redirect":
            archive.symlink_to(backup)
        if mode == "changed":
            archive.write_text("{}")
        with pytest.raises(units.meta.MetaLearningValidationError, match="BINDING_INVALID"):
            validate(readback, **archives)
        if mode != "missing":
            archive.unlink()
    backup.rename(archive)
    for path in (
        tmp_path / core["ref"],
        tmp_path / "sl08" / eid / "intake.json",
        tmp_path / runner.digest_v1(WINDOW) / "receipt.json",
    ):
        saved_bytes = path.read_bytes()
        path.write_text("{}")
        try:
            with pytest.raises(units.meta.MetaLearningValidationError, match="BINDING_INVALID"):
                validate(readback, **archives)
        finally:
            path.write_bytes(saved_bytes)
    with pytest.raises(units.meta.MetaLearningValidationError, match="ARCHIVE_REQUIRED"):
        validate(readback, eth_mark_archive=tmp_path)
    validate(readback, **archives)
    from copy import deepcopy

    altered = deepcopy(readback)
    altered["input_lineage"]["eth_mark_failure_links"][0]["decision_id"] = "f" * 64
    altered["meta_learning_identity"] = units.meta.derive_meta_learning_identity_v1(altered)
    altered["integrity"]["content_sha256"] = units.meta.compute_content_sha256(
        {k: v for k, v in altered.items() if k != "integrity"}
    )
    with pytest.raises(units.meta.MetaAnalysisMismatch):
        validate(altered, **archives)
    from dataclasses import replace

    for changes in (
        dict(regime="other"),
        dict(search_space_id="other"),
        dict(market_universe=["wrong"]),
    ):
        with pytest.raises(units.meta.MetaLearningValidationError):
            evaluate(link, replace(unit, **changes))
    neutral = units.meta.build_canonical_meta_learning_v1(
        units.meta.CanonicalMetaLearningRequestV1(
            (unit,), unit.evidence_created_at, units.meta.canonical_meta_learning_policy_v1()
        )
    )
    assert result["questions"] == neutral["questions"]
    assert result["research_proposals"] == neutral["research_proposals"]
    assert (
        result["input_lineage"]["eth_mark_failure_links"][0]["decision_id"]
        == decision["decision_id"]
    )
    for change in (
        dict(experiment="b" * 64),
        dict(ordinal=ordinal + 1),
        dict(ordinal=float(ordinal)),
        dict(decisions=float(len(intake["decisions"]))),
        dict(unverified="extra"),
        dict(decisions=len(intake["decisions"]) + 1),
        dict(intake_digest="a" * 64),
        dict(decision=intake["decisions"][0]["decision_id"]),
        dict(forecast=dict(forecast, forecast_id="c" * 64)),
        dict(core_ref=dict(core, digest="d" * 64)),
    ):
        with pytest.raises(
            units.meta.MetaLearningValidationError, match="ETH_FAILURE_BINDING_INVALID"
        ):
            evaluate(dict(link, **change))


@pytest.mark.parametrize(
    "fault,reason",
    [
        ("stale", "CURRENT_SCOPE_INDEX_CLOCK_INVALID:STALE"),
        ("future", "frame index source or acquisition"),
        ("missing", "frame index source or acquisition"),
        ("tail", "regression or revision"),
        ("regression", "regression or revision"),
        ("revision", "regression or revision"),
        ("forward", "clock or price"),
        ("infinite", "clock or price"),
        ("competing", "competing source"),
        ("wrong", "frame index instrument"),
        ("clock", "frame index clock"),
    ],
)
def test_bad_index(tmp_path, monkeypatch, fault, reason):
    from src.ops.full_core_live_path_composition_root_v1.current_productive_canonical_price_provenance_v1 import (
        ProductiveCanonicalPriceProvenanceError,
    )

    with pytest.raises(
        (ValueError, RuntimeError, ProductiveCanonicalPriceProvenanceError), match=reason
    ):
        capture_window(tmp_path, monkeypatch, True, fault=fault)
    assert not (tmp_path / "sl11").exists()


def test_observed_index_join():
    from src.experiments.eth_okx_mark_service_v1 import bind_observed_index_rows_v1 as join

    def clock(t):
        return (START + timedelta(milliseconds=t)).isoformat()

    first, later = [dict(received=clock(t), raw=str(t)) for t in (0, 750)]
    rows = [dict(utc=clock(t)) for t in (0, 400, 749, 750)]
    assert [r["index"]["raw"] for r in join(rows, [first, later])] == ["0", "0", "0", "750"]
    for bad in ([later], [later, first], [first, first], []):
        with pytest.raises(ValueError):
            join(rows, bad)
    with pytest.raises(ValueError):
        join([dict(rows[0], index=later)], [first])
