"""10a. Isolated 04c sources, controlled clock and analytical 07a role views."""

from copy import deepcopy
import pytest

from src.learning import stunde_null_meta_a_v1 as a
from tests.learning import test_stunde_null_attribution_v1 as native

dg = a.dg
sealed = a.sealed
RUN = a.start.journal.Run(1702, native.CODE.git_sha, 1757480400, 1)
BEFORE = a._ns("2025-09-10T15:59:59Z")
AFTER = a._ns("2025-09-10T19:00:00Z")


def bundle():
    scope = dict(
        run=RUN.identity(),
        revision=RUN.sha,
        lane="LANE_3",
        session="slot3-public-scheduled-1702",
        native="ETH-USDT-SWAP",
        instrument="inst-eth-usdt-perp",
        authority="NONE",
    )
    question = dict(
        schema="slot3_prior_question.v1",
        receiver="A",
        authority="NONE",
        training_allowed=False,
        registration_allowed=False,
        productive_apply_authorized=False,
        scope=scope,
        observed_surface="PUBLIC_BOOK",
        fill_source="NO_FILL",
        observation=dg("obs"),
        plan=dg("public"),
    )
    shared = sealed(
        dict(
            question=question,
            plan=dg("roles"),
            comparison=dg("comparison"),
            receipt=dg("receipt"),
            known_ns=BEFORE - 2,
            cutoff_ns=BEFORE - 1,
        )
    )
    views = [
        sealed(
            dict(
                slot=i,
                session=RUN.session(i),
                surface=s,
                role=r,
                case=shared["sha256"],
                authority="NONE",
            )
        )
        for i, (s, r) in a.public._ROLES.items()
    ]
    return sealed(
        dict(
            schema=a.public.VERSION,
            mode="LEARNING",
            shared=shared,
            views=views,
            authority="NONE",
            training_allowed=False,
            productive_apply_authorized=False,
            runtime_verified=False,
        )
    )


def freeze(entries, b, mp, when=BEFORE):
    mp.setattr(a.start, "time_ns", lambda: when)
    return a.freeze(entries, b, bundle_pin=b["sha256"], run=RUN)


def evaluate(entries, b, lock, mp, when=AFTER):
    mp.setattr(a.start, "time_ns", lambda: when)
    return a.evaluate(entries, b, lock, bundle_pin=b["sha256"], run=RUN, lock_pin=lock["sha256"])


def series(root, mp, slot=1, prices=(103, 98, 102)):
    entries = native.series(root, slot, prices[:2])
    b = bundle()
    lock = freeze(entries, b, mp)
    parent = (entries[-1][1], lock["body"]["restored"]["plan"])
    item, _ = native._one(root, slot, 2, prices[2], parent)
    return [*entries, item], b, lock


@pytest.mark.parametrize("slot", [1, 4, 2, 5])
@pytest.mark.parametrize("price,label,delta", [(102, 1, -0.25), (98, 0, 0.75)])
def test_receipt_before_target(tmp_path, monkeypatch, slot, price, label, delta):
    rows, b, lock = series(tmp_path.resolve(), monkeypatch, slot, (103, 98, price))
    f = lock["body"]
    assert f["status"] == "FROZEN" and f["previous_loss"] == 1
    assert f["without"]["probability"] == 1 and f["restored"]["probability"] == 0.5
    assert f["restored"]["model"] != f["without"]["model"]
    x = evaluate(rows, b, lock, monkeypatch)
    assert evaluate(rows, b, lock, monkeypatch) == x
    out = x["body"]
    assert out["session"] == RUN.session(slot) and out["next_n"] == 3
    assert out["pair"]["observed"] == label and out["pair"]["reduction"] == delta
    assert out["pair"]["brier"] == dict(without=1 - label, restored=0.25)
    assert out["action"] == "HOLD" and not out["productive_apply_authorized"]


@pytest.fixture(scope="module")
def sequence(tmp_path_factory):
    with pytest.MonkeyPatch.context() as mp:
        return series(tmp_path_factory.mktemp("bound").resolve(), mp)


@pytest.mark.parametrize(
    "prices,status",
    [
        ((103, 100, 102), "NO_CONTRIBUTION"),
        ((100, 103, 102), "NO_PAIRED_FORECAST"),
        ((103, 98, 100), "NO_TARGET"),
    ],
)
def test_no_imputation(tmp_path, monkeypatch, prices, status):
    args = series(tmp_path.resolve(), monkeypatch, prices=prices)
    body = evaluate(*args, monkeypatch)["body"]
    assert body["status"] == status and body["pair"] is None


