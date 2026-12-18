"""Counterexamples for the read-only I15 acceptance reader."""

from copy import deepcopy
from decimal import Decimal
import pytest

from scripts.ops import prepare_double_play_acceptance_v1 as cli
from src.experiments import double_play_acceptance_v1 as audit
from src.experiments.double_play_comparison_lock_v1 import digest, sealed


def row(net="0.00030170"):
    actual = dict(mark="0.1506", execution="-0.1292", fees="-0.02109830", funding="0")
    return dict(
        currency="USD",
        horizon=60,
        observed=1,
        fill=2,
        known=62,
        components=actual,
        turn_minus_close=net,
        candidate_minus_baseline=str(-Decimal(net)),
        status="LOSS",
        reason="ISOLATED_WINDOW_ONLY",
        A=dict(observed=1, known=62, measured=net, read=dict(action="CLOSE")),
    )


@pytest.mark.parametrize("field", ["execution", "mark", "fees", "funding"])
def test_each_cost_is_required_exactly_once(field):
    x = row()
    audit.measure(x)
    x["components"][field] = str(Decimal(x["components"][field]) + Decimal("0.00000001"))
    with pytest.raises(ValueError, match="CASH"):
        audit.measure(x)
    del x["components"][field]
    with pytest.raises(ValueError, match="WINDOW"):
        audit.measure(x)


@pytest.mark.parametrize(
    "field,value",
    [
        ("currency", "BTC"),
        ("horizon", 30),
        ("observed", 2),
        ("fill", 3),
        ("known", 60),
        ("turn_minus_close", "0"),
        ("candidate_minus_baseline", "0.00030170"),
        ("status", "WIN"),
    ],
)
def test_one_changed_observation(field, value):
    x = row()
    x[field] = value
    with pytest.raises(ValueError):
        audit.measure(x)


def test_paused_positive_is_only_a_window():
    x = row()
    x["components"] = dict(mark="-0.062", execution="-0.0310", funding="0", fees="-0.02335850")
    x.update(
        status="WIN",
        reached=False,
        currency="USDT",
        candidate_minus_baseline="0.11635850",
        turn_minus_close="-0.11635850",
    )
    x["A"]["measured"] = x["turn_minus_close"]
    audit.measure(x)
    x["A"]["read"]["action"] = "TURN"
    with pytest.raises(ValueError, match="CHOICE"):
        audit.measure(x)
    x.update(candidate_minus_baseline="0", status="TIE")
    audit.measure(x)


@pytest.mark.parametrize("reason", ["LATE", "NO_FORECAST", "EXIT_VETO"])
def test_missing_does_not_become_a_zero_or_a_win(reason):
    x = row()
    x.update(status="INSUFFICIENT_EVIDENCE", reason=reason, candidate_minus_baseline=None)
    if reason == "NO_FORECAST":
        x["A"]["read"]["action"] = None
    else:
        x.update(components=None, turn_minus_close=None, known=None)
        x["A"].update(measured=None, known=None)
    if reason == "EXIT_VETO":
        x.update(A=None, status="INADMISSIBLE")
    audit.measure(x)
    x["candidate_minus_baseline"] = "0"
    with pytest.raises(ValueError):
        audit.measure(x)


def test_reject_foreign_receipt_for_the_right_reason():
    c = dict(decision="a")
    g = sealed(dict(decision="b", case=digest(dict(decision="b"))))
    feedback = sealed(dict(gvef_source=digest(c)))
    t = dict(source=feedback["sha256"])
    records = [("s", c, None, feedback, t, {}), ("s", {}, g, None, None, None)]
    assert audit.exchange(records, 0, 1) == dict(substituted=g["sha256"], reason="REGIME_SWAPPED")
    g["body"]["case"] = digest(2)
    with pytest.raises(ValueError, match="WRONG_REJECTION"):
        audit.exchange(records, 0, 1)


@pytest.mark.parametrize("right", sorted(audit.TARGETS))
def test_every_right_is_individually_denied(right):
    audit.permission("LEARNING_CAN_" + right)
    with pytest.raises(ValueError, match="PERMISSION"):
        audit.permission("UNKNOWN_" + right)


@pytest.mark.parametrize(
    "wrong", ["test_foo[arm]", "test_foo_extra[enable]", "test_foo[enable_more]"]
)
def test_no_unrelated_test_may_stand_in(wrong):
    with pytest.raises(ValueError, match="CONTROL"):
        audit.covered({"m": [wrong]}, "m", "foo", "enable")


