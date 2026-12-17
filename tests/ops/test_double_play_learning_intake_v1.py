"""I08 exercises only isolated copies. Never launch research or admit a test slot."""

from copy import deepcopy
from decimal import Decimal as D
import json
import shutil

import pytest

from src.experiments import double_play_learning_intake_v1 as x
from src.experiments.double_play_learning_intake_v1 import digest, sealed

DAY = "2026-01-02T"
T = DAY + "00:00:00Z"
END = DAY + "02:00:00Z"
KNOWN = DAY + "02:03:00Z"
START = DAY + "02:04:00Z"
DONE = DAY + "02:05:00Z"
SHA = "a" * 40


def native(slot=2):
    session = f"scheduled-123-s{slot}"
    shadow = slot in (1, 4)
    parent = digest(["export", slot])
    common = dict(slot=slot, surface=x.SLOTS[slot], instrument="i", native="n")
    kind = "LOG_RETURN" if shadow else "NET_PNL_QUOTE_CURRENCY"
    measurement = dict(decision_at=T)
    if shadow:
        measurement.update(
            decision_ref="d",
            measurement_start=T,
            measurement_end=END,
            bars=2,
            interval="PT1H",
            family="MARK_PRICE",
            basis="O4_BAR_CLOSE_FINALIZED",
        )
        outcome = dict(
            kind="SHADOW_COUNTERFACTUAL",
            log_return=-0.02,
            n_bars=2,
            horizon_start=T,
            horizon_end=END,
        )
    else:
        measurement.update(
            opening_decision="d",
            currency="USD",
            episode="ep",
            closing_decision="close",
            close_at=END,
            digest=digest("source"),
        )
        outcome = dict(
            kind="PAPER_SIMULATED_POSITION_OUTCOME",
            currency="USD",
            simulated_net_pnl="2",
            realized_pnl="3",
            fees="1",
            funding_pnl="0",
            slippage_already_reflected_in_fill_prices=".5",
        )
    b = dict(
        **common,
        session=session,
        review_key=digest("case"),
        source_digest=digest("source"),
        decision="d",
        measurement=measurement,
        observed_at=END,
        known_at=KNOWN,
        authority="NONE",
        provenance=digest("provenance"),
        initial_selection=digest("initial"),
        run=json.dumps(["repository", "workflow", 1, "main", "schedule", 123, SHA, 1]),
    )
    p = dict(
        instrument_id="i",
        venue_native_id="n",
        decision_event_ref="d",
        lineage_digest=b["source_digest"],
        provenance_digest=b["provenance"],
        evaluation_horizon="h",
        outcome_scalar_kind=kind,
        decision_timestamp_utc=T,
        evaluation_timestamp_utc=END,
        fill_source_type="NO_FILL" if shadow else "SIMULATED",
    )
    state = dict(source_learning_state_record_ref="state", state_scope_id="scope", state_version=1)
    evidence = dict(
        **state, content_hash=parent, decision_event_ref="d", outcome_evidence_provenance=p
    )
    opt = dict(
        **state,
        learning_evidence_digest=parent,
        status="ACCEPTED_OFFLINE_RESEARCH_INPUT",
        external_effect_authorized=False,
        promotion_authority="NONE",
        optimization_productive_authority="NONE",
    )
    packet = dict(
        schema="scheduled_offline_learning.v1",
        authority="NONE",
        binding=b,
        learning_evidence=evidence,
        optimization_admission=opt,
    )
    data = dict(
        learning_digest=parent,
        authority="NONE",
        binding=deepcopy(b),
        admission=digest(packet),
        outcome=outcome,
    )
    sample = dict(
        learning_digest=parent,
        decision="d",
        source=b["source_digest"],
        known_at=KNOWN,
        decision_at=T,
        case=session + "/" + b["review_key"],
        experiment=digest("experiment"),
        value=1,
        scope=dict(**common, horizon="h", git_sha=SHA, currency=None if shadow else "USD"),
    )
    chain = dict(
        status="MECHANISM_PASS",
        authority="NONE",
        learning_digest=parent,
        decision_event_ref="d",
        productive_apply_authorized=False,
        source=dict(session=session, review_key=b["review_key"], admission=digest(packet)),
    )
    done = dict(deepcopy(chain), started_utc=START, completed_utc=DONE)
    return packet, data, sample, chain, done


