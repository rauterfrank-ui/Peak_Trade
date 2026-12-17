"""Step 24. Logical UTC clocks and data-only arm fixtures, no session creation."""

from hashlib import sha256
import json

import pytest

from src.experiments import double_play_comparison_lock_v1 as lock
from src.experiments.double_play_comparison_lock_v1 import digest, sealed

NS = 10**9


@pytest.fixture
def clock(monkeypatch):
    stamps = [10]
    monkeypatch.setattr(lock, "time_ns", lambda: stamps[0] * NS)
    return stamps


def setup(slot=4):
    mode, role = lock.SLOTS[slot]
    pair = dict(
        source17=digest("review"),
        question=digest("issue"),
        revision="a" * 40,
        engine=lock.engine(),
        arms={
            k: dict(
                experiment=digest(k),
                parameters=digest([k]),
                sha256=sha256(lock.policy_bytes(k)).hexdigest(),
            )
            for k in lock.ROLES
        },
        compatibility=dict(
            instrument="TEST",
            spec=digest("spec"),
            profile=digest("profile"),
            costs=digest("cost"),
            currency="USD",
            horizon_seconds=60,
            version=digest("version"),
        ),
    )
    r = dict(
        scope="ISOLATED_COMPARISON",
        pair=digest(pair),
        plan=digest("plan"),
        group=["TEST"],
        slot=slot,
        mode=mode,
        role=role,
        cutoff_ns=6 * NS,
        completed_ns=7 * NS,
        registered_ns=8 * NS,
        expires_ns=40 * NS,
        baseline=digest(pair["arms"]["baseline"]),
        predecessor=None,
        approval=digest("approved"),
        data=digest("fresh"),
    )
    return pair, r


def issue(pair, r, previous=None):
    return lock.issue(
        pair,
        sealed(r),
        trusted_pair=digest(pair),
        trusted_registration=digest(r),
        previous=previous,
    )


def selection(o):
    r = o["body"]["registration"]
    return dict(
        order=o["sha256"],
        session="new",
        created_ns=11 * NS,
        selected_ns=12 * NS,
        slot=r["slot"],
        role=r["role"],
        mode=r["mode"],
        selector=digest("normal"),
        rotation=digest("rotation"),
        compatibility=dict(o["body"]["pair"]["compatibility"]),
        data=r["data"],
        start_ns=13 * NS,
    )


def bind(o, s):
    return lock.bind(o, sealed(s), trusted_order=o["sha256"], trusted_selection=digest(s))


def artifacts():
    return {role: lock.policy_bytes(role) for role in lock.ROLES}


def load(o, b, a):
    return lock.load_pair(o, b, a, trusted_order=o["sha256"], trusted_binding=b["sha256"])


def ready(clock, slot=4):
    o = issue(*setup(slot))
    clock[0] = 14
    b = bind(o, selection(o))
    return o, b


def decision(views, receipt, role, net, *, extra=None, forecast_change=None):
    packet = dict(
        session="new",
        instrument="TEST",
        currency="USD",
        decision="x",
        observed=20,
        funding_deadline=50,
    )
    packet.update(extra or {})
    case = dict(status="COMMON_EXIT", divergence=None, packet=packet, fill_cutoff=22)
    f = (
        None
        if net is None
        else dict(
            packet=lock.owner.digest(packet),
            currency="USD",
            training_known_at=5,
            frozen_at=21,
            expected_net_quote=net,
            horizon_seconds=60,
            candidate=digest("candidate"),
        )
    )
    if forecast_change:
        f.update(forecast_change)
    return lock.decide(
        views[role],
        receipt,
        role,
        case,
        f,
        trusted_receipt=receipt["sha256"],
        trusted_input=digest(dict(case=case, forecast=f, receipt=receipt["sha256"])),
    )


@pytest.mark.parametrize("slot", [1, 2, 4, 5])
def test_precommitted_then_normal_selection_then_actual_owner(clock, slot):
    o, b = ready(clock, slot)
    views, receipt = load(o, b, artifacts())
    assert b["body"]["status"] == "BOUND"
    for role, raw in views.items():
        assert set(json.loads(raw)) == {"policy", "experiment"}
        assert receipt["body"]["loaded"][role] == sha256(raw).hexdigest()
    assert decision(views, receipt, "baseline", None) == "TURN"
    assert decision(views, receipt, "candidate", None) is None
    assert decision(views, receipt, "candidate", "0") == "CLOSE"
    assert decision(views, receipt, "candidate", "-1") == "CLOSE"
    assert decision(views, receipt, "candidate", "0.00000000001") == "TURN"


@pytest.mark.parametrize(
    "key,bad",
    [
        ("slot", 3),
        ("role", "LIVE"),
        ("mode", "TESTNET"),
        ("approval", ""),
        ("plan", ""),
        ("group", ["OTHER"]),
        ("cutoff_ns", 9 * NS),
        ("completed_ns", 10 * NS),
        ("registered_ns", 10 * NS),
        ("expires_ns", 10 * NS),
        ("registered_ns", True),
        ("baseline", digest("wrong")),
        ("predecessor", digest("unknown")),
        ("scope", "APPLY"),
    ],
)
def test_registration_rejected(clock, key, bad):
    pair, r = setup()
    with pytest.raises(ValueError):
        issue(pair, dict(r, **{key: bad}))


