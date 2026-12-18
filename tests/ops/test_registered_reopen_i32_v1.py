"""I32. Prospective controls must reach the disposable test-reference consumer."""

from contextlib import contextmanager
from copy import deepcopy
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

import pytest

from scripts.ops import prepare_double_play_acceptance_v1 as acceptance
from scripts.ops import prepare_double_play_test_recovery_v1 as archive
from scripts.ops import verify_registered_reopen_i32_v1 as cli
from src.experiments import double_play_test_recovery_v1 as reader
from src.experiments.double_play_comparison_lock_v1 import digest, sealed
from tests.ops import test_double_play_test_recovery_v1 as fixtures

NS = 10**9


@pytest.fixture(scope="module")
def proof():
    return fixtures.proof.__wrapped__()


def make(proof, **criteria):
    with pytest.MonkeyPatch.context() as patch:
        return fixtures.source(patch, proof, 100, **criteria)


@pytest.fixture(scope="module")
def positive(proof):
    return make(proof, minimum_net_improvement="7.115")


@pytest.fixture
def case(positive):
    return deepcopy(positive)


def assess(b, at=522):
    return reader.assess(b, trusted=digest(b), now=at * NS)["body"]


def refresh(b):
    # Rebuild downstream receipts so only the targeted semantic check can reject the case.
    p, r = b["plan"], b["receipt"]
    r.update(loaded=deepcopy(p), plan=digest(p))
    b["anchors"].update(plan=digest(p), receipt=digest(r))
    v = fixtures.old.previous.verdict(b["development"], b["independent"], p, r)
    for k, item in b["checks"].items():
        b["checks"][k] = sealed(dict(item["body"], validation=v["sha256"]))
        b["anchors"]["checks"][k] = b["checks"][k]["sha256"]


def test_equal_registered_minimum_reaches_review_only(case):
    before = deepcopy(case)
    p = assess(case)
    assert case == before
    assert p["action"] == "PROPOSE" and p["registration"] == case["plan"]["registration"]
    assert p["authority"] == "NONE" and p["productive_apply_authorized"] is False
    assert p["champion_swapped"] is False
    assert set(p).isdisjoint({"receipt", "observations", "criteria", "returns", "registrations"})


@pytest.mark.parametrize(
    "criteria,reason",
    [
        (dict(minimum_net_improvement="1000"), "BELOW_REGISTERED_NET"),
        (
            dict(minimum_net_improvement="7.11500000000000000000000000000001"),
            "BELOW_REGISTERED_NET",
        ),
        (dict(independent_sessions=2), "INSUFFICIENT_SESSIONS"),
        (dict(effective_sample_size="1.5"), "INSUFFICIENT_SAMPLE"),
    ],
)
def test_precommitted_limits_override_positive_label(proof, criteria, reason):
    b = make(proof, **criteria)
    assert b["receipt"]["status"] == "CONFIRMED"
    assert Decimal(b["independent"]["body"]["observations"]["step18"]["observed"]) == Decimal(
        "7.115"
    )
    p = assess(b)
    assert p["action"] == "WAIT" and p["reason"] == reason


def test_absent_orders_never_reach_the_proposal_stage(case, monkeypatch):
    del case["registrations"]
    assert assess(case)["reason"] == "MISSING_REGISTRATION"

    with contextmanager(fixtures.trial.__wrapped__)(monkeypatch, [case]) as trial:
        trial.read(500)
        trial.send(522, "REVIEW", bundle=case)
        assert trial.body["stage"] == "READY" and trial.body["proposal"] is None
        with pytest.raises(ValueError, match="STAGE"):
            trial.send(524, "SWITCH", permit={})


@pytest.mark.parametrize("slot", ["4", "5"])
def test_self_resealed_criteria_fail_against_joint_freeze(case, slot):
    request = case["registrations"][slot]["body"]
    request["request"]["criteria"]["minimum_net_improvement"]["value"] = "0"
    case["registrations"][slot] = sealed(request)
    with pytest.raises(ValueError, match="SEAL"):
        assess(case)