def test_no_duplicate_probe_or_criteria():
    with pytest.raises(ValueError, match="CONTROL"):
        audit.covered({"x": ["test_foo"] * 2}, "x", "foo")
    with pytest.raises(ValueError, match="REGISTER"):
        audit.master([], [], {}, {})
    with pytest.raises(ValueError, match="DUPLICATE"):
        audit.master(
            [], ["| 1518 | `LEARNING_CAN_WRITE_LIVE_CONFIG=false` | offen | I02 | X |"] * 2, {}, {}
        )


@pytest.mark.parametrize(
    "change",
    [
        dict(authority="LIVE"),
        dict(second_review="Codex"),
        dict(training_allowed=0),
        dict(cases=["foreign"]),
        dict(claims={"overall": "PASS"}),
    ],
)
def test_forged_even_if_resealed(change):
    original = sealed(
        dict(
            authority="NONE",
            second_review=None,
            training_allowed=False,
            cases=[],
            claims={"overall": "OPEN"},
        )
    )
    assert audit.verify(original, original, trusted=original["sha256"])["second_review"] is None
    changed = sealed(dict(original["body"], **change))
    with pytest.raises(ValueError, match="READBACK"):
        audit.verify(changed, original, trusted=changed["sha256"])
    with pytest.raises(ValueError, match="SEAL"):
        audit.verify(changed, original, trusted=original["sha256"])


def test_value_inventory_binds_both_demo_receipts_and_all_other_bytes(monkeypatch):
    before = b"demo_registration=asdict(registration),\nexpected_profit_forecast=False,\n"
    after = before.replace(b"asdict(registration)", b"registration.record_v1()")
    blobs = {audit.BASE: before, cli.I43_MERGE: after}
    monkeypatch.setattr(cli, "blob", lambda revision, path: blobs[revision])
    monkeypatch.setattr(cli, "checked", lambda path: after)
    assert cli._value_source(cli.MOVEMENT) == after.decode().splitlines()
    with pytest.raises(ValueError, match="I15_VALUE_DRIFT"):
        cli._value_source("other.py")
    forged = after.replace(b"False", b"True")
    for changed in (before, after + b"# other", forged):
        monkeypatch.setattr(cli, "checked", lambda path, raw=changed: raw)
        with pytest.raises(ValueError, match="I15_VALUE_DRIFT"):
            cli._value_source(cli.MOVEMENT)
    # Even matching successor and working bytes cannot authorize another edit.
    blobs[cli.I43_MERGE] = forged
    monkeypatch.setattr(cli, "checked", lambda path: forged)
    with pytest.raises(ValueError, match="I15_VALUE_DRIFT"):
        cli._value_source(cli.MOVEMENT)


def test_path_and_packet_substitution(tmp_path):
    p = tmp_path / "report"
    p.write_bytes(b"{}")
    link = tmp_path / "alias"
    link.symlink_to(p)
    with pytest.raises(ValueError, match="PATH"):
        cli.checked(link)
    item = sealed(dict(authority="NONE"))
    changed = deepcopy(item)
    changed["body"]["training_allowed"] = True
    with pytest.raises(ValueError, match="SEAL"):
        audit.links({}, {"I08": changed}, {"I08": item["sha256"]})


def test_accepted_or_unrelated_failure_cannot_satisfy_countercheck():
    with pytest.raises(ValueError, match="CONTROL_ACCEPTED"):
        audit.deny(lambda: True, "EXPECTED")
    with pytest.raises(ValueError, match="WRONG_REJECTION"):
        audit.deny(lambda: audit.require(False, "OTHER"), "EXPECTED")


@pytest.mark.parametrize(
    "key",
    ["decision", "at", "pre", "market", "observed_gates", "signal", "protection", "source", "key"],
)
def test_shift_one_context_field(key):
    point = dict(
        decision="id",
        decision_time="2026-12-16T01:18:14Z",
        market_regime="ranging",
        regime_pre="bear",
        switch=False,
        gates={},
    )
    packet = sealed(dict(context=point, key="x", kill_switch={}))
    event = dict(
        source=packet["sha256"],
        decision="id",
        key="x",
        market="ranging",
        pre="bear",
        at=point["decision_time"],
        signal=False,
        observed_gates={},
        protection={},
    )
    audit.context(event, packet)
    event[key] = 0 if key == "signal" else "wrong"
    with pytest.raises(ValueError, match="CONTEXT"):
        audit.context(event, packet)
