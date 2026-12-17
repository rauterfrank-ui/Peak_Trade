"""Synthetic future windows only. No archived session can become a holdout."""

from copy import deepcopy
from decimal import Decimal as D

import pytest

from scripts.ops import prepare_double_play_preregistration_v1 as cli
from src.experiments import double_play_preregistration_v1 as p
from src.experiments.double_play_preregistration_v1 import digest, sealed
from tests.ops.test_double_play_paper_pair_v1 import CONTRACT

NS = 10**9
G = p.split.individual.guard
C = G.scope.ee.ExitClass


class Trial:
    def __init__(self, clock, q=p.PROTECT, slot=4, offset=0):
        self.clock = clock
        self.source = dict(
            revision="a" * 40,
            environment=dict(python_version="3.11", python_implementation="CPython"),
            components={
                name: {files[0]: digest(files)} for name, files in cli.registration.FILES.items()
            },
        )
        self.q = q
        terms = {
            k: digest(k)
            for k in (
                "profile",
                "fee_model",
                "slippage_model",
                "funding_model",
                "risk_policy",
                "risk_budget",
                "portfolio",
                "selector",
                "rotation",
            )
        }
        terms.update(
            instrument=CONTRACT.symbol,
            spec=digest(CONTRACT.to_dict()),
            currency="USD",
            taker=".001",
        )
        windows = {
            name: dict(
                start_ns=(offset + start) * NS,
                end_ns=(offset + end) * NS,
                groups=[digest([offset, name, "block"])],
                data=digest([offset, name, "data"]),
            )
            for name, (start, end) in zip(
                p.PARTITIONS, [(1, 5), (10, 22), (25, 30), (40, 90)], strict=True
            )
        }
        values = dict(
            minimum_coverage=".7",
            minimum_net_improvement="0",
            effective_sample_size="1.5",
            independent_sessions=2,
            independent_expiry=(offset + 100) * NS,
            independent_trial_budget=3,
        )
        criteria = {
            key: dict(value=values.get(key, digest(key)), basis=digest(["basis", key]))
            for key in p.historical._rules()["unresolved"]
        }
        self.r = dict(
            question=q,
            development_slot=1 if slot == 4 else 2,
            draft=p.draft(q, self.source)["sha256"],
            slot=slot,
            windows=windows,
            embargo_ns=NS,
            embargo_basis=digest("embargo"),
            contract=terms,
            criteria=criteria,
            predecessor=None,
            trial=1,
            completed_ns=(offset + 31) * NS,
            registered_ns=(offset + 32) * NS,
            expires_ns=(offset + 100) * NS,
            development=digest([]),
        )
        self.now(offset + 33)
        self.history = ()

    def now(self, t):
        self.clock[0] = t * NS

    def register(self, previous=None):
        self.o = p.register(
            lambda: self.source, sealed(self.r), trusted_request=digest(self.r), previous=previous
        )
        self.anchor = self.o["sha256"]
        return self.o

    def start(self):
        self.register()
        self.now(44)
        slot = self.r["slot"]
        w = self.r["windows"]["independent"]
        self.s = dict(
            order=self.anchor,
            session=f"scheduled-12-s{slot}",
            created_ns=35 * NS,
            selected_ns=41 * NS,
            start_ns=42 * NS,
            slot=slot,
            mode=p.lock.SLOTS[slot][0],
            role="INDEPENDENT",
            data=w["data"],
            group=w["groups"][0],
            contract=deepcopy(self.r["contract"]),
        )
        self.bind()
        self.now(50)
        return self

    def bind(self):
        self.receipt = p.bind(
            lambda: self.source,
            self.o,
            sealed(self.s),
            trusted_order=self.anchor,
            trusted_selection=digest(self.s),
        )
        self.loaded = self.receipt["sha256"]

    def compare(self, e):
        return p.compare(
            lambda: self.source,
            self.o,
            self.receipt,
            sealed(e),
            trusted_order=self.anchor,
            trusted_receipt=self.loaded,
            trusted_event=digest(e),
            history=self.history,
            contract=CONTRACT if self.q == p.PROTECT else None,
        )["body"]

    def position(self, side=1, gain=200, price=1000):
        mark = price + gain * side
        return dict(
            receipt=self.loaded,
            session=self.s["session"],
            decision="d",
            episode="ep",
            at=50,
            known=49,
            expires=51,
            book_time=48,
            mark_time=49,
            opened=46,
            mark=str(mark),
            position=str(side),
            entry_price=str(price),
            entry_fee=str(D(price) * D(".001")),
            funding="0",
            funding_due=120,
            covered=True,
            stop="100" if side == 1 else "2000",
            exit="HOLD",
            cause=C.NONE.value,
            evidence=digest("source"),
            counter="1",
            distance="10",
            equity="1000",
            maintenance=str(D(mark) * CONTRACT.maintenance_margin_rate),
            reduce_contracts=None,
            book=dict(bids=[[str(mark - 1), "2"]], asks=[[str(mark + 1), "2"]]),
        )

    def reopen(self, net):
        packet = dict(
            session=self.s["session"],
            instrument=CONTRACT.symbol,
            decision="d",
            observed=48,
            currency="USD",
            funding_deadline=180,
        )
        case = dict(packet=packet, status="COMMON_EXIT", divergence=None, fill_cutoff=51)
        forecast = (
            None
            if net is None
            else dict(
                packet=p.lock.owner.digest(packet),
                training_known_at=20,
                frozen_at=49,
                currency="USD",
                expected_net_quote=net,
                horizon_seconds=60,
                candidate=self.receipt["body"]["candidate"],
            )
        )
        return dict(receipt=self.loaded, case=case, forecast=forecast)

    def prior(self, extras):
        items = []
        for i, extra in enumerate(extras):
            obs = G.Observation(
                p.history_binding(self.r),
                f"ep{i}",
                f"d{i}",
                (11 + 3 * i) * NS,
                "long",
                D(10),
                D(8),
                D(".1"),
                D(100),
                digest(i),
            )
            items.append(G.Finished((obs,), obs.known_ns + NS, D(100 + extra), f"end{i}"))
        self.history = tuple(items)
        self.r["development"] = p.split.individual.confirmed_digest(items, 23 * NS)
        return self