def episode():
    return dict(
        episode="ep",
        source_digest=digest("source"),
        currency="USD",
        observed_at=END,
        realized="3",
        funding_signed="0",
        fees="1",
        slippage_in_fill=".5",
        net="2",
        costs=dict(
            turnover_quote="203",
            fees_quote="1",
            slippage_in_fill_quote=".5",
            funding_signed_quote="0",
        ),
        fills=[
            dict(
                episode_fill_role="OPEN",
                fill_id="f1",
                decision_id="d",
                decision_observed_at_utc=T,
                episode_contracts="1",
                notional="100",
                fee=".4",
            ),
            dict(
                episode_fill_role="CLOSE",
                fill_id="f2",
                decision_id="close",
                episode_contracts="1",
                notional="103",
                fee=".6",
            ),
        ],
    )


def projection(case):
    b = case["binding"]
    packet = dict(
        authority="NONE",
        scope="OFFLINE_SOURCE_ONLY",
        revision=SHA,
        identity={k: b[k] for k in ("slot", "session", "run", "surface")},
        instrument="i",
        native="n",
        initial_selection=b["initial_selection"],
        source=dict(
            kind="SIMULATED_CLOSED_EPISODES",
            episodes=[episode()],
            selection=b["initial_selection"],
            open_successor_excluded=True,
        ),
    )
    return dict(packet=packet, content_digest=digest(packet))


@pytest.mark.parametrize("slot", [1, 2, 4, 5])
def test_separate_regular_admission_and_optional_b(slot):
    inputs = native(slot)
    a = x.regular(*inputs)
    batch = x.admission(*inputs, trusted=digest(inputs))
    assert a["role"] == "REGULAR_A" and not a["training_allowed"]
    assert x.supplement(a, *inputs[1:3], None)["status"] == "NO_B_SOURCE"
    assert len(x._verified(batch, batch["sha256"])) == 1
    assert a["outcome"].get("currency") == ("USD" if slot in (2, 5) else None)
    if slot in (1, 4):
        assert "simulated_net_pnl" not in a["outcome"] and "fees" not in a["outcome"]
    else:
        b = x.supplement(a, *inputs[1:3], projection(a))
        assert b["status"] == "MATCHED" and b["original"]["net"] == "2"
        assert b["study"]["scope"]["target"] == "PAPER_FEES_BPS_ON_TURNOVER"
        assert a["scope"].get("target") is None


@pytest.mark.parametrize("slot", [1, 4])
@pytest.mark.parametrize(
    "change",
    [
        dict(n_bars=1),
        dict(horizon_end=KNOWN),
        dict(log_return=True),
        dict(kind="PAPER_SIMULATED_POSITION_OUTCOME"),
        dict(horizon_start=END),
    ],
)
def test_shadow_o4_must_be_confirmed_and_distinct(slot, change):
    inputs = native(slot)
    inputs[1]["outcome"].update(change)
    with pytest.raises(ValueError, match="O4"):
        x.regular(*inputs)


@pytest.mark.parametrize(
    "which,field,value",
    [
        (1, "admission", digest("other")),
        (1, "learning_digest", digest("other")),
        (2, "case", "wrong"),
        (2, "decision", "different"),
        (2, "source", digest("other")),
        (2, "decision_at", END),
        (2, "known_at", T),
        (3, "productive_apply_authorized", True),
        (3, "status", "FAILED"),
        (4, "completed_utc", KNOWN),
        (4, "started_utc", T),
        (4, "authority", "LIVE"),
        (4, "learning_digest", digest("other")),
    ],
)
def test_admission_is_linked_through_to_completion(which, field, value):
    inputs = native()
    old = digest(inputs)
    inputs[which][field] = value
    with pytest.raises(ValueError, match="ADMISSION_PIN"):
        x.admission(*inputs, trusted=old)
    with pytest.raises(ValueError):
        x.admission(*inputs, trusted=digest(inputs))


@pytest.mark.parametrize(
    "field,value",
    [
        ("fees", "2"),
        ("funding_signed", "-1"),
        ("slippage_in_fill", "0"),
        ("currency", "USDT"),
        ("net", "1.5"),
        ("source_digest", digest("wrong")),
        ("episode", "other"),
    ],
)
def test_b_conflict_never_changes_a(field, value):
    inputs = native(5)
    a = x.regular(*inputs)
    before = digest(a)
    b = projection(a)
    b["packet"]["source"]["episodes"][0][field] = value
    b["content_digest"] = digest(b["packet"])
    with pytest.raises(ValueError):
        x.supplement(a, *inputs[1:3], b)
    assert a == x.regular(*inputs) and before == digest(a)