@pytest.mark.parametrize("change", ["order", "model", "criteria", "start"])
def test_resealed_plan_still_needs_original_orders_and_model(case, change):
    s = case["study"]["body"]
    data = dict(
        orders=deepcopy(s["orders"]),
        model=s["spec"]["model"],
        criteria=case["registrations"]["5"]["body"]["request"]["criteria"],
    )
    if change == "order":
        data["orders"]["4"] = digest("unrelated")
    elif change == "start":
        case["plan"]["start"] = 411 * NS
    else:
        data[change] = digest("unrelated")
    case["plan"]["registration"] = digest(data)
    refresh(case)
    with pytest.raises(ValueError, match="PLAN_BINDING"):
        assess(case)


@pytest.mark.parametrize("domain", ["costs", "risk", "multiple_testing"])
def test_pass_for_another_policy_is_inapplicable(case, domain):
    case["checks"][domain]["body"]["criterion"] = digest("other")
    refresh(case)
    with pytest.raises(ValueError, match="REVIEW_METHOD"):
        assess(case)


@pytest.mark.parametrize("field", ["uncertainty", "boundary", "stopping"])
@pytest.mark.parametrize("key", ["method", "status", "evidence"])
def test_unsupported_verdict_cannot_promote(case, field, key):
    detail = case["receipt"][field]
    detail[key] = dict(method=digest("wrong"), status="UNKNOWN", evidence="")[key]
    refresh(case)
    if key == "status":
        assert assess(case)["reason"] == "UNCONFIRMED_METHOD"
    else:
        with pytest.raises(ValueError, match="VERDICT_METHOD"):
            assess(case)


@pytest.mark.parametrize("n", ["2", "0", "-1", "NaN", "Infinity", True])
def test_effective_count_cannot_include_shadow_or_development(case, n):
    case["receipt"]["uncertainty"]["effective_sample_size"] = n
    refresh(case)
    with pytest.raises(ValueError, match="SAMPLE|NUMBER"):
        assess(case)


def test_expiry_and_smaller_effective_sample(case):
    assert assess(case, 899)["action"] == "PROPOSE"
    assert assess(case, 900)["reason"] == "EXPIRED_REGISTRATION"
    case["receipt"]["uncertainty"]["effective_sample_size"] = ".9"
    refresh(case)
    assert assess(case)["reason"] == "INSUFFICIENT_SAMPLE"


@pytest.mark.parametrize("slot,key", [("2", "development"), ("5", "independent")])
def test_same_net_but_different_execution_rejected(case, slot, key):
    altered = case[key]["body"]
    altered["observations"]["step20"]["paths"]["candidate"]["events"][1]["status"] = "BLOCKED"
    case[key] = sealed(altered)
    case["anchors"][key] = case[key]["sha256"]
    assert case["returns"][slot]["body"]["trace"]["step18"] == altered["observations"]["step18"]
    with pytest.raises(ValueError, match="MEASUREMENT"):
        assess(case)


@pytest.mark.parametrize("role", ["baseline", "candidate"])
@pytest.mark.parametrize("status", ["BLOCKED", "NO_FILL"])
def test_intent_without_execution_and_later_pause_dont_count(case, role, status):
    observed = case["independent"]["body"]["observations"]
    assert reader._execution_coverage(observed) == (1, 1, True)
    observed["step20"]["paths"][role]["events"][1]["status"] = status
    assert reader._execution_coverage(observed) == (1, 0, False)
    assert (
        reader._registered_review(case, case["study"]["body"], 522 * NS) == "UNCONFIRMED_EXECUTION"
    )


def test_failed_common_attempt_remains_in_coverage_denominator(case):
    observed = case["independent"]["body"]["observations"]
    streams = [observed["step20"]["paths"][k]["events"] for k in ("baseline", "candidate")]
    for stream in [*streams, observed["step21"]["calls"]]:
        failed = dict(stream[1], decision="previous", event=digest("previous"), status="NO_FILL")
        stream.insert(1, failed)
    assert reader._execution_coverage(observed) == (2, 1, True)
    assert (
        reader._registered_review(case, case["study"]["body"], 522 * NS) == "INSUFFICIENT_COVERAGE"
    )