def test_same_probability_is_still_measured(tmp_path, monkeypatch):
    args = series(tmp_path.resolve(), monkeypatch, prices=(103, 104, 98))
    body = evaluate(*args, monkeypatch)["body"]
    assert body["status"] == "MEASURED" and body["pair"]["probability_delta"] == 0
    assert body["pair"]["reduction"] == 0 and body["pair"]["brier"] == dict(without=1, restored=1)


@pytest.mark.parametrize(
    "field",
    [
        "instrument",
        "native",
        "lane",
        "revision",
        "role",
        "late",
        "training",
        "mode",
        "authority",
        "observation",
    ],
)
def test_foreign_roles(sequence, monkeypatch, field):
    rows, b, _ = deepcopy(sequence)
    body = b["body"]
    shared = body["shared"]["body"]
    q = shared["question"]
    if field in q["scope"]:
        q["scope"][field] = "foreign"
    elif field == "late":
        shared["cutoff_ns"] = BEFORE + 1
    elif field == "mode":
        body["mode"] = "LIVE"
    elif field == "training":
        body["training_allowed"] = True
    elif field == "observation":
        q["observation"] = None
    elif field == "role":
        body["views"][1]["body"]["role"] = "CONTROL"
    body["shared"] = sealed(shared)
    body["views"] = [sealed(dict(v["body"], case=body["shared"]["sha256"])) for v in body["views"]]
    with pytest.raises(ValueError):
        freeze(rows[:2], sealed(body), monkeypatch)


@pytest.mark.parametrize(
    "key", ["without", "restored", "context", "prefix", "contribution", "session", "action"]
)
def test_lock_rebuilt(sequence, monkeypatch, key):
    rows, b, lock = deepcopy(sequence)
    changed = lock["body"]
    if key in ("without", "restored"):
        changed[key]["probability"] = 0
    else:
        changed[key] = "other"
    with pytest.raises(ValueError, match="LOCK"):
        evaluate(rows, b, sealed(changed), monkeypatch)


def test_cutoffs_and_parent_count(sequence, monkeypatch):
    rows, b, lock = sequence
    with pytest.raises(ValueError, match="PREFIX"):
        freeze(rows[:1], b, monkeypatch)
    with pytest.raises(ValueError, match="COUNT"):
        evaluate(rows[:2], b, lock, monkeypatch)
    with pytest.raises(ValueError, match="IMMATURE"):
        evaluate(rows, b, lock, monkeypatch, BEFORE + 1000000000)
    late = freeze(rows[:2], b, monkeypatch, BEFORE + 1000000000)
    with pytest.raises(ValueError, match="QUESTION"):
        evaluate(rows, b, late, monkeypatch)
    with pytest.raises(ValueError):
        freeze(rows[:2][::-1], b, monkeypatch)


def test_without_entry_cannot_hide_source_change(sequence, monkeypatch):
    rows, b, lock = deepcopy(sequence)
    case, work, q, _ = rows[0]
    rows[0] = (case, work, q, dg("wrong"))
    with pytest.raises(ValueError):
        evaluate(rows, b, lock, monkeypatch)


def test_report_needs_distinct_evidence():
    body = dict(
        schema=a.VERSION,
        register=a.start.REGISTER,
        authority="NONE",
        **{k: dg(k) for k in ("forward", "roles", "quote", "replication", "tests", "n1")},
    )
    report = sealed(body)
    with pytest.raises(ValueError, match="STUNDE_NULL_REGISTER"):
        a.project(b"", report, report_pin=report["sha256"])
    changed = sealed(dict(body, quote=body["forward"]))
    with pytest.raises(ValueError, match="REPORT"):
        a.project(b"", changed, report_pin=changed["sha256"])


def historical():
    from decimal import Decimal

    session = "scheduled-123-s5"
    items = []
    history = []

    def estimate(previous, n):
        value = a.feedback.state(previous)["mean_fraction"]
        return dict(
            n=len(previous),
            estimate=value,
            action=None if value is None else ("TURN" if Decimal(value) > 0 else "CLOSE"),
            freeze=dg(n),
        )

    for i, net in enumerate(("1", "-3", "-1")):
        signal = "d" + str(i)
        at = 100 * i + 1
        before = a.feedback.state(history)
        value = estimate(history, i)
        prior = None
        if history:
            old = estimate(history[:-1], -i)
            prior = dict(
                parent=history[-1]["decision"],
                without_last=old,
                **a.feedback.compare(old, value, Decimal(net)),
            )
        history.append(dict(decision=signal, net_fraction=Decimal(net)))
        scope = dict(session=session, side="LONG", instrument="SYNTH", currency="USD", seconds=60)
        req = sealed(dict(scope=scope, decision=signal, at=at, freeze=value["freeze"]))
        row = dict(
            read=value,
            measured_net=net,
            nominal="1",
            previous=prior,
            observed=at,
            known=at + 61,
            side="LONG",
            before=before,
            after=a.feedback.state(history),
            at_settlement=before,
        )
        items.append(
            sealed(
                dict(
                    original=dg(signal),
                    decision=signal,
                    A=row,
                    C=dict(scope=dict(request=req)),
                    status="NO_FORECAST" if not i else "ISOLATED_WINDOW_ONLY",
                )
            )
        )
    return dict(session=session, cases=items)