def test_later_revision_retains_original_costs_but_no_transfer():
    inputs = native(5)
    inputs[2]["scope"]["git_sha"] = "b" * 40
    a = x.regular(*inputs)
    out = x.supplement(a, *inputs[1:3], projection(a))
    assert out["status"] == "STUDY_REVISION_MISMATCH" and out["study"] is None
    assert out["original"]["fees"] == "1" and out["revision"] == SHA
    assert a["optimization"]["status"] == "ACCEPTED_OFFLINE_RESEARCH_INPUT"


def payment(changes, episode_changes):
    before = dict(
        target="1", episode_after="ep", price="100", gross_total="4", decision="d", fill="f1"
    )
    after = dict(price="103", gross_total="7", decision="close", fill="f2")
    link = dict(
        old="1",
        old_gross="3",
        old_net="2",
        old_fees="1",
        episode="ep",
        fee_close=".6",
        fill="f2",
        decision="close",
    )
    return x.cash(dict(link, **changes), dict(episode(), **episode_changes), before, after, D(1))


@pytest.mark.parametrize(
    "fields,values",
    [
        (dict(old="-1"), {}),
        (dict(fill="f1"), {}),
        (dict(old_net="1.5"), {}),
        (dict(episode="other"), {}),
        (dict(fee_close="1"), {}),
        (dict(old_gross="2"), {}),
        ({}, dict(net="1.5")),
        ({}, dict(realized="3.1")),
        ({}, dict(slippage_in_fill="0")),
        ({}, dict(funding_signed="2")),
        ({}, dict(fees="0")),
    ],
)
def test_net_identity_never_subtracts_slippage_again(fields, values):
    r = payment({}, {})
    assert D(r["net"]) == 2 and D(r["embedded_slippage"]) == D(".5")
    with pytest.raises(ValueError):
        payment(fields, values)


@pytest.fixture
def root():
    folder = x.create()
    try:
        yield folder
    finally:
        shutil.rmtree(folder)


def batch(slot=1):
    values = native(slot)
    return x.admission(*values, trusted=digest(values))


def consume(root, data):
    return x.consume(root, data, trusted=data["sha256"])