@pytest.fixture
def clock(monkeypatch):
    clock = [0]
    monkeypatch.setattr(p, "time_ns", lambda: clock[0])
    return clock


@pytest.mark.parametrize("q", p.QUESTIONS)
@pytest.mark.parametrize("slot", [4, 5])
def test_readers_and_source(clock, q, slot):
    t = Trial(clock, q, slot)
    o = t.register()
    assert o == t.register()
    for reader in ("OPT", "GVEF"):
        assert (
            p.review(lambda: t.source, o, trusted_order=t.anchor, reader=reader)["body"]["plan"]
            == o["body"]
        )
    a = o["body"]["arms"]
    assert a["baseline"]["experiment"] != a["candidate"]["experiment"]
    assert not o["body"]["training_allowed"] and not o["body"]["productive_apply_authorized"]
    for k in t.source["components"]:
        changed = deepcopy(t.source)
        changed["components"][k] = {"changed": digest(k)}
        with pytest.raises(ValueError, match="SOURCE"):
            p.review(lambda: changed, o, trusted_order=t.anchor, reader="OPT")
    t.r["contract"]["taker"] = ".002"
    assert t.register()["body"]["arms"]["baseline"]["experiment"] != a["baseline"]["experiment"]


@pytest.mark.parametrize("slot", [4, 5])
@pytest.mark.parametrize(
    "net,choice", [("1", "TURN"), ("0", "CLOSE"), ("-1", "CLOSE"), (None, None)]
)
def test_net_only_changes_successor(clock, slot, net, choice):
    t = Trial(clock, p.REOPEN, slot).start()
    assert t.compare(t.reopen(net))["choices"] == dict(baseline="TURN", candidate=choice)


@pytest.mark.parametrize("slot", [4, 5])
@pytest.mark.parametrize("side", [1, -1])
@pytest.mark.parametrize("gain", [199, 200, 201])
def test_original_price_boundary_only(clock, slot, side, gain):
    t = Trial(clock, slot=slot).start()
    result = t.compare(t.position(side, gain))
    assert result["choices"] == dict(baseline="CLOSE" if gain >= 200 else "HOLD", candidate="HOLD")
    assert result["forecast"]["status"] == "NO_HISTORY"


@pytest.mark.parametrize(
    "extra,action", [([-2, -1], "CLOSE"), ([-2], "HOLD"), ([-3, 1], "HOLD"), ([1, 1], "HOLD")]
)
def test_individual_early_signal(clock, extra, action):
    t = Trial(clock).prior(extra).start()
    out = t.compare(t.position(gain=10))
    assert out["choices"] == dict(baseline="HOLD", candidate=action)
    assert out["forecast"]["n"] == len(extra)
    assert D(out["forecast"]["source"]["net"]) == D("6.991")
    assert not out["training_allowed"] and out["authority"] == "NONE"


