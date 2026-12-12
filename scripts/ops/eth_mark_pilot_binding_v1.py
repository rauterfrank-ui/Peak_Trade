"""Research-only two-stage binding for the ETH rate pilot. Never starts a capture."""

from dataclasses import replace
from fractions import Fraction

from scripts.ops import scheduled_eth_mark_window_v1 as runner
from src.experiments import canonical_meta_learning_v1 as sl11
from src.experiments.canonical_research_prepared_execution_v1 import digest_v1, publish_v1, read_v1

HYPOTHESIS = "eth-rate-4ffeef9374fab762126bb839cfbaba7674db2c2acb891ffbedfc5a1fcbba757c"
METRIC = "forecast_correct_rate"
require = runner.feed.require
stamp = runner.feed.stamp


def _window(acquisition, revision):
    return dict(
        runner.feed.plan_for(acquisition, revision, 32), forecast_rule=runner.forecasts.RULE
    )


def _plans(pilot, ordinal, isolated):
    require(
        pilot["hypothesis"] == HYPOTHESIS == "eth-rate-" + digest_v1(pilot["protocol"])
        and pilot["protocol"]["rule"] == runner.forecasts.RULE
        and pilot["scope"] == "RESEARCH_ONLY",
        "wrong pilot protocol",
    )
    pairs = pilot["pairs"]
    require(
        [p["pair"] for p in pairs] == list(range(1, 11)) and 1 <= ordinal <= 10,
        "wrong pair sequence",
    )
    slots = [p[k] for p in pairs for k in ("source", "follow")]
    times = [stamp(slot["start"]) for slot in slots]
    require(
        times == sorted(set(times))
        and stamp(pilot["created"]) < times[0]
        and len({s["acquisition"] for s in slots}) == 20,
        "invalid pilot schedule",
    )
    pair = pairs[ordinal - 1]
    plans = []
    for slot in (pair["source"], pair["follow"]):
        name = slot["acquisition"]
        require(digest_v1(_window(name, pilot["revision"])) == slot["plan"], "wrong planned window")
        if isolated:
            name = f"eth-isolated-pair{ordinal}-" + name
        plans.append(_window(name, pilot["revision"]))
    return pair, *plans


def _measurement(base, plan, eid):
    acquisition = plan["experiment_id"]
    root = base / digest_v1(acquisition)
    require(read_v1(root / "plan.json") == plan, "foreign acquisition plan")
    attempt = read_v1(root / "selected.json")["attempt"]
    starts = [read_v1(p) for p in (root / "attempts").glob("*/start.json")]
    require(starts and all(s["plan"] == digest_v1(plan) for s in starts), "foreign attempt")
    packet = runner.feed.verified_packet(root, plan, attempt)
    receipt = read_v1(root / "receipt.json")
    saved = runner.sl02.canonical_record_payload(
        runner.CanonicalExperimentMemoryStoreV1(base / "sl02").get(eid)
    )
    ident = saved["experiment_identity"]
    intake = read_v1(base / "sl08" / eid / "intake.json")
    require(
        eid
        == runner.sl02.derive_experiment_id_v1(ident["identity_digest"])
        == saved["experiment_id"]
        == intake["experiment_id"]
        and intake["created_at"] == saved["created_at"]
        and intake["acquisition_id"] == receipt["experiment_id"] == acquisition
        and receipt["source_digest"] == digest_v1(packet)
        and ident["dataset_digest"]
        == runner.sl01.domain_separated_digest("dataset", {"source_digest": digest_v1(packet)}),
        "wrong SL02 target or dataset",
    )
    refs = {r["ref"]: r["digest"] for r in saved["artifacts"]}
    require(
        refs.get(str((root / "receipt.json").relative_to(base))) == digest_v1(receipt)
        and {r["ref"]: r["digest"] for r in intake["evidence_refs"]}
        == {**refs, eid: saved["integrity"]["content_sha256"]},
        "wrong SL02 evidence",
    )
    rows = runner.forecasts.evaluate_from_memory(
        base, root, saved, plan, attempt, receipt["decisions"]
    )
    require(rows == intake["second_signal_forecasts"], "SL08 verdict mismatch")
    statuses = [row["status"] for row in rows]
    denominator = sum(statuses.count(s) for s in ("CORRECT", "INCORRECT", "FLAT"))
    require(denominator > 0, "empty rate denominator")
    return dict(
        eid=eid,
        identity=ident,
        rate=str(Fraction(statuses.count("CORRECT"), denominator)),
        sl02=saved["integrity"]["content_sha256"],
        sl08=digest_v1(intake),
        first_exchange=int(packet["events"][0]["mark_price_payload"]["data"][0]["ts"]) / 1000,
        first=min(stamp(s["started"]) for s in starts),
        created=intake["created_at"],
    )


