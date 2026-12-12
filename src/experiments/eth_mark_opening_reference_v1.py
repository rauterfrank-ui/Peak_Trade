"""Independent, pre-start public mark observation for one scheduled research window."""

import hashlib
import subprocess
from dataclasses import replace
from datetime import datetime, timedelta, timezone

from src.experiments import eth_okx_mark_service_v1 as feed
from src.experiments import canonical_meta_learning_v1 as meta
from src.experiments import canonical_regime_aware_evaluation_v1 as sl08
from src.experiments.canonical_experiment_memory_v1 import canonical_record_payload
from src.experiments.high_vol_research_followup_v1 import reference_for_start
from src.experiments.canonical_research_prepared_execution_v1 import digest_v1, publish_v1, read_v1

SOURCE = "RESEARCH_PUBLIC_OKX_MARK"
RULE = "eth.final-minute-mark.volatility.v1"
SCHEMA = "eth_scheduled_opening_mark_v1"


def window_start(plan):
    return datetime.strptime(plan["experiment_id"], "eth-mark-%Y%m%dT%H%MZ").replace(
        tzinfo=timezone.utc
    )


def prepare(root, plan):
    start = window_start(plan)
    close = start - timedelta(minutes=1)
    requested = datetime.now(timezone.utc)
    if not close <= requested < start:
        raise ValueError("opening reference requires the minute before the scheduled start")
    policy = dict(rule=RULE, source=SOURCE, deadline=start.isoformat(), url=feed.URLS["marks"])
    plan = dict(plan, opening_reference=policy)
    publish_v1(root / "plan.json", plan)
    path = root / "opening-page.json"
    if not path.exists():
        raw = subprocess.check_output(
            ["curl", "-qfsS", "--max-time", "5", policy["url"]], text=True
        )
        received = datetime.now(timezone.utc)
        if received >= start:
            raise ValueError("opening reference arrived after deadline")
        page = dict(
            path="/api/v5/market/history-mark-price-candles",
            params=dict(instId=feed.INSTRUMENT, bar="1m"),
            requested=requested.isoformat(),
            received=received.isoformat(),
            sha256=hashlib.sha256(raw.encode()).hexdigest(),
        )
        reference = dict(
            instrument=feed.INSTRUMENT,
            source_class=SOURCE,
            end_close=close.isoformat(),
            manifest=dict(
                schema=SCHEMA,
                instrument=feed.INSTRUMENT,
                end=(close - timedelta(minutes=1)).isoformat(),
                pages=[page],
            ),
            pages=[dict(page=page, raw=raw)],
        )
        reference_for_start(
            reference,
            instrument=feed.INSTRUMENT,
            source_class=SOURCE,
            decision_time=start.isoformat(),
        )
        publish_v1(path, dict(plan=digest_v1(plan), reference=reference))
    packet = read_v1(path)
    if packet["plan"] != digest_v1(plan):
        raise ValueError("foreign opening page")
    seal = root / "opening-seal.json"
    if not seal.exists():
        persisted = datetime.now(timezone.utc)
        if persisted >= start:
            raise ValueError("opening page not persisted before deadline")
        publish_v1(seal, dict(page=digest_v1(packet), persisted=persisted.isoformat()))


def observation(root, plan, first_received):
    start = window_start(plan)
    expected = dict(rule=RULE, source=SOURCE, deadline=start.isoformat(), url=feed.URLS["marks"])
    if plan["opening_reference"] != expected:
        raise ValueError("foreign opening reference policy")
    if datetime.fromisoformat(first_received) < start:
        raise ValueError("first window observation precedes start")
    if not (root / "opening-seal.json").exists():
        return None, "MISSING_PRESTART_SEAL"
    packet = read_v1(root / "opening-page.json")
    seal = read_v1(root / "opening-seal.json")
    reference = packet["reference"]
    (item,) = reference["pages"]
    page = item["page"]
    requested, received, persisted = (
        datetime.fromisoformat(t) for t in (page["requested"], page["received"], seal["persisted"])
    )
    if not (
        packet["plan"] == digest_v1(plan)
        and seal["page"] == digest_v1(packet)
        and reference["manifest"]["schema"] == SCHEMA
        and reference["manifest"]["pages"] == [page]
        and start - timedelta(minutes=1) <= requested <= received <= persisted < start
        and datetime.fromisoformat(reference["end_close"]) == start - timedelta(minutes=1)
    ):
        raise ValueError("opening reference time or window binding mismatch")
    return reference_for_start(
        reference, instrument=feed.INSTRUMENT, source_class=SOURCE, decision_time=start.isoformat()
    )


def publish_meta(base, unit, proof, store):
    """Separate point observation. Window-wide forecast metrics retain their own scope."""
    eid = proof["experiment_id"]
    body = sl08.read_sl08_reference(store, eid, artifact_root=base)
    obs = body["observation"]
    point = replace(
        unit,
        opening_reference_digest=digest_v1(body),
        regime=obs["research_label"],
        hypothesis_kind="opening_regime",
        search_space_id="fixed_opening_volatility_rule",
        parameter_region={
            "mapping_version": obs["mapping_version"],
            "vol_lookback": obs["rule"]["vol_lookback"],
            "vol_high_threshold": obs["rule"]["vol_high_threshold"],
        },
        time_horizon=dict(start=obs["decision_as_of"], end=obs["decision_as_of"]),
        backtest_metrics=dict(annualized_volatility=obs["annualized_volatility"]),
    )
    result = meta.build_canonical_meta_learning_v1(
        meta.CanonicalMetaLearningRequestV1(
            units=(point,),
            created_at=unit.evidence_created_at,
            policy=meta.canonical_meta_learning_policy_v1(),
        )
    )

    record = canonical_record_payload(result)
    if record["input_lineage"]["experiment_ids"] != [eid]:
        raise ValueError("foreign opening regime in SL11")
    path = base / "sl11" / eid / "opening.json"
    publish_v1(
        path,
        dict(
            experiment_id=eid,
            sl08_intake=proof["sl08"],
            reference=digest_v1(body),
            regime=point.regime,
            horizon=point.time_horizon,
            meta=record,
        ),
    )
    return read_v1(path)
