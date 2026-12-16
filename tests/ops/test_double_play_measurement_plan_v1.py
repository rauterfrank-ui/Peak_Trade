"""SL01 reproducibility, tamper detection and the limits of an already seen corpus."""

import json
from copy import deepcopy
from dataclasses import replace

import pytest

from scripts.ops import prepare_double_play_measurement_plan_v1 as cli
from src.experiments import canonical_experiment_identity_v1 as sl01
from src.experiments import double_play_measurement_plan_v1 as plan
from src.experiments import double_play_reopening_v1 as opening
from tests.ops.test_double_play_reopening_v1 import inputs


@pytest.fixture
def data():
    x = inputs()
    s = opening.screen(*x)
    assignment = opening.prepare_assignment([s], "a" * 64)
    sources = {name: dict(files=[name]) for name in cli.FILES}
    return dict(
        assignment=assignment,
        originals=[dict(x[0], returned=100)],
        bindings=[dict(components=sources, observations="b" * 64)],
        code=sl01.CanonicalCodeProvenanceV1("1" * 40, "CLEAN"),
        environment=dict(python_version="3.11", python_implementation="CPython"),
    )


def identities(record):
    return [v["experiment_id"] for v in record["plan"]["pairs"][0]["arms"].values()]


def test_common_inputs_distinct_arms_and_roles(data, monkeypatch):
    x = plan.assemble(**data)
    assert x == plan.assemble(**deepcopy(data))
    assert len(set(identities(x))) == 2
    p = x["plan"]
    pair = p["pairs"][0]
    assert p["parent_assignment"] == data["assignment"]["sha256"]
    assert pair["split"]["development"] == ["10", "20"]
    assert [r["reason"] for r in pair["split"]["excluded"]] == [
        "EXIT_VETO",
        "PRIOR_VETO_REQUIRES_NEW_PATH",
    ]
    assert pair["split"]["validation"] == pair["split"]["untouched_test"] == []
    assert p["rules"]["disposition"] == "INSUFFICIENT_EVIDENCE"
    assert p["rules"]["unresolved"]["minimum_coverage"] is None
    assert p["rules"]["timing"]["primary_seconds"] == 60
    assert p["rules"]["timing"]["sensitivity_seconds"] == [30, 180]
    a, b = pair["arms"].values()
    assert {k for k in a["parameters"] if a["parameters"][k] != b["parameters"][k]} == {"policy"}
    for arm in (a, b):
        sl01.validate_canonical_experiment_identity_v1(arm["identity"])
        assert arm["identity"]["parent_lineage"]["parent_lineage_ref"] == p["parent_assignment"]
        assert arm["identity"]["experiment_identity_has_runtime_authority"] is False
    for key in (
        "trading_decision_core_digest",
        "cost_model_digest",
        "dataset_digest",
        "split_policy_digest",
    ):
        assert a["identity"][key] == b["identity"][key]
    monkeypatch.setattr(plan, "time_ns", lambda: 101 * 10**9)
    first = plan.seal(x)
    monkeypatch.setattr(plan, "time_ns", lambda: 103 * 10**9)
    second = plan.seal(x)
    assert first["prepared"] == second["prepared"] and first["seal_sha256"] != second["seal_sha256"]

    def read(who):
        return plan.read_plan(
            json.loads(json.dumps(first)),
            expected=plan.assemble(**data),
            trusted_seal=first["seal_sha256"],
            reader=who,
            created_at_ns=102 * 10**9,
        )

    opt, judge = read("OPT"), read("GVEF")
    assert opt["arms"] == judge["arms"] and opt["review_refs"] == judge["review_refs"]
    assert opt["input_view"][0]["development"] == ["10", "20"]
    assert judge["input_view"][0] == pair["review"]
    assert not opt["independent_test_allowed"] and judge["authority"] == "NONE"


@pytest.mark.parametrize("source", list(cli.FILES))
def test_every_component_changes_its_own_digest_and_both_experiments(data, source):
    initial = plan.assemble(**data)
    data["bindings"][0]["components"][source]["files"].append("drift")
    after = plan.assemble(**data)
    assert set(identities(initial)).isdisjoint(identities(after))

    def arm(rec):
        return rec["plan"]["pairs"][0]["arms"]["baseline"]["identity"]

    assert arm(initial)[source + "_digest"] != arm(after)[source + "_digest"]