def test_persist_confirmation_resume_does_not_dispatch(root, monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("A receipt cannot start research")

    monkeypatch.setattr(
        x.journal.owner, "run_canonical_automated_offline_research_loop_v1", forbidden
    )
    data = batch()
    a = consume(root, data)
    before = (root / "journal").read_bytes()
    b = consume(root, data)
    assert a == b and a["body"]["counts"] == {"REGULAR_A": 1}
    assert (root / "journal").read_bytes() == before
    assert a["body"]["jobs_started"] == 0 and a["body"]["status"] == x.BLOCKED
    got = x.lookup(root, a, trusted=a["sha256"], kind="REGULAR_A", key=digest(["export", 1]))
    assert got["body"]["record"]["value"]["binding"]["slot"] == 1
    assert not got["body"]["training_allowed"] and got["body"]["authority"] == "NONE"
    with pytest.raises(ValueError, match="NOT_FOUND"):
        x.lookup(root, a, trusted=a["sha256"], kind="ORIGINAL_B", key=digest(["export", 1]))
    with pytest.raises(ValueError, match="SEAL"):
        consume(root, batch(4))
    assert (root / "journal").read_bytes() == before


def test_interrupted_after_storage_before_ack_and_competing_reader(root, monkeypatch):
    data = batch()
    original = x.journal._save

    def interrupt(fd, state):
        if state["ack"] is not None:
            raise OSError("no space")
        original(fd, state)

    monkeypatch.setattr(x.journal, "_save", interrupt)
    with pytest.raises(OSError, match="no space"):
        consume(root, data)
    with x._locked(root) as fd:
        state = x._load(fd, root)
        assert state["batch"] == data and state["ack"] is None
        with pytest.raises(BlockingIOError):
            consume(root, data)
    fake = sealed(dict(schema=x.VERSION, ack=digest(None), batch=data["sha256"]))
    with pytest.raises(ValueError, match="UNCONFIRMED"):
        x.lookup(root, fake, trusted=fake["sha256"], kind="REGULAR_A", key=digest(["export", 1]))
    monkeypatch.setattr(x.journal, "_save", original)
    receipt = consume(root, data)
    assert receipt == consume(root, data)
    assert receipt["body"]["counts"] == {"REGULAR_A": 1}


@pytest.mark.parametrize("key", ["folder", "reader", "ack", "version"])
def test_corrupt_or_other_version_never_overwritten(root, key):
    data = batch()
    consume(root, data)
    path = root / "journal"
    state = json.loads(path.read_bytes())["body"]
    state[key] = "other"
    changed = x.journal._encode(sealed(state))
    path.write_bytes(changed)
    with pytest.raises(ValueError):
        consume(root, data)
    assert path.read_bytes() == changed


def test_partial_file_and_symlinks_are_not_repaired(root, tmp_path):
    path = root / "journal"
    path.write_bytes(b'{"body":')
    with pytest.raises(ValueError):
        consume(root, batch())
    assert path.read_bytes() == b'{"body":'
    other = tmp_path / "other"
    other.write_bytes(b"untouched")
    path.unlink()
    path.symlink_to(other)
    with pytest.raises((ValueError, OSError)):
        consume(root, batch())
    assert other.read_bytes() == b"untouched"
    with pytest.raises(ValueError, match="ROOT"):
        consume(tmp_path, batch())


@pytest.mark.parametrize("where", ["journal", "child/kill.json"])
def test_reserved_path_is_not_a_journal(root, where, monkeypatch):
    from src.ops.gates.risk_gate import KILL_SWITCH_STATE_PATH_ENV_VARS

    monkeypatch.setenv(next(iter(KILL_SWITCH_STATE_PATH_ENV_VARS)), str(root / where))
    before = (root / "journal").read_bytes()
    with pytest.raises(ValueError, match="Reserved"):
        consume(root, batch())
    assert (root / "journal").read_bytes() == before


@pytest.mark.parametrize(
    "permission",
    [
        "write_live_config",
        "increase_risk",
        "increase_leverage",
        "fund",
        "submit_order",
        "arm",
        "enable",
        "create_confirm_token",
        "use_confirm_token",
        "authorize_canary",
        "promote_to_live",
    ],
)
def test_no_hidden_permission_before_first_write(root, permission):
    data = batch()
    row = next(iter(data["body"]["rows"].values()))
    row["value"]["hidden"] = {"learning_can_" + permission: True}
    before = (root / "journal").read_bytes()
    with pytest.raises(ValueError):
        consume(root, sealed(data["body"]))
    assert before == (root / "journal").read_bytes()


def test_resealed_wrong_role_or_identity_fails(root):
    data = batch()
    row = next(iter(data["body"]["rows"].values()))
    row["kind"] = "PROCESS_EVENT"
    with pytest.raises(ValueError, match="ROW"):
        consume(root, sealed(data["body"]))
    with pytest.raises(ValueError, match="RIGHTS"):
        consume(root, sealed(dict(batch()["body"], training_allowed=True)))


def test_real_process_termination_before_ack(root):
    # The child has its own file descriptor and exits without executing cleanup.
    data = batch()
    import subprocess

    code = """import os,sys
from pathlib import Path
from tests.ops.test_double_play_learning_intake_v1 import x,batch,consume
x._ack=lambda rows: os._exit(37)
consume(Path(sys.argv[1]),batch())
"""
    assert (
        subprocess.run(["./scripts/pt", "-B", "-c", code, str(root)], check=False).returncode == 37
    )
    with x._locked(root) as fd:
        state = x._load(fd, root)
        assert state["batch"] == data and state["ack"] is None
    assert consume(root, data) == consume(root, data)


def test_snapshot_is_a_separately_verifiable_record(root):
    data = batch(5)
    receipt = consume(root, data)
    saved = x.snapshot(root, receipt, trusted=receipt["sha256"])
    key = digest(["export", 5])
    disk = x.lookup(root, receipt, trusted=receipt["sha256"], kind="REGULAR_A", key=key)
    assert x.archived(saved, trusted=saved["sha256"], kind="REGULAR_A", key=key) == disk
    bad = deepcopy(saved)
    bad["body"]["ack"].clear()
    with pytest.raises(ValueError, match="SEAL"):
        x.archived(bad, trusted=saved["sha256"], kind="REGULAR_A", key=key)
    other = sealed(bad["body"])
    with pytest.raises(ValueError, match="ACK"):
        x.archived(other, trusted=other["sha256"], kind="REGULAR_A", key=key)
    fake = sealed(dict(receipt["body"], jobs_started=1))
    with pytest.raises(ValueError, match="UNCONFIRMED"):
        x.lookup(root, fake, trusted=fake["sha256"], kind="REGULAR_A", key=key)


@pytest.mark.parametrize(
    "role,claim",
    [
        ("training_allowed", True),
        ("automatic_cost_update", True),
        ("trainable", True),
        ("authority", "RESEARCH"),
        ("automatic_retest", 1),
        ("external_effect_authorized", True),
    ],
)
def test_nested_roles_are_not_accepted(root, role, claim):
    data = batch()
    row = next(iter(data["body"]["rows"].values()))
    row["value"][role] = claim
    with pytest.raises(ValueError, match="AUTHORITY"):
        consume(root, sealed(data["body"]))


def inputs():
    parent = digest("admitted")
    first = dict(artifact_id="a", experiment_id=digest("first"))
    other = dict(artifact_id="b", experiment_id=digest("other"))
    reason = "REJECTED_DUPLICATE_WITHOUT_RETEST"
    source = dict(failure_ids=[digest("failure")], times=dict(search=START))
    quote = dict(
        experiment=first,
        decision=reason,
        execution="NO_FILL",
        source=source,
        automatic_cost_update=False,
    )
    event = sealed(
        dict(
            previous=first,
            failures=source["failure_ids"],
            status=reason,
            at=START,
            reason="duplicate hypothesis requires an explicit retest_reason",
            owner="SELF_LEARNING_META",
        )
    )
    review = x.feedback.assess_refusal(event, event["sha256"], quote, other)
    search = dict(
        chain=digest("chain"),
        assessment=review,
        event=event,
        next_trial=other,
        authority="NONE",
        new_market_samples=0,
    )
    paper = dict(
        status="ISOLATED_WINDOW_ONLY",
        delta="-0.14592613716794555781062062851",
        expected="0.05216743716794555781062062851",
        observed="-0.09375870",
    )
    gap = sealed(
        dict(
            case=digest("verdict"), parent=parent, decision="close", public_quote=quote, paper=paper
        )
    )
    case = sealed(
        dict(
            original=parent,
            decision="close",
            quote=quote,
            case=gap["sha256"],
            gvef_source=digest("verdict"),
            B=search,
            status=paper["status"],
        )
    )
    check = dict(
        original=parent,
        source=case["sha256"],
        decision="close",
        net=paper["observed"],
        status=paper["status"],
        estimate=paper["expected"],
        absolute_error="0.1459261371679455578106206285",
    )
    ref = dict(
        entry="open",
        episode="ep",
        closing_decision="close",
        measurements=[first, other],
        follow_up=dict(spread=source),
        origin="regular",
        chain=digest("chain"),
        request=digest("request"),
        result=digest("result"),
        core={},
        verdict={},
    )
    link = dict(research=dict(parent=parent, entry="open"), decision="close", episode="ep")
    return parent, link, ref, gap, case, check


def test_rejection_remains_a_process_observation_and_two_precisions_survive():
    result = x.decision_return(*inputs())
    assessment = result["assessment"]["body"]
    assert assessment["rejection_count"] == 1 and assessment["market_count_change"] == 0
    assert assessment["forecast_update"] is None and not assessment["automatic_retest"]
    assert result["paper"]["delta"].endswith("851")
    assert result["score"]["absolute_error"].endswith("85")


@pytest.mark.parametrize(
    "which,key,value",
    [
        (1, "episode", "other"),
        (1, "decision", "different"),
        (2, "entry", "later"),
        (2, "chain", digest("different")),
        (5, "absolute_error", None),
        (5, "net", "0"),
        (5, "estimate", "0"),
        (5, "original", digest("other")),
    ],
)
def test_parent_and_expected_measurement_cannot_be_substituted(which, key, value):
    args = inputs()
    args[which][key] = value
    with pytest.raises(ValueError):
        x.decision_return(*args)


@pytest.mark.parametrize(
    "field,value",
    [
        ("new_market_samples", 1),
        ("authority", "LIVE"),
        ("assessment", sealed({"market_count_change": 1})),
    ],
)
def test_resealed_rejection_cannot_write_a_market_target(field, value):
    args = list(inputs())
    args[4]["body"]["B"][field] = value
    args[4] = sealed(args[4]["body"])
    args[5]["source"] = args[4]["sha256"]
    with pytest.raises(ValueError, match="SEARCH"):
        x.decision_return(*args)
