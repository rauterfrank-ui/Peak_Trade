"""06a. Isolated recorded pages, target receipt and durable calibration controls."""

import math
from datetime import timedelta

import pandas as pd
import pytest

from scripts.ops.run_integrated_paper_shadow_observation_wallclock_session_v1 import (
    SHADOW_OUTCOME_RECEIPT_SCHEMA,
)
from src.learning import stunde_null_forecast_v1 as x
from tests.ops.conftest import n1_path_reservation as n1_path_reservation
from tests.ops.test_scheduled_shadow_original_v1 import _case

pytestmark = pytest.mark.usefixtures("n1_path_reservation")


def trial(root, mp, slot=1, *, fault=None):
    work, run, slot, item, sample = _case(root, mp, 1, slot)
    case = work.parent
    base = root / "market-research-v1"
    decision = sample["decision_at"]
    sent = x._utc(decision) - timedelta(seconds=30)
    dispatch = dict(item, dispatch_at=sent.timestamp())
    prior = x.forecast(base, run, slot, dispatch)
    f = prior["body"]
    binding = x.fc.read_v1(case / "first-observed.json")
    data = binding["measurement"]
    data.update(
        measurement_start=f["request"]["horizon_start_time_utc"],
        measurement_end=binding["observed_at"],
        decision_ref=sample["decision"],
        decision_digest="digest",
        mapping_digest="map",
        manifest_digest="manifest",
        bars=2,
        interval="PT1H",
        family="MARK_PRICE",
        basis="O4_BAR_CLOSE_FINALIZED",
        unit="DIMENSIONLESS_LOG_RETURN",
        horizon="N_BARS",
        review_key=case.name,
        **{k: binding[k] for k in ("session", "initial_selection", "instrument", "native")},
    )
    shadow = dict(
        decision_event_ref=sample["decision"],
        decision_semantic_digest="digest",
        mapping_digest="map",
        shadow_manifest_sha256="manifest",
        decision_event_time_utc=decision,
        session_id=binding["session"],
        lane_id=f"LANE_{slot}",
        repository_sha=run.sha,
        canonical_instrument_id=binding["instrument"],
        venue_instrument_id=binding["native"],
    )
    archive = x.fc.read_captured_mark_archive_v1(case / "o4")
    pages = dict(
        repository_sha=archive.repository_sha,
        instrument_binding_sha256=archive.binding_sha256,
        request_log_sha256=archive.request_log_sha256,
        page_sha256=[archive.raw_sha256, *(page.raw_sha256 for page in archive.additional_pages)],
    )
    source = sample["source_observation"]
    if fault == "archive":
        pages["request_log_sha256"] = "different"
    if fault == "role":
        binding["slot"] = 4
    if fault == "unit":
        data["unit"] = "USD"
    if fault == "window":
        data["measurement_start"] = binding["observed_at"]
    if fault == "identity":
        shadow["venue_instrument_id"] = "Y"
    if fault == "forecast":
        data["forecast"]["digest"] = "b" * 64
    if fault == "generation":
        source["source_receipts"][0]["dataset_generation"] = "different"
    if fault == "changed":
        source["measurement"]["log_return"] = 0
    if fault == "stale":
        binding["known_at"] = "2026-10-01T14:10:00.000000001Z"
    receipt = x.fc.seal_v1(
        dict(
            schema_version=SHADOW_OUTCOME_RECEIPT_SCHEMA,
            authority="NONE",
            ok=True,
            shadow_decision=shadow,
            market_observation=source,
            market_archive=pages,
            meaning="FORWARD_MARK_PRICE_LOG_RETURN_ONLY",
            fill_source_type="NO_FILL",
            source_authenticated=False,
            learning_input_authorized=False,
        )
    )
    binding.update(
        authority="NONE",
        review_key=case.name,
        source_digest=receipt["exact_content_digest"],
        surface="SHADOW",
    )
    (case / "outcome.json").write_bytes(x.fc.bytes_v1(receipt))
    # Finish constructing a synthetic receiver envelope in the test directory.
    (case / "first-observed.json").unlink()
    x.fc.publish_v1(case / "first-observed.json", binding)
    admitted = dict(binding=binding, authority="NONE")
    x.fc.publish_v1(case / "admitted.json", admitted)
    return (
        dict(
            base=base,
            case=case,
            prior=prior,
            forecast_pin=prior["sha256"],
            admission_pin=x.digest(admitted),
            as_of=x._z(x._utc(binding["known_at"])),
        ),
        run,
        dispatch,
    )