@pytest.mark.parametrize(
    "key",
    [
        "commit",
        "environment",
        "seed",
        "threshold",
        "forecast",
        "scoring",
        "split",
        "observation",
        "dataset",
    ],
)
def test_scientific_change_creates_new_identity(data, key, monkeypatch):
    before = plan.assemble(**data)
    rules = plan._rules()
    if key == "commit":
        data["code"] = replace(data["code"], git_sha="2" * 40)
    if key == "environment":
        data["environment"]["python_version"] = "3.12"
    if key == "seed":
        rules["seed"] = 77
    if key == "threshold":
        rules["unresolved"]["effective_sample_size"] = 20
    if key == "forecast":
        rules["forecast"]["estimate"] = "alternate"
    if key == "scoring":
        rules["evaluation"]["metrics"].append("alternate")
    if key == "split":
        data["originals"][0]["returned"] = 110
    if key == "dataset":
        data["originals"][0]["books"][0]["mark"] = "other"
    if key == "observation":
        data["bindings"][0]["observations"] = "c" * 64
    monkeypatch.setattr(plan, "_rules", lambda: rules)
    after = plan.assemble(**data)
    assert set(identities(before)).isdisjoint(identities(after))
    assert after["plan_id"] != before["plan_id"]


@pytest.mark.parametrize(
    "key", ["stamp", "arm", "threshold", "eligibility", "review", "extra", "reader", "anchor"]
)
def test_resealed_replacement_not_trusted(data, key, monkeypatch):
    monkeypatch.setattr(plan, "time_ns", lambda: 105 * 10**9)
    expected = plan.assemble(**data)
    record = deepcopy(plan.seal(expected))
    trusted = record["seal_sha256"]
    p = record["prepared"]["plan"]
    q = p["pairs"][0]
    if key == "stamp":
        record["sealed_at_ns"] -= 1
    if key == "arm":
        q["arms"]["baseline"] = q["arms"]["candidate"]
    if key == "threshold":
        p["rules"]["unresolved"]["minimum_coverage"] = 0
    if key == "eligibility":
        q["split"]["development"].append("30")
    if key == "review":
        q["review"]["independent_check"] = "PASS"
    if key == "extra":
        record["approved"] = True
    if key == "anchor":
        trusted = "f" * 64
    record["prepared"]["plan_id"] = plan.digest(p)
    record["seal_sha256"] = plan.digest({k: v for k, v in record.items() if k != "seal_sha256"})
    monkeypatch.setattr(plan, "time_ns", lambda: 107 * 10**9)
    with pytest.raises(ValueError, match="READER|READBACK"):
        plan.read_plan(
            record,
            expected=expected,
            trusted_seal=trusted,
            reader="OTHER" if key == "reader" else "GVEF",
            created_at_ns=106 * 10**9,
        )


@pytest.mark.parametrize("created", [101 * 10**9, 102 * 10**9, 104 * 10**9, True, 102.5 * 10**9])
def test_precommit_precedes_entire_reader(data, created, monkeypatch):
    monkeypatch.setattr(plan, "time_ns", lambda: 102 * 10**9)
    expected = plan.assemble(**data)
    record = plan.seal(expected)
    monkeypatch.setattr(plan, "time_ns", lambda: 103 * 10**9)
    with pytest.raises(ValueError, match="PLAN_TIME"):
        plan.read_plan(
            record,
            expected=expected,
            trusted_seal=record["seal_sha256"],
            reader="OPT",
            created_at_ns=created,
        )


def test_late_source_and_changed_windows(data, monkeypatch):
    monkeypatch.setattr(plan, "time_ns", lambda: 100 * 10**9)
    with pytest.raises(ValueError, match="SOURCE_TIME"):
        plan.seal(plan.assemble(**data))
    monkeypatch.setattr(plan.measurement, "MAX_LAG", 6)
    with pytest.raises(ValueError, match="WINDOW_CONTRACT"):
        plan.assemble(**data)


@pytest.mark.parametrize(
    "key", ["dirty", "foreign", "clock", "projection", "old_veto", "parent", "mixed_currency"]
)
def test_missing_or_unproven_evidence(data, key):
    session = data["originals"][0]
    if key == "dirty":
        data["code"] = replace(data["code"], working_tree_status="DIRTY")
    if key == "foreign":
        session["session"] = "scheduled-other"
    if key == "clock":
        session["points"][-1]["stamp"] = 2
    if key == "projection":
        session["projection"] = "wrong"
    if key == "old_veto":
        data["assignment"]["body"]["sessions"][0]["cases"][-1]["status"] = "COMMON_EXIT"
    if key == "parent":
        data["assignment"]["sha256"] = "d" * 64
    if key == "mixed_currency":
        session["currency"] = "USD"
    with pytest.raises(ValueError):
        plan.assemble(**data)