def _prediction(pilot, pair, source, follow, measurement):
    return dict(
        plan=digest_v1(pilot),
        pair=pair,
        hypothesis=HYPOTHESIS,
        source=measurement["eid"],
        sl02=measurement["sl02"],
        sl08=measurement["sl08"],
        source_acquisition=source["experiment_id"],
        target_acquisition=follow["experiment_id"],
        target_plan=digest_v1(follow),
        rule=digest_v1(follow["forecast_rule"]),
        metric=METRIC,
        source_class=sl11.RESEARCH_PUBLIC_OKX_MARK,
        forecast=measurement["rate"],
        baseline=pilot["protocol"]["calibration"]["baseline"],
    )


def _check_start(measurement, slot, isolated):
    if not isolated:
        require(0 <= measurement["first"] - stamp(slot["start"]) < 180, "outside scheduled slot")


def freeze(base, directory, pilot, ordinal, source_eid, *, isolated=False):
    """Call after the source verdict and before any target attempt. Persist once per pair."""
    pair, source, follow = _plans(pilot, ordinal, isolated)
    m = _measurement(base, source, source_eid)
    _check_start(m, pair["source"], isolated)
    prediction = _prediction(pilot, pair, source, follow, m)
    publish_v1(directory / "prognose.json", prediction)
    stored = read_v1(directory / "prognose.json")
    ack_path = directory / "vorab.json"
    if not ack_path.exists():
        require(
            not (base / digest_v1(follow["experiment_id"]) / "attempts").exists(),
            "target capture already started",
        )
        publish_v1(ack_path, dict(readback=runner.feed.now(), digest=digest_v1(stored)))
    ack = read_v1(ack_path)
    require(ack["digest"] == digest_v1(prediction), "wrong readback")
    return ack


def resolve(base, directory, pilot, ordinal, source_unit, target_eid, *, isolated=False):
    """Return the source SL11 unit with its later observation and the target provenance."""
    pair, source, follow = _plans(pilot, ordinal, isolated)
    frozen = read_v1(directory / "prognose.json")
    ack = read_v1(directory / "vorab.json")
    m = _measurement(base, source, frozen["source"])
    require(
        source_unit.experiment_identity == m["identity"]
        and frozen == _prediction(pilot, pair, source, follow, m)
        and ack["digest"] == digest_v1(frozen),
        "wrong source or frozen prediction",
    )
    target = _measurement(base, follow, target_eid)
    _check_start(m, pair["source"], isolated)
    _check_start(target, pair["follow"], isolated)
    require(
        stamp(pilot["created"])
        <= m["first"]
        <= stamp(m["created"])
        <= stamp(ack["readback"])
        < target["first"]
        <= stamp(target["created"])
        and stamp(ack["readback"]) < target["first_exchange"],
        "invalid knowledge time",
    )
    outcome = sl11.MetaLearningLaterOutcomeV1(
        metric_name=METRIC,
        value=float(Fraction(target["rate"])),
        observed_surface=sl11.RESEARCH_PUBLIC_OKX_MARK,
        observed_at=target["created"],
    )
    require(source_unit.later_outcome in (None, outcome), "conflicting later outcome")
    unit = replace(
        source_unit,
        backtest_metrics={**source_unit.backtest_metrics, METRIC: float(Fraction(m["rate"]))},
        later_outcome=outcome,
    )
    proof = dict(
        contract="eth_mark_pilot_binding_v1",
        isolated=isolated,
        prediction=digest_v1(frozen),
        readback=digest_v1(ack),
        target_acquisition=follow["experiment_id"],
        target_eid=target_eid,
        source_eid=m["eid"],
        target_sl02=target["sl02"],
        target_sl08=target["sl08"],
        target_rate=target["rate"],
    )
    publish_v1(directory / "aufloesung.json", proof)
    return unit, read_v1(directory / "aufloesung.json")