@pytest.mark.parametrize("slot", [1, 4])
def test_two_closes_and_separate_readback(tmp_path, monkeypatch, slot):
    args, _, _ = trial(tmp_path.resolve(), monkeypatch, slot)
    report = x.measure(**args)
    r = report["body"]
    expected = "DEVELOPMENT" if slot == 1 else "VALIDATION"
    assert r["actual"] == math.log(101 / 100) and r["error"] == r["actual"] - r["mean"]
    assert x._utc(r["bars"][1]["close"]) - x._utc(r["bars"][0]["close"]) == timedelta(hours=1)
    assert r["role"] == dict(expected=expected, registered=[])
    assert not r["profitability_claim_allowed"] and not r["decision_consumption_proven"]
    base = args["base"]
    store = base / "evidence"
    locator = dict(store_root=store, job_key=r["job"])
    folder = store / ".intelligence-integration-v1" / x.digest(r["job"])
    assert not (folder / "measurement.json").exists()
    with pytest.raises(FileNotFoundError):
        x.readback(store, report, report_pin=report["sha256"], ack_pin="0" * 64)
    assert not (folder / "calibration_ack.json").exists()
    x.fc.cycle._market_roles(base, [locator], slot, register=True)
    report = x.measure(**args)
    keys = report["body"]["role"]["registered"]
    assert len(set(keys)) == 2
    with pytest.raises(ValueError, match="MARKET_ROLE_CONFLICT"):
        x.fc.cycle._market_roles(base, [locator], 5 - slot, register=False)
    archive = x.fc.read_captured_mark_archive_v1(args["case"] / "o4")

    def complete():
        return x.fc.recorded.complete_recorded_market_forecast_v1(
            **locator, archive=archive, evaluated_at_utc=r["known"]
        )

    ack = complete()
    assert (
        ack
        == complete()
        == x.calibration.read_independent_market_calibration_v1(**locator)["calibration_ack"]
    )

    def readback(ack_pin):
        return x.readback(store, report, report_pin=report["sha256"], ack_pin=ack_pin)

    with pytest.raises(ValueError, match="ACK"):
        readback("f" * 64)
    monkeypatch.setattr(
        x.calibration, "_prepare", lambda *a: pytest.fail("unexpected recalculation")
    )
    result = readback(ack["exact_content_digest"])
    assert result == readback(ack["exact_content_digest"])
    assert not result["body"]["model_training_performed"]
    (folder / "calibration_ack.json").unlink()
    with pytest.raises(FileNotFoundError):
        readback(ack["exact_content_digest"])


def test_cutoffs_before_outcome_and_replay(tmp_path, monkeypatch):
    args, run, dispatch = trial(tmp_path.resolve(), monkeypatch)
    known = x._utc(args["as_of"])
    report = x.measure(**args)
    last = x._utc(report["body"]["last_page"])
    ns = pd.Timedelta(1, "ns")

    def at(t):
        return x.measure(**dict(args, as_of=x._z(t)))

    with pytest.raises(ValueError, match="FUTURE"):
        at(known + timedelta(days=1))
    monkeypatch.setattr(x.fc, "_now", lambda: known + timedelta(days=2))
    assert at(known + timedelta(days=1)) == report
    for sent in (
        run.created,
        x._utc(args["prior"]["body"]["request"]["horizon_start_time_utc"]).timestamp(),
    ):
        with pytest.raises(ValueError, match="DISPATCH"):
            x.forecast(args["base"], run, 1, dict(dispatch, dispatch_at=sent))
    monkeypatch.setattr(
        x, "_read_shadow_outcome_receipt", lambda path: pytest.fail("early outcome")
    )
    with pytest.raises(ValueError, match="ARCHIVE_RESPONSE_NOT_YET_AVAILABLE"):
        at(last - ns)
    with pytest.raises(ValueError, match="KNOWLEDGE"):
        at(known - ns)


@pytest.mark.parametrize(
    "fault,reason",
    [
        ("archive", "ARCHIVE"),
        ("identity", "DECISION"),
        ("role", "DECISION"),
        ("forecast", "DECISION"),
        ("unit", "WINDOW"),
        ("window", "WINDOW"),
        ("generation", "RECEIPTS"),
        ("changed", "RECEIPTS"),
        ("stale", "MARKET_MEASUREMENT_STALE"),
    ],
)
def test_conflicting_parents(tmp_path, monkeypatch, fault, reason):
    args, _, _ = trial(tmp_path.resolve(), monkeypatch, fault=fault)
    if fault == "stale":
        monkeypatch.setattr(x.fc, "_now", lambda: x._utc(args["as_of"]) + timedelta(hours=1))
    with pytest.raises(ValueError, match=reason):
        x.measure(**args)


def test_partial_roles_and_foreign_anchor(tmp_path, monkeypatch):
    args, _, _ = trial(tmp_path.resolve(), monkeypatch)
    base = args["base"]
    req = args["prior"]["body"]["request"]
    x.fc.cycle._bar_roles(base, [(req, "DEVELOPMENT")], register=True)
    next((base / "roles").glob("*.json")).unlink()
    with pytest.raises(ValueError, match="PARTIAL_ROLE"):
        x.measure(**args)
    with pytest.raises(ValueError, match="SEAL"):
        x.measure(**dict(args, forecast_pin="0" * 64))
    with pytest.raises(ValueError, match="ORIGINAL"):
        x.measure(**dict(args, admission_pin="0" * 64))


def test_other_slots_and_active_context(monkeypatch):
    for slot in (True, 2, 3, 5):
        with pytest.raises(ValueError, match="SHADOW"):
            x.forecast(None, None, slot, None)
    monkeypatch.setattr(x.attribution.capture, "current_capture_binding_v0", lambda: object())
    with pytest.raises(ValueError, match="OFFLINE"):
        x.forecast(None, None, 1, None)