def test_historical_reader_and_fixture_are_exact_pins(monkeypatch):
    assert sha256(Path(reader.__file__).read_bytes()).hexdigest() == archive.I32_READER
    assert sha256(Path(fixtures.__file__).read_bytes()).hexdigest() == acceptance.I32_REHEARSAL_TEST
    original = sealed(
        dict(
            versions={archive.PORTFOLIO: archive.I13_PORTFOLIO, "reader": archive.I14_READER},
            permission=None,
        )
    )
    monkeypatch.setattr(archive, "I14_PACKET", original["sha256"])
    new = dict(
        versions={archive.PORTFOLIO: archive.I25_PORTFOLIO, "reader": archive.I32_READER},
        permission=None,
    )
    assert archive.verify_reference(original, sealed(new))["verified"] == original["sha256"]
    for changed in (
        dict(new, permission=True),
        dict(new, versions=dict(new["versions"], reader=digest("other"))),
    ):
        with pytest.raises(ValueError, match="REFERENCE"):
            archive.verify_reference(original, sealed(changed))


@pytest.mark.parametrize(
    "attack",
    [
        "selection",
        "revision",
        "currency",
        "baseline",
        "candidate",
        "independent",
        "duplicate",
        "reader",
        "history",
        "shadow",
        "slot",
    ],
)
def test_historical_slot_role_cannot_substitute_for_registration(monkeypatch, attack):
    registration = dict(
        readback=dict(replay_sha256=cli.CURRENT_REPLAY),
        draft="d",
        unresolved=["open"],
        registered_pairs=0,
        first_decision=None,
        generation_change=None,
    )
    replay = dict(
        registration=registration,
        independent_improvement=None,
        sessions=[
            dict(
                replay=sealed(
                    dict(
                        binding=dict(session="p", native="F", currency="USD", selection="chosen"),
                        revision="r",
                        paths=dict(baseline="a", candidate="b"),
                        reached=1,
                        paired=0,
                    )
                )
            )
        ],
    )
    old = dict(registration, readback=dict(replay_sha256=cli.PRIOR_REPLAY))
    monkeypatch.setattr(cli, "I31", digest(dict(replay, registration=old)))
    slot = dict(
        session="p",
        mode="PAPER",
        role="INDEPENDENT",
        selection="chosen",
        status="NO_PRIOR_I12_ORDER",
    )
    generation = dict(run="100", revision="r", slots=[slot, dict(slot, session="s", mode="SHADOW")])
    paper = dict(
        session="p",
        registered=False,
        role="HISTORICAL_ONLY",
        instrument="F",
        currency="USD",
        effect=None,
        accounts=dict(baseline=dict(path="a"), candidate=dict(path="b")),
    )
    study = dict(
        registered_pairs=0,
        registered_measurements=0,
        unresolved={"open": None},
        drafts=dict(REOPEN=dict(pin="d")),
        inventory=[generation],
        shadow=[dict(session="s", measurement=None)],
        paper=[paper],
        next="WAIT",
    )
    result = cli.reconcile(study, sealed(replay))["body"]
    assert result["registered_pairs"] == 0 and result["independent_improvement"] is None
    assert not result["registration_allowed"] and not result["training_allowed"]
    if attack == "independent":
        paper["registered"] = True
    elif attack == "reader":
        registration["readback"]["replay_sha256"] = digest("unbound")
    elif attack == "history":
        replay["independent_improvement"] = True
    elif attack == "currency":
        paper["currency"] = "USDT"
    elif attack in ("baseline", "candidate"):
        paper["accounts"][attack]["path"] = digest("unrelated")
    elif attack == "duplicate":
        generation["slots"].append(slot)
    elif attack == "revision":
        generation["revision"] = "other"
    elif attack == "shadow":
        study["shadow"][0]["measurement"] = 0
    elif attack == "slot":
        slot["status"] = "REGISTERED"
    else:
        slot["selection"] = "another"
    with pytest.raises(ValueError, match="I32_"):
        cli.reconcile(study, sealed(replay))