@pytest.mark.parametrize(
    "key", ["instrument", "spec", "profile", "costs", "currency", "version", "horizon_seconds"]
)
def test_incompatible_waits_without_fallback(clock, key):
    o = issue(*setup())
    s = selection(o)
    s["compatibility"][key] = "wrong"
    clock[0] = 14
    b = bind(o, s)
    assert b["body"]["reasons"] == [key] and b["body"]["status"] == "WAIT"
    with pytest.raises(ValueError):
        load(o, b, artifacts())


@pytest.mark.parametrize(
    "change", [dict(slot=3), dict(mode="LIVE"), dict(role="DEVELOPMENT"), dict(data=digest("old"))]
)
def test_mismatched_selection(clock, change):
    o, b = ready(clock)
    assert bind(o, dict(selection(o), **change))["body"]["status"] == "WAIT"


@pytest.mark.parametrize("created", [9 * NS, 10 * NS, 13 * NS])
def test_late_seal_or_reordered_selection(clock, created):
    o, _ = ready(clock)
    with pytest.raises(ValueError):
        bind(o, dict(selection(o), created_ns=created))


def test_expiry_and_concurrent_plan(clock):
    o, b = ready(clock)
    other = issue(*setup())
    with pytest.raises(ValueError):
        bind(other, selection(o))
    with pytest.raises(ValueError):
        load(other, b, artifacts())
    clock[0] = 40
    assert bind(o, selection(o))["body"]["status"] == "WAIT"
    with pytest.raises(ValueError):
        load(o, b, artifacts())


def test_no_mutation_or_swapped_arm(clock):
    o, b = ready(clock)
    for data in [
        dict(artifacts(), candidate=lock.policy_bytes("baseline")),
        dict(artifacts(), candidate=b"{}"),
        dict(artifacts(), starter=b"extra"),
    ]:
        with pytest.raises(ValueError):
            load(o, b, data)
    o["body"]["pair"]["arms"]["candidate"]["parameters"] = digest("tampered")
    with pytest.raises(ValueError):
        load(o, b, artifacts())


def test_revision_requires_later_data_and_fixed_reference(clock):
    pair, r = setup()
    first = issue(pair, r)
    clock[0] = 50
    update = dict(
        r,
        predecessor=first["sha256"],
        cutoff_ns=42 * NS,
        completed_ns=43 * NS,
        registered_ns=44 * NS,
        expires_ns=70 * NS,
        plan=digest("revised"),
    )
    with pytest.raises(ValueError):
        issue(pair, update, first)
    update["data"] = digest("new")
    assert issue(pair, update, first)["sha256"] != first["sha256"]
    pair["arms"]["baseline"]["parameters"] = digest("changed")
    update.update(baseline=digest(pair["arms"]["baseline"]), pair=digest(pair))
    with pytest.raises(ValueError):
        issue(pair, update, first)


@pytest.mark.parametrize(
    "extra",
    [
        dict(account=1),
        dict(judgment=True),
        dict(starter="override"),
        dict(session="other"),
        dict(instrument="wrong"),
        dict(observed=2),
        dict(currency="USDT"),
    ],
)
def test_no_other_session_account_or_control(clock, extra):
    views, r = load(*ready(clock), artifacts())
    with pytest.raises(ValueError):
        decision(views, r, "candidate", "1", extra=extra)


@pytest.mark.parametrize(
    "change",
    [
        dict(candidate=digest("MA")),
        dict(horizon_seconds=30),
        dict(frozen_at=22),
        dict(training_known_at=20),
        dict(result="win"),
    ],
)
def test_forecast_contract(clock, change):
    views, r = load(*ready(clock), artifacts())
    with pytest.raises(ValueError):
        decision(views, r, "candidate", "1", forecast_change=change)


def test_no_forecast_to_baseline_or_other_view(clock):
    views, r = load(*ready(clock), artifacts())
    with pytest.raises(ValueError):
        decision(views, r, "baseline", "1")
    with pytest.raises(ValueError):
        decision(dict(views, candidate=views["baseline"]), r, "candidate", "1")


def test_shared_event_is_pinned_before_pair(clock):
    views, r = load(*ready(clock), artifacts())
    packet = dict(
        session="new",
        instrument="TEST",
        currency="USD",
        decision="x",
        observed=20,
        funding_deadline=50,
    )
    case = dict(status="COMMON_EXIT", divergence=None, packet=packet, fill_cutoff=22)
    f = dict(
        packet=lock.owner.digest(packet),
        currency="USD",
        training_known_at=5,
        frozen_at=21,
        expected_net_quote="-0.4",
        horizon_seconds=60,
        candidate=digest("candidate"),
    )
    anchor = digest(dict(case=case, forecast=f, receipt=r["sha256"]))

    def compare():
        return lock.compare_event(
            views, r, case, f, trusted_receipt=r["sha256"], trusted_event=anchor
        )

    result = compare()
    assert result == compare()
    assert result["body"]["choices"] == {"baseline": "TURN", "candidate": "CLOSE"}
    assert result["body"]["productive_apply_authorized"] is False
    packet["decision"] = "another"
    with pytest.raises(ValueError, match="EVENT"):
        compare()


def test_independent_pins_and_version_drift(clock, monkeypatch):
    pair, r = setup()
    with pytest.raises(ValueError, match="SEAL"):
        lock.issue(pair, sealed(r), trusted_pair=digest(pair), trusted_registration=digest("wrong"))
    o, b = ready(clock)
    monkeypatch.setattr(lock, "engine", lambda: digest("other"))
    with pytest.raises(ValueError, match="LOAD"):
        load(o, b, artifacts())
    assert bind(o, selection(o))["body"]["reasons"] == ["engine"]