def test_cli_requires_clean_provenance_and_verified_assignment(data, monkeypatch):
    monkeypatch.setattr(
        sl01,
        "inspect_code_provenance_v1",
        lambda root: replace(data["code"], working_tree_status="DIRTY"),
    )
    with pytest.raises(ValueError, match="CLEAN_REVISION"):
        cli.reconstruct(None, None, None, None, None)
    monkeypatch.setattr(cli, "_clean", lambda: data["code"])
    monkeypatch.setattr(cli.step10, "_read", lambda *a: dict(sources=["source"]))
    monkeypatch.setattr(cli.step10, "prepare", lambda *a: data["assignment"])
    with pytest.raises(ValueError, match="WRONG_ASSIGNMENT"):
        cli.reconstruct(None, None, None, None, "other")


def test_empty_component_is_not_a_valid_hash_source(data):
    data["bindings"][0]["components"]["fee_model"] = {}
    with pytest.raises(ValueError, match="EMPTY_COMPONENT"):
        plan.assemble(**data)


def test_separate_seen_sessions_and_dependent_cutoffs(data):
    other = deepcopy(data["assignment"]["body"]["sessions"][0])
    other.update(session="scheduled-987-s5", currency="USD", instrument="BTW")
    for row in other["cases"]:
        row["decision"] = "other-" + row["decision"]
        if row["divergence"]:
            row["divergence"] = "other-" + row["divergence"]
        if row["packet"]:
            row["packet"].update(
                session=other["session"], decision=row["decision"], instrument="BTW", currency="USD"
            )
    data["assignment"] = opening.prepare_assignment(
        data["assignment"]["body"]["sessions"] + [other], "a" * 64
    )
    data["originals"].append(dict(data["originals"][0], session=other["session"], currency="USD"))
    data["bindings"].append(deepcopy(data["bindings"][0]))
    pairs = plan.assemble(**data)["plan"]["pairs"]
    assert len({a["experiment_id"] for p in pairs for a in p["arms"].values()}) == 4
    assert len({p["review_ref"] for p in pairs}) == 2
    for p in pairs:
        split = p["split"]
        assert [r["decision"] for r in split["decision_cutoffs"]] == split["development"]
        assert all(r["observed"] < r["fill"] for r in split["decision_cutoffs"])


@pytest.mark.parametrize(
    "change", ["fx", "currency", "fee", "size", "profile", "budget", "revision"]
)
def test_profile_terms_are_bound_to_originals(data, change, tmp_path, monkeypatch):
    s = data["assignment"]["body"]["sessions"][0]
    c = s["currency"]
    packet = s["cases"][0]["packet"]
    profile = dict(
        contract=dict(symbol=s["instrument"], quote_currency=c, contract_size=packet["unit"]),
        repository_sha=s["revision"],
        entry_budget={"test": True},
        fee_rate=packet["fee_rate"],
        opening_allocation_usdc="25",
        allocation_fx="1",
    )
    profile["initial_equity_" + c.lower()] = "25"
    monkeypatch.setattr(cli, "ROOT", tmp_path)
    monkeypatch.setattr(cli, "BUDGET", "budget")
    monkeypatch.setattr(cli.Path, "home", lambda: tmp_path.resolve())
    (tmp_path / "budget").write_text(json.dumps(profile["entry_budget"]))
    path = tmp_path.resolve() / ".local/state/peak_trade/scheduled-test-slots-v1/receiver"
    path = path / s["session"] / "paper-profile.json"
    path.parent.mkdir(parents=True)
    if change == "fx":
        profile["allocation_fx"] = "1.01"
    if change == "currency":
        profile["contract"]["quote_currency"] = "OTHER"
    if change == "fee":
        profile["fee_rate"] = "0.5"
    if change == "size":
        profile["contract"]["contract_size"] = "999"
    if change == "budget":
        profile["entry_budget"] = {}
    if change == "revision":
        profile["repository_sha"] = "8" * 40
    path.write_text(json.dumps(profile))
    history = dict(profile="wrong" if change == "profile" else plan.digest(profile))
    with pytest.raises(ValueError, match="REOPEN_(OPENING_FX|TERMS|PROFILE_BINDING)"):
        cli._bindings(s, history, {})