@pytest.mark.parametrize("name", p.historical._rules()["unresolved"])
def test_no_guessed_thresholds_or_provenance(clock, name):
    t = Trial(clock)
    criterion = t.r["criteria"].pop(name)
    with pytest.raises(ValueError, match="CRITERIA"):
        t.register()
    t.r["criteria"][name] = dict(criterion, basis=None)
    with pytest.raises(ValueError, match="BASIS"):
        t.register()
    t.r["criteria"][name] = dict(criterion, value=False)
    with pytest.raises(ValueError):
        t.register()


@pytest.mark.parametrize(
    "field",
    [
        "selector",
        "rotation",
        "taker",
        "profile",
        "spec",
        "currency",
        "slippage_model",
        "fee_model",
        "funding_model",
        "risk_policy",
        "risk_budget",
        "portfolio",
        "instrument",
    ],
)
def test_terms_frozen_before_selection(clock, field):
    t = Trial(clock).start()
    t.s["contract"][field] = "changed"
    with pytest.raises(ValueError, match="SELECTION"):
        t.bind()


@pytest.mark.parametrize(
    "changes",
    [
        dict(slot=1),
        dict(slot=4.0),
        dict(role="DEVELOPMENT"),
        dict(mode="PAPER"),
        dict(session="scheduled-123-s5"),
        dict(created_ns=33 * NS),
        dict(start_ns=39 * NS),
        dict(selected_ns=43 * NS),
        dict(data=digest("wrong")),
        dict(group=digest("wrong")),
        *(dict(session=f"scheduled-{run}-s4") for run in p.INSPECTED),
    ],
)
def test_wrong_or_preexisting_selection(clock, changes):
    t = Trial(clock).start()
    t.s.update(changes)
    with pytest.raises(ValueError, match="SELECTION"):
        t.bind()


@pytest.mark.parametrize(
    "changes",
    [
        dict(trial=0),
        dict(trial=4),
        dict(trial=2),
        dict(predecessor=digest("wrong")),
        dict(slot=1),
        dict(slot=2),
        dict(development_slot=2),
        dict(slot=True),
        dict(registered_ns=33 * NS),
        dict(completed_ns=29 * NS),
        dict(embargo_ns=-1),
        dict(embargo_ns=3 * NS),
        dict(expires_ns=89 * NS),
    ],
)
def test_reject_bad_orders(clock, changes):
    t = Trial(clock)
    t.r.update(changes)
    with pytest.raises(ValueError):
        t.register()


def test_revision_chain_and_embargo(clock):
    before = None
    for i in range(3):
        t = Trial(clock, offset=100 * i)
        t.r.update(trial=i + 1, predecessor=before["sha256"] if before else None)
        if i == 0:
            old = deepcopy(t.r["windows"]["independent"])
        if i == 2:
            t.r["windows"]["train"]["groups"] = old["groups"]
            with pytest.raises(ValueError, match="REUSE"):
                t.register(before)
            t.r["windows"]["train"]["groups"] = [digest("fresh")]
        before = t.register(before)
    assert len(before["body"]["excluded"]) == 8


def test_reusing_any_group_or_data_invalidates_plan(clock):
    t = Trial(clock)
    w = t.r["windows"]
    w["independent"]["groups"].append(w["train"]["data"])
    with pytest.raises(ValueError, match="REUSE"):
        t.register()
    w["independent"]["groups"].pop()
    w["independent"]["data"] = w["development"]["data"]
    with pytest.raises(ValueError, match="REUSE"):
        t.register()


@pytest.mark.parametrize(
    "field,value",
    [
        ("training_known_at", 29),
        ("training_known_at", 45),
        ("horizon_seconds", 30),
        ("currency", "USDT"),
        ("candidate", digest("wrong")),
        ("frozen_at", 50.5),
        ("packet", digest("wrong")),
        ("expected_net_quote", "NaN"),
    ],
)
def test_forecast_does_not_read_holdout_or_change_arms(clock, field, value):
    t = Trial(clock, p.REOPEN).start()
    e = t.reopen("1")
    e["forecast"][field] = value
    with pytest.raises(ValueError):
        t.compare(e)


