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
    base = base.absolute()
    root = base / digest(window)
    require(root.resolve() == root, "ETH_FOREIGN_WINDOW")
    plan = read(root / "plan.json")
    expected = runner.feed.plan_for(window, revision, 32)
    expected["forecast_rule"] = dict(runner.forecasts.RULE)
    if "opening_reference" in plan:
        expected["opening_reference"] = plan["opening_reference"]
    require(expected == plan, "Fensterplan oder Regel weicht ab")
    attempt = read(root / "selected.json")["attempt"]
    require(
        isinstance(attempt, str)
        and len(attempt) == 32
        and all(ch in "0123456789abcdef" for ch in attempt),
        "ETH_FOREIGN_ATTEMPT",
    )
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
    require(len(refs) == len(saved["artifacts"]), "ETH_DUPLICATE_ARTIFACT")
    require(len(intake["evidence_refs"]) == len(refs) + 1, "ETH_DUPLICATE_INTAKE_REF")
    for name, sha in refs.items():
        artifact = base / name
        require(
            artifact.resolve() == artifact
            and artifact.is_relative_to(base.resolve())
            and not name.startswith("/"),
            "ETH_FOREIGN_ARTIFACT",
        )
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


def verify_failure_binding(base, evidence_root, unit, failure):
    """Resolve the decision attachment against the sealed window, never its filename alone."""
    eid = failure["experiment_id"]
    refs = failure["evidence_refs"]
    artifacts = [r for r in refs if r["kind"] == "STORE_RELATIVE"]
    require(len(refs) == 2 and len(artifacts) == 1, "ETH_FAILURE_REFERENCE_COUNT")
    ref = artifacts[0]
    path = evidence_root / ref["ref"]
    require(
        base.is_absolute()
        and base.is_dir()
        and base.resolve() == base
        and evidence_root.is_absolute()
        and evidence_root.is_dir()
        and evidence_root.resolve() == evidence_root
        and not ref["ref"].startswith("/")
        and path.resolve() == path
        and path.is_relative_to(evidence_root)
        and path.is_file(),
        "ETH_FAILURE_PATH",
    )
    link = read(path)
    require(isinstance(link, dict) and isinstance(link.get("forecast"), dict), "ETH_FAILURE_FORMAT")
    require(
        set(link)
        == {
            "window",
            "experiment",
            "forecast",
            "decision",
            "ordinal",
            "decisions",
            "intake_digest",
            "core_ref",
        }
        and type(link["ordinal"]) is int
        and type(link["decisions"]) is int
        and 0 <= link["ordinal"] < link["decisions"],
        "ETH_FAILURE_FORMAT",
    )
    require(digest(link) == ref["digest"] and link["experiment"] == eid, "ETH_FAILURE_EXPERIMENT")

    identity = unit["experiment_identity"]
    window = link["window"]
    original, proof = bind(base, window, identity["git_sha"])
    require(
        proof["experiment_id"] == eid
        and original.experiment_identity == identity
        and original.hypothesis_id == unit["hypothesis_id"] == failure["hypothesis_id"]
        and original.hypothesis_kind == unit["hypothesis_kind"]
        and original.evidence_created_at == unit["evidence_created_at"]
        and original.time_horizon == unit["time_horizon"]
        and original.parameter_region == unit["parameter_region"] == failure["parameter_region"]
        and original.strategy_family == unit["strategy_family"]
        and original.regime == unit["regime"]
        and original.search_space_id == unit["search_space_id"]
        and list(original.market_universe) == unit["market_universe"]
        and original.robustness_test_statuses == unit["robustness_test_statuses"]
        and original.backtest_metrics == unit["backtest_metrics"]
        and dict(kind="EXPERIMENT_RECORD", ref=eid, digest=proof["sl02"]) in refs
        and proof["sl08"] == link["intake_digest"],
        "ETH_FAILURE_LINEAGE",
    )
    forecasts = [
        row for row in proof["forecasts"] if row["forecast_id"] == link["forecast"]["forecast_id"]
    ]
    require(len(forecasts) == 1, "ETH_FAILURE_FORECAST_ID")
    forecast = forecasts[0]
    ordinal = forecast["signal"]["ordinal"]
    decision = forecast["core_decision_id"]
    require(
        decision
        and forecast["status"] == "INCORRECT"
        and digest(forecast) == digest(link["forecast"])
        and link["decision"] == decision
        and link["ordinal"] == ordinal,
        "ETH_FAILURE_DECISION",
    )
    root = base / digest(window)
    receipt = read(root / "receipt.json")
    intake = read(base / "sl08" / eid / "intake.json")
    require(
        digest(intake) == proof["sl08"]
        and intake["decisions"] == receipt["decisions"]
        and len(receipt["decisions"]) == link["decisions"]
        and len([r for r in receipt["decisions"] if r["decision_id"] == decision]) == 1,
        "ETH_FAILURE_DECISION_SEQUENCE",
    )
    row = receipt["decisions"][ordinal]
    core_path = runner.core_directory(root, receipt) / runner.core_filename(decision)
    core = read(core_path)
    expected = dict(
        kind="STORE_RELATIVE", ref=core_path.relative_to(base).as_posix(), digest=digest(core)
    )
    require(
        row["decision_id"] == decision
        and expected["digest"] == row["core_digest"]
        and expected == link["core_ref"]
        and expected in intake["evidence_refs"],
        "ETH_FAILURE_CORE",
    )
    packet = runner.feed.verified_packet(
        root, read(root / "plan.json"), read(root / "selected.json")["attempt"]
    )
    require(digest(packet) == receipt["source_digest"], "ETH_FAILURE_PACKET")
    runner.verify_core(core, row, packet["events"][ordinal], window, digest(packet), ordinal)
    return dict(
        experiment_id=eid,
        forecast_id=forecast["forecast_id"],
        decision_id=decision,
        failure_record_id=failure["failure_record_id"],
        evidence_digest=ref["digest"],
        sl08_digest=proof["sl08"],
    )