def test_quote_is_a_separate_unit():
    s = historical()
    result = a.quote_series(s, trusted=dg(s))["body"]
    first, second, third = result["rows"]
    assert result["scope"]["currency"] == "USD" and first["pair"] is second["pair"] is None
    assert third["pair"]["absolute_error_reduction"] == "2" and third["pair"]["choice_changed"]
    assert "brier" not in third["pair"]


@pytest.mark.parametrize(
    "attack",
    [
        "currency",
        "session",
        "seconds",
        "foreign",
        "side",
        "clock",
        "label",
        "estimate",
        "action",
        "parent",
        "status",
    ],
)
def test_quote_rejects_resealed_mix(attack):
    s = historical()
    case = s["cases"][-1]["body"]
    sample = case["A"]
    request = case["C"]["scope"]["request"]["body"]
    if attack in request["scope"]:
        request["scope"][attack] = "other"
    elif attack == "foreign":
        request["decision"] = "d0"
    elif attack == "clock":
        sample["known"] = sample["observed"]
    elif attack == "label":
        sample["measured_net"] = "3"
    elif attack == "parent":
        sample["previous"]["parent"] = "d0"
    elif attack == "status":
        case["status"] = "LATE"
    else:
        sample["read"][attack] = "TURN" if attack == "action" else "0"
    case["C"]["scope"]["request"] = sealed(request)
    s["cases"][-1] = sealed(case)
    with pytest.raises(ValueError):
        a.quote_series(s, trusted=dg(s))


def window(net):
    from tests.experiments.test_offline_selection_window_v1 import (
        _receipt,
        WINDOW_KIND,
        binding_digest_v1,
    )
    from tests.experiments.test_canonical_meta_learning_v1 import _identity, _request, _unit
    from src.experiments.canonical_meta_learning_v1 import build_canonical_meta_learning_v1
    from src.experiments.canonical_experiment_memory_v1 import derive_experiment_id_v1
    from src.experiments.double_play_offline_cycle_v1 import plain

    receipt, _ = _receipt(net)
    body = receipt["body"]
    units = []
    for role in ("panel_selection", "single_selection"):
        arm = body["arms"][role]
        identity = _identity(strategy_params=arm["parameters"])
        arm["experiment_id"] = derive_experiment_id_v1(identity["identity_digest"])
        units.append(_unit(identity, parameter_region=arm["parameters"], later_outcome=None))
    receipt["id"] = binding_digest_v1(WINDOW_KIND, body)
    req = _request(
        units=units,
        created_at=body["known_at"],
        failure_records=(),
        reality_gap_records=(),
        offline_pair_receipt=receipt,
    )
    return plain(build_canonical_meta_learning_v1(req))


@pytest.mark.parametrize("net,count", [([2, 3, 1], 1), ([2, 2, 1], 0), ([1, 2, 3], 0)])
def test_no_replication_from_brier(net, count):
    obj = window(net)
    value = a.replication(obj, trusted=dg(obj))["body"]
    assert len(value["proposals"]) == count and value["new_sample"] is False
    obj["questions"][-1]["causal_claim"] = True
    with pytest.raises(ValueError):
        a.replication(obj, trusted=dg(obj))


def test_other_known_context_is_not_the_frozen_question(sequence, monkeypatch):
    # Exercise the receiving boundary with a scorable answer for a different group.
    rows, b, lock = sequence
    real = a.original.development

    def changed(entries):
        result = real(entries)["body"]
        assert result["rows"][-1]["measurement"] is not None
        result["rows"][-1]["context"] = dg("other known group")
        return sealed(result)

    monkeypatch.setattr(a.original, "development", changed)
    answer = evaluate(rows, b, lock, monkeypatch)["body"]
    assert answer["status"] == "OTHER_CONTEXT" and answer["pair"] is None


def test_reject_early_quote_or_future_meta(monkeypatch):
    s = historical()
    altered = s["cases"][-1]["body"]
    altered["A"]["known"] = altered["A"]["observed"] + 59
    s["cases"][-1] = sealed(altered)
    with pytest.raises(ValueError, match="QUOTE_SETTLEMENT"):
        a.quote_series(s, trusted=dg(s))
    data = window([2, 3, 1])
    monkeypatch.setattr(a.start, "time_ns", lambda: a._ns(data["created_at"]) - 1)
    with pytest.raises(ValueError, match="META"):
        a.replication(data, trusted=dg(data))