def test_seals_roles_and_time_are_rechecked_before_use(clock):
    t = Trial(clock).start()
    e = t.position()
    t.o["body"]["arms"]["candidate"]["experiment"] = digest("different")
    with pytest.raises(ValueError, match="SEAL"):
        t.compare(e)
    t.o = sealed(t.o["body"])
    with pytest.raises(ValueError, match="READBACK"):
        p.review(lambda: t.source, t.o, trusted_order=t.o["sha256"], reader="GVEF")
    t = Trial(clock).start()
    t.receipt["body"]["training_allowed"] = True
    t.receipt = sealed(t.receipt["body"])
    t.loaded = t.receipt["sha256"]
    with pytest.raises(ValueError, match="RECEIPT"):
        t.compare(t.position())
    t.now(100)
    with pytest.raises(ValueError, match="EXPIRED"):
        t.compare(t.position())


@pytest.mark.parametrize(
    "updates",
    [
        dict(entry_fee="0"),
        dict(funding="1"),
        dict(funding_due=50),
        dict(maintenance="0"),
        dict(known=51),
        dict(book_time=50),
        dict(mark_time=45),
        dict(opened=43),
        dict(at=51),
        dict(exit="MANDATORY"),
        dict(cause=C.PROFIT_PROTECTION_EXIT.value),
        dict(covered=1),
        dict(distance="1"),
        dict(position="0"),
        dict(receipt=digest(0)),
        dict(session="scheduled-123-s4"),
    ],
)
def test_unbound_or_inconsistent_close(clock, updates):
    t = Trial(clock).start()
    with pytest.raises(ValueError):
        t.compare(dict(t.position(), **updates))


@pytest.mark.parametrize(
    "changes,action",
    [
        (dict(stop="1200"), "MANDATORY"),
        (dict(equity="24"), "MANDATORY"),
        (dict(exit="MANDATORY", cause=C.TIME_EXIT.value), "MANDATORY"),
        (dict(exit="CLOSE", cause=C.REVERSAL_PREPARATION_EXIT.value), "CLOSE"),
        (dict(exit="REDUCE", cause=C.HARD_RISK_EXIT.value, reduce_contracts="1"), "REDUCE"),
    ],
)
def test_priority_before_both_profit_signals(clock, changes, action):
    t = Trial(clock).prior([-1, -2]).start()
    out = t.compare(dict(t.position(), covered=False, **changes))
    assert out["choices"] == dict.fromkeys(p.lock.ROLES, action)
    assert out["status"] == "COMMON_EXIT" and "forecast" not in out


def test_execution_coverage_and_costs(clock):
    t = Trial(clock).prior([-1, -2]).start()
    no_book = t.position()
    no_book["book"]["bids"] = []
    with pytest.raises(ValueError, match="DEPTH_OR_GRID"):
        t.compare(no_book)
    # Valid, but too thin to sell all three contracts.
    out = t.compare(dict(t.position(), position="3", entry_fee="3", maintenance="72"))
    assert out["status"] == "DEPTH" and out["choices"] == dict.fromkeys(p.lock.ROLES)
    assert t.compare(dict(t.position(), covered=False))["status"] == "NO_COVERAGE"
    out = t.compare(dict(t.position(price=100000), equity="5000"))
    assert out["forecast"]["status"] == "NOT_POSITIVE"
    assert out["choices"] == dict(baseline="CLOSE", candidate="HOLD")
    t.history = ()
    with pytest.raises(ValueError, match="HISTORY"):
        t.compare(t.position())


def test_unseen_episode_even_if_included_by_mistake(clock):
    t = Trial(clock).prior([-1, -2])
    last = t.history[-1]
    t.history = t.history[:-1] + (
        G.Finished(last.points, 47 * NS, last.final_cash, last.confirmation),
    )
    t.r["development"] = p.split.individual.confirmed_digest(t.history, 50 * NS)
    t.start()
    with pytest.raises(ValueError, match="HISTORY"):
        t.compare(t.position())


def test_cli_history_checks_consumer_and_rejects_changed_archive(tmp_path):
    row = dict(
        contracts="-1",
        side="short",
        entry_price="300",
        mark=100,
        decision="d",
        exit_inputs=dict(existing_position_side="short", profit_protection_signal=True),
    )
    h = dict(rows=[row], session="s", contract=CONTRACT.to_dict())
    assert cli.control(h)["triggers"] == 1
    row["exit_inputs"]["profit_protection_signal"] = False
    with pytest.raises(ValueError, match="PROFIT_INPUT"):
        cli.control(h)
    (tmp_path / "Schritt-11-plan.json").write_text("{}")
    with pytest.raises(ValueError, match="PLAN11_BYTES"):
        cli.historical(tmp_path)


