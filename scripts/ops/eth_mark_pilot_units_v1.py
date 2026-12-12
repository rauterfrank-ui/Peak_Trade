"""Verified SL11 units and SL05 compatibility for disjoint ETH mark windows."""

from collections import Counter
from datetime import datetime, timezone

from scripts.ops import scheduled_eth_mark_window_v1 as runner
from src.experiments import canonical_meta_learning_v1 as meta
from src.experiments import canonical_comparison_ssot_v1 as gate

read = runner.read_v1
digest = runner.digest_v1
STATUSES = ("CORRECT", "INCORRECT", "FLAT", "LATE", "UNAVAILABLE")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def bind(base, window, revision):
    root = base / digest(window)
    plan = read(root / "plan.json")
    expected = runner.feed.plan_for(window, revision, 32)
    expected["forecast_rule"] = dict(runner.forecasts.RULE)
    if "opening_reference" in plan:
        expected["opening_reference"] = plan["opening_reference"]
    require(expected == plan, "Fensterplan oder Regel weicht ab")
    attempt = read(root / "selected.json")["attempt"]
    packet = runner.feed.verified_packet(root, plan, attempt)
    receipt = read(root / "receipt.json")
    require(
        receipt["experiment_id"] == window and receipt["source_digest"] == digest(packet),
        "Fremde Fensterquittung",
    )
    matches = []
    for path in (base / "sl08").glob("*/intake.json"):
        value = read(path)
        if value["acquisition_id"] == window:
            matches.append((path, value))
    require(len(matches) == 1, "SL08-Zuordnung fehlt oder ist mehrdeutig")
    path, intake = matches[0]
    eid = path.parent.name
    saved = runner.sl02.canonical_record_payload(
        runner.CanonicalExperimentMemoryStoreV1(base / "sl02").get(eid)
    )
    ident = saved["experiment_identity"]
    require(
        eid
        == saved["experiment_id"]
        == intake["experiment_id"]
        == runner.sl02.derive_experiment_id_v1(ident["identity_digest"]),
        "Experiment-ID weicht ab",
    )
    require(
        ident["dataset_digest"]
        == runner.sl01.domain_separated_digest("dataset", {"source_digest": digest(packet)}),
        "Datensatzbindung fehlt",
    )
    refs = {r["ref"]: r["digest"] for r in saved["artifacts"]}
    opening_name = f"sl02/sl08/{eid}/high-vol.json"
    if "opening_reference" in plan:
        obs, reason = runner.opening.observation(root, plan, receipt["decisions"][0]["received"])
        require(
            intake["opening_status"] == (reason or "HIGH_VOL_AT_START"), "wrong opening verdict"
        )
        require((opening_name in refs) == (obs is not None), "opening evidence mismatch")
        if obs is not None:
            body = runner.sl08.read_sl08_reference(
                runner.CanonicalExperimentMemoryStoreV1(base / "sl02"), eid, artifact_root=base
            )
            require(
                body["observation"] == obs
                and body["plan_digest"] == digest(plan)
                and digest(body) == intake["opening_reference_digest"],
                "foreign opening evidence",
            )
    for name, sha in refs.items():
        require(digest(read(base / name)) == sha, "SL02-Artefakt weicht ab")
    require(
        refs.get(str((root / "receipt.json").relative_to(base))) == digest(receipt),
        "SL02-Quittung fehlt",
    )
    require(
        {r["ref"]: r["digest"] for r in intake["evidence_refs"]}
        == {**refs, eid: saved["integrity"]["content_sha256"]},
        "SL08-Verweise weichen ab",
    )
    rows = runner.forecasts.evaluate_from_memory(
        base, root, saved, plan, attempt, receipt["decisions"]
    )
    require(rows == intake["second_signal_forecasts"], "SL08-Urteil weicht ab")
    counts = Counter(r["status"] for r in rows)
    require(set(counts) <= set(STATUSES), "Unbekannter Urteilstyp")

    def utc(i):
        ms = int(packet["events"][i]["mark_price_payload"]["data"][0]["ts"])
        return datetime.fromtimestamp(ms / 1000, timezone.utc).isoformat().replace("+00:00", "Z")

    horizon = dict(start=utc(0), end=utc(-1))
    unit = meta.MetaLearningExperimentUnitV1(
        experiment_identity=ident,
        evidence_created_at=intake["created_at"],
        strategy_family=saved["strategy_family"],
        hypothesis_id=saved["hypothesis_id"],
        hypothesis_kind="direction_forecast",
        search_space_id="fixed_two_mark_rule",
        parameter_region={"horizon_ms": 1000, "tolerance_ms": 500},
        regime="unstratified",
        time_horizon=horizon,
        market_universe=[plan["instrument"]],
        robustness_test_statuses={},
        backtest_metrics={"forecast_" + k.lower(): counts[k] for k in STATUSES},
    )
    return unit, dict(
        window=window,
        experiment_id=eid,
        plan_digest=digest(plan),
        rule_digest=digest(plan["forecast_rule"]),
        config=receipt["config_digest"],
        sl02=saved["integrity"]["content_sha256"],
        sl08=digest(intake),
        file=str(path),
        horizon=horizon,
        forecasts=rows,
        counts={k: counts[k] for k in STATUSES},
    )


def allowed_rules(bound):
    (a, x), (b, y) = bound
    if (
        x["rule_digest"] != y["rule_digest"]
        or x["config"] != y["config"]
        or x["horizon"]["end"] >= y["horizon"]["start"]
        or a.market_universe != b.market_universe
        or a.strategy_family != b.strategy_family
        or a.hypothesis_id != b.hypothesis_id
    ):
        return []
    return [
        gate.CompatibilityRuleV1(
            "dataset_identity",
            a.experiment_identity["dataset_digest"],
            b.experiment_identity["dataset_digest"],
        ),
        gate.CompatibilityRuleV1(
            "time_horizon",
            gate._optional_time_horizon(a.time_horizon),
            gate._optional_time_horizon(b.time_horizon),
        ),
    ]