def test_diagnostics_cannot_issue_or_train(clock, monkeypatch):
    t = Trial(clock)
    monkeypatch.setattr(cli, "source", lambda: t.source)
    monkeypatch.setattr(cli, "historical", lambda _: dict(independent_test_allowed=False))
    result = cli.prepare(None)["body"]
    a, b = result["drafts"].values()
    assert a["sha256"] != b["sha256"]
    for entry in (a, b):
        assert not entry["body"]["independent_test_allowed"] and entry["body"]["order"] is None
        with pytest.raises(ValueError, match="REQUEST"):
            p.register(lambda: t.source, entry, trusted_request=entry["sha256"])
    drift = iter([t.source, dict(t.source, revision="b" * 40)])
    monkeypatch.setattr(cli, "source", lambda: next(drift))
    with pytest.raises(ValueError, match="CHANGED"):
        cli.prepare(None)


@pytest.mark.parametrize("direction", [1, -1])
def test_alternate_guard_is_symmetric_and_uses_confirmed_net_cash(clock, direction):
    t = Trial(clock, slot=5)
    items = []
    for i in range(2):
        obs = G.Observation(
            p.history_binding(t.r),
            f"ep{i}",
            f"d{i}",
            (11 + 3 * i) * NS,
            "long" if direction == 1 else "short",
            D(10),
            D(8),
            D(".1"),
            D(100 * direction),
            digest(i),
        )
        items.append(G.Finished((obs,), obs.known_ns + NS, obs.close_cash - D(1), f"end{i}"))
    t.history = tuple(items)
    t.r["development"] = p.split.individual.confirmed_digest(items, 23 * NS)
    t.start()
    out = t.compare(t.position(direction, 10))
    assert out["choices"] == dict(baseline="HOLD", candidate="CLOSE")
    assert D(out["forecast"]["expected_hold_extra"]) == -1
    assert D(out["forecast"]["source"]["net"]) == D("7") - D(direction) * D(".009")


def test_operating_distance_is_a_pinned_control(monkeypatch, clock):
    old = Trial(clock)
    monkeypatch.setattr(p, "FROZEN_PROFIT_PROTECTION_DISTANCE", 199.0)
    with pytest.raises(ValueError, match="CONTROL_CHANGED"):
        old.register()


def test_selection_revalidated_before_observation(clock):
    t = Trial(clock).start()
    t.receipt["body"]["evidence"]["contract"]["risk_budget"] = digest("more")
    t.receipt = sealed(t.receipt["body"])
    t.loaded = t.receipt["sha256"]
    with pytest.raises(ValueError, match="SELECTION"):
        t.compare({})


def test_change_one_term_changes_identity_and_breaks_readback(clock):
    t = Trial(clock)
    old = t.register()
    t.r["contract"]["risk_budget"] = digest("other")
    new = t.register()
    for role in p.lock.ROLES:
        assert old["body"]["arms"][role]["experiment"] != new["body"]["arms"][role]["experiment"]
    t.source["revision"] = "0" * 40
    with pytest.raises(ValueError, match="SOURCE"):
        p.review(lambda: t.source, new, trusted_order=t.anchor, reader="OPT")
    t.source["components"].pop("feature_pipeline")
    with pytest.raises(ValueError, match="COMPONENTS"):
        p.draft(p.PROTECT, t.source)


def test_wrong_prior_criterion_and_changed_trial_budget(clock):
    t = Trial(clock)
    first = t.register()
    later = Trial(clock, offset=100)
    later.r.update(trial=2, predecessor=first["sha256"])
    later.r["criteria"]["independent_trial_budget"]["value"] += 1
    with pytest.raises(ValueError, match="REVISION"):
        later.register(first)


def test_both_arms_have_no_training_or_execution_path(clock):
    t = Trial(clock, p.REOPEN).start()
    out = t.compare(t.reopen("1"))
    assert out["authority"] == "NONE"
    assert out["training_allowed"] is out["productive_apply_authorized"] is False
    t.now(51)
    with pytest.raises(ValueError, match="LATE"):
        t.compare(t.reopen("1"))


def test_draft_does_not_share_mutable_source(clock):
    t = Trial(clock)
    draft = p.draft(t.q, t.source)
    t.source["components"]["fee_model"].clear()
    assert p.read(draft, t.r["draft"])["source"]["components"]["fee_model"]
