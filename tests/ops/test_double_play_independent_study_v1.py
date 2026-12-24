"""Synthetic I12 timeline, native GVEF, order, signal, accounting and delivery readers."""

from copy import deepcopy
from decimal import Decimal as D

import pytest

from src.experiments import double_play_independent_study_v1 as study
from src.experiments.double_play_comparison_lock_v1 import digest, sealed
from tests.ops import test_double_play_comparison_lock_v1 as lock
from tests.ops import test_double_play_decision_cycle_v1 as cycle
from tests.ops import test_double_play_paper_pair_v1 as paper
from tests.ops import test_double_play_preregistration_v1 as reg

NS = 10**9
COSTS = dict(
    taker=".001", **{k: digest(k) for k in ("fee_model", "slippage_model", "funding_model")}
)


def pins(inputs):
    return {k: v["sha256"] for k, v in inputs.items()}


def window(slot, t):
    return dict(
        data=digest(slot),
        groups=[digest(["block", slot])],
        start_ns=(t + 12) * NS,
        end_ns=(t + 94) * NS,
    )


def terms(t):
    return dict(profile=paper.PROFILE, costs=COSTS, end=t + 82, funding_due=t + 35)


@pytest.fixture(scope="module")
def proof():
    return cycle.proof.__wrapped__()


class Run:
    block = 0
    first = 0
    second = 200

    def __init__(self, patch, proof):
        self.clock = [0]
        self.proof = proof
        self.results = {}
        self.evidence = {}
        self.routes = {}
        self.series = {k: str(k + 100) for k in (1, 2, 4, 5)}
        for mod in (study, study.lock, study.shadow, study.registration):
            patch.setattr(mod, "time_ns", lambda: self.clock[0] * NS)
        trial = reg.Trial(self.clock, study.registration.REOPEN)
        self.contract = dict(
            trial.r["contract"], profile=digest(paper.PROFILE), selector=digest("normal")
        )
        self.clock[0] = self.first + 6
        setup = lock.setup
        selection = lock.selection

        def bound(slot):
            p, r = setup(slot)
            p.update(question=proof[0]["claim"]["question"], source17=digest(proof[0]))
            p["compatibility"].update(
                profile=digest(paper.PROFILE),
                spec=digest(paper.CONTRACT.to_dict()),
                costs=digest(COSTS),
            )
            r.update(
                pair=digest(p),
                approval=self.state["sha256"] if hasattr(self, "state") else digest("ok"),
            )
            return p, r

        def select(o):
            s = selection(o)
            k = s["slot"]
            return dict(s, session=f"scheduled-{self.series[k]}-s{k}")

        patch.setattr(paper, "COSTS", COSTS)
        patch.setattr(lock, "setup", bound)
        patch.setattr(lock, "selection", select)
        self.spec = dict(
            pair=bound(1)[0],
            model=digest("model"),
            trained_ns=(self.first + 4) * NS,
            approval=digest("isolated"),
            contract=self.contract,
            windows={"1": window(1, self.first), "2": window(2, self.second)},
            terms=terms(self.second),
            registered_ns=(self.first + 5) * NS,
        )
        self.start()

    def start(self):
        self.state = study.begin(
            sealed(self.spec),
            trusted_request=digest(self.spec),
            judgment=self.proof[0],
            trace=self.proof[1],
        )

    def link(self, s):
        slot = s["slot"]
        if slot not in (4, 5):
            return {}
        key = str(slot)
        group = self.orders[key]["body"]["request"]["windows"]["independent"]["groups"][0]
        link = study.bind_independent(
            self.state,
            self.orders[key],
            sealed(s),
            group,
            lambda: self.source,
            trusted_state=self.state["sha256"],
            trusted_selection=digest(s),
        )
        return dict(link=link, link_pin=link["sha256"])

    def shadow(
        self,
        slot=1,
        *,
        model="model",
        trained=4,
        missing=False,
        abort=False,
        depth="3",
        danger=True,
    ):
        t = self.first if slot == 1 else 300 + 200 * self.block
        p, r = lock.setup(slot)
        r.update(
            data=digest(slot if slot == 1 else slot + 2 * self.block),
            cutoff_ns=(t + 6) * NS,
            completed_ns=(t + 7) * NS,
            registered_ns=(t + 8) * NS,
            expires_ns=(t + 99) * NS,
        )
        self.clock[0] = t + 10
        o = lock.issue(p, r)
        dev = self.results.get(1)
        prediction = study.shadow.predict(
            o,
            trusted_order=o["sha256"],
            target_ns=(t + 82) * NS,
            expected="0.01",
            model=digest(model),
            development=dev,
            trusted_development=dev and dev["sha256"],
        )
        s = lock.selection(o)
        s.update(created_ns=(t + 11) * NS, selected_ns=(t + 12) * NS, start_ns=(t + 13) * NS)
        self.clock[0] = t + 13
        link = self.link(s)
        self.clock[0] = t + 14
        _, load = lock.load(o, lock.bind(o, s), lock.artifacts())
        decision = f"exit-{slot}"
        pkt = dict(
            session=s["session"],
            instrument="TEST",
            currency="USD",
            decision=decision,
            observed=t + 20,
            funding_deadline=t + 100,
        )
        event = dict(
            load=load,
            case=dict(status="COMMON_EXIT", divergence=None, packet=pkt, fill_cutoff=t + 22),
            forecast=dict(
                packet=study.lock.owner.digest(pkt),
                currency="USD",
                training_known_at=trained,
                frozen_at=t + 20,
                expected_net_quote="-0.4",
                horizon_seconds=60,
                candidate=digest("candidate"),
            ),
            market=dict(
                decision=decision,
                instrument="TEST",
                source=digest(["input", slot if slot == 1 else slot + 2 * self.block]),
                mark="98",
                book=dict(
                    old="-1",
                    target="1",
                    asks=[["99", depth]],
                    bids=[["97", "3"]],
                    unit="NATIVE_CONTRACTS",
                ),
                mark_ns=(t + 18) * NS,
                book_ns=(t + 19) * NS,
                known_ns=(t + 20) * NS,
                expires_ns=(t + 21) * NS,
            ),
            response=dict(
                active=True,
                answer="STOP",
                key=digest([o["sha256"], s["session"], decision]),
                source="guard",
                known=(t + 19) * NS,
                expires=(t + 21) * NS,
            ),
        )
        self.clock[0] = t + 21
        inputs = dict(
            order=o, selection=sealed(s), prediction=prediction, observation=sealed(event)
        )
        commit = study.commit_signal(
            self.state,
            **inputs,
            trusted_state=self.state["sha256"],
            anchors=pins(dict(inputs, load=load)),
            **link,
        )
        record = commit["body"]["record"]
        b = record["body"]
        end = b["target_ns"]
        outcome = sealed(
            dict(
                record=record["sha256"],
                identity=b["identity"],
                decision=decision,
                candidate=digest("candidate"),
                session=s["session"],
                data=r["data"],
                target_ns=end,
                training_allowed=False,
                manifest=digest(["manifest", slot if slot == 1 else slot + 2 * self.block]),
                known_ns=end + NS,
                completed_ns=end + 2 * NS,
                status="ABORT" if abort else "PASS",
                incomplete=abort,
                reason="GAP" if abort else None,
                typed=True,
                start_ns=end - 60 * NS,
                start_mark="100",
                start_known_ns=end - 59 * NS,
                start_valid_until_ns=end - 58 * NS,
                start_final=True,
                mark_ns=end,
                mark=None if abort else "101",
                final=True,
                valid_until_ns=end + 2 * NS,
            )
        )
        ref = (
            None
            if missing
            else dict(
                key=b["key"],
                known=b["observed_ns"],
                expires=b["observed_ns"],
                source="independent",
                independent=True,
                danger=danger,
            )
        )
        self.clock[0] = t + 85
        receipt = study.shadow.settle(
            record,
            prediction,
            outcome,
            trusted_record=record["sha256"],
            trusted_prediction=prediction["sha256"],
            trusted_outcome=outcome["sha256"],
            reference=ref,
            trusted_reference=ref and digest(ref),
        )
        self.state, self.results[slot], self.evidence[str(slot)] = study.settle_signal(
            self.state,
            commit,
            outcome,
            verified_result=receipt["sha256"],
            trusted_state=self.state["sha256"],
            trusted_commit=commit["sha256"],
            trusted_outcome=outcome["sha256"],
            reference=ref,
            trusted_reference=ref and digest(ref),
        )
        self.routes[slot] = dict(
            order=o, result=self.results[slot], record=record, prediction=prediction
        )

    def account(self, slot=2, *, trained=4, gap=False, prior=None, net="-1"):
        inputs, _ = paper.build(
            (self.clock, self.results[slot - 1]),
            slot,
            prior or self.results.get(2),
            net=net,
            start=self.second,
        )
        tape = inputs["tape"]["body"]
        o = inputs["order"]
        s = dict(inputs["selection"]["body"], session=f"scheduled-{self.series[slot]}-s{slot}")
        self.clock[0] -= 71
        link = self.link(s)
        self.clock[0] += 1
        _, load = lock.load(o, lock.bind(o, s), lock.artifacts())
        self.clock[0] += 70
        inputs.update(selection=sealed(s), load=load)
        tape.update(load=load["sha256"], session=s["session"])
        _, turn, hold, _ = tape["events"]
        f = turn["forecast"]
        f.update(
            training_known_at=trained,
            packet=study.lock.owner.digest(
                dict(
                    session=tape["session"],
                    instrument="TEST",
                    currency="USD",
                    decision="EXIT",
                    observed=turn["known"],
                    funding_deadline=hold["funding"]["event"],
                )
            ),
        )
        if gap:
            hold["book"] = None
        inputs["tape"] = sealed(tape)
        self.state, self.results[slot], self.evidence[str(slot)] = study.accounts(
            self.state,
            inputs,
            trusted_state=self.state["sha256"],
            anchors=pins(inputs),
            contract=paper.CONTRACT,
            **link,
        )
        self.routes[slot] = dict(order=inputs["order"], result=self.results[slot])

    def freeze(self, *, bad=None):
        orders = {}
        for slot in (4, 5):
            trial = reg.Trial(self.clock, study.registration.REOPEN, slot=slot)
            r = trial.r
            w = r["windows"]
            w["development"] = self.spec["windows"][str(slot - 3)]
            w["validation"].update(start_ns=296 * NS, end_ns=298 * NS)
            w["independent"] = window(
                slot + 2 * self.block, (300 if slot == 4 else 400) + 200 * self.block
            )
            r.update(
                contract=self.contract,
                development=self.results[slot - 3]["sha256"],
                completed_ns=299 * NS,
                registered_ns=300 * NS,
                expires_ns=500 * NS,
            )
            r["criteria"]["independent_expiry"]["value"] = 500 * NS
            if slot == 5:
                if bad == "parent":
                    r["development"] = self.results[1]["sha256"]
                if bad == "group":
                    w["independent"]["groups"] = window(4, 300)["groups"]
                if bad == "criteria":
                    r["criteria"]["minimum_coverage"]["value"] = ".8"
                if bad == "clock":
                    w["independent"]["start_ns"] = 383 * NS
                if bad == "instrument":
                    r["contract"] = dict(self.contract, instrument="OTHER")
            self.clock[0] = 301
            orders[str(slot)] = trial.register()
        self.orders = orders
        self.source = trial.source
        self.clock[0] = 313 if bad == "late" else 302
        self.state = study.freeze(
            self.state,
            orders,
            lambda: trial.source,
            terms(400 + 200 * self.block),
            trusted_state=self.state["sha256"],
            trusted_orders=pins(orders),
            trusted_terms=digest(terms(400 + 200 * self.block)),
        )


@pytest.fixture
def run(monkeypatch, proof):
    return Run(monkeypatch, proof)


def test_full_review(run):
    run.shadow()
    run.account()
    run.freeze()
    run.shadow(4)
    run.account(5, net=".02")
    assert run.state["body"]["next"] == "REVIEW"
    for slot in (2, 5):
        row = run.results[slot]["body"]
        assert row["arms"]["baseline"]["events"][0]["before"]["fills"] == 0
        assert D(row["candidate_minus_baseline"]) == (D("-2.895") if slot == 2 else D(0))
    cost = run.evidence["2"]["body"]["trace"]["costs"]
    assert D(cost["fee_saving"]) == D(".215")
    assert D(cost["funding_difference"]) == D("-.11")
    assert D(cost["execution_included"]) == -3
    report = study.review(
        run.state, run.evidence, trusted_state=run.state["sha256"], anchors=pins(run.evidence)
    )["body"]
    assert report["training_inputs"] == [] and report["ranking"] is None
    index = {}
    for slot, items in run.routes.items():

        def send():
            return study.deliver(
                index,
                run.state,
                items,
                trusted_state=run.state["sha256"],
                anchors=pins(items),
                judgment=run.proof[0],
                trace=run.proof[1],
            )

        entry, added = send()
        assert added and send() == (entry, False)
        recipients = entry["body"]["recipients"]
        assert ("VALIDATION_REVIEW_ONLY" in recipients) == (slot >= 4)
        if slot >= 4:
            assert list(recipients) == ["VALIDATION_REVIEW_ONLY"]
    assert len(index) == 4


@pytest.mark.parametrize("bad", ["parent", "group", "criteria", "clock", "instrument", "late"])
def test_freeze_is_a_joint_gate(run, bad):
    run.shadow()
    run.account()
    with pytest.raises(ValueError):
        run.freeze(bad=bad)
    assert run.state["body"]["next"] == "FREEZE"


@pytest.mark.parametrize(
    "bad",
    [
        "authority",
        "slot",
        "time",
        "model",
        "cost",
        "question",
        "ma",
        "currency",
        "horizon",
        "terms",
        "reuse",
        "taker",
        "profile",
        "contract",
        "funding",
        "overdue",
    ],
)
def test_before_development(run, bad):
    s = deepcopy(run.spec)
    if bad == "authority":
        s["training_allowed"] = True
    if bad == "slot":
        s["windows"]["3"] = s["windows"].pop("2")
    if bad == "time":
        s["registered_ns"] = 6 * NS
    if bad == "model":
        s["model"] = "missing"
    if bad == "cost":
        s["contract"]["fee_model"] = digest("different")
    if bad == "question":
        s["pair"]["question"] = digest("ma")
    if bad == "ma":
        s["pair"]["arms"]["candidate"]["experiment"] = digest("other")
    if bad == "currency":
        s["contract"]["currency"] = "USDT"
    if bad == "horizon":
        s["pair"]["compatibility"]["horizon_seconds"] = 180
    if bad == "terms":
        s["terms"]["end"] = 300
    if bad == "reuse":
        s["windows"]["2"]["data"] = s["windows"]["1"]["groups"][0]
    if bad == "taker":
        s["contract"]["taker"] = ".05"
    if bad == "profile":
        s["terms"]["profile"]["capital"] = "1000"
    if bad == "contract":
        s["contract"]["spec"] = digest("other")
    if bad == "overdue":
        s["terms"]["funding_due"] = 1
    if bad == "funding":
        s["terms"]["costs"]["funding_model"] = digest("other")
    run.spec = s
    with pytest.raises(ValueError):
        run.start()


@pytest.mark.parametrize("bad", ["missing", "depth", "danger", "abort"])
def test_unresolved_safety_or_abort_no_paper(run, bad):
    run.shadow(
        missing=bad == "missing",
        depth="1" if bad == "depth" else "3",
        danger=bad != "danger",
        abort=bad == "abort",
    )
    assert run.state["body"]["next"] == "STOP"
    msg = run.evidence["1"]["body"]
    assert (
        msg["reason"]
        == {"missing": "PROTECTION", "depth": "DEPTH", "danger": "PROTECTION", "abort": "GAP"}[bad]
    )
    assert not msg["training_allowed"] and msg["path"] == "A"
    with pytest.raises(ValueError):
        run.account()


def test_stop_reason_is_bound_even_if_receipt_is_resealed(run):
    run.shadow(abort=True)
    state = run.state
    evidence = run.evidence
    review = study.review(state, evidence, trusted_state=state["sha256"], anchors=pins(evidence))
    assert review["body"]["records"]["1"]["reason"] == "GAP"
    assert review["body"]["status"] == "INCOMPLETE"
    evidence["1"] = sealed(dict(evidence["1"]["body"], reason=None))
    with pytest.raises(ValueError, match="I12_RETURN"):
        study.review(state, evidence, trusted_state=state["sha256"], anchors=pins(evidence))


def test_gap_has_no_economic_value(run):
    run.shadow()
    run.account(gap=True)
    assert run.state["body"]["next"] == "STOP"
    assert run.results[2]["body"]["candidate_minus_baseline"] is None
    assert run.evidence["2"]["body"]["trace"]["costs"] is None


@pytest.mark.parametrize(
    "bad",
    ["historical", "parallel", "model", "late_model", "training", "source", "swap", "missing_link"],
)
def test_holdout_integrity(run, bad, monkeypatch):
    run.shadow()
    run.account()
    run.freeze()
    if bad == "historical":
        run.series[4] = "50100783401"
    if bad == "parallel":
        run.series[4] = run.series[2]
    if bad == "source":
        run.source["revision"] = "b" * 40
    if bad == "swap":
        run.orders["4"] = run.orders["5"]
    if bad == "missing_link":
        monkeypatch.setattr(run, "link", lambda _: {})
    with pytest.raises(ValueError):
        run.shadow(
            4,
            model="changed" if bad == "model" else "model",
            trained=5 if bad == "late_model" else 4,
        )
        if bad == "training":
            run.account(5, trained=399)


def test_wrong_prior_and_receipt_rejected(run):
    run.shadow()
    run.account()
    run.freeze()
    run.shadow(4)
    wrong = sealed(dict(run.results[2]["body"], status="INCOMPLETE"))
    with pytest.raises(ValueError, match="PARENTS"):
        run.account(5, prior=wrong)
    run.account(5)
    e = run.evidence.copy()
    e["5"] = e["2"]
    with pytest.raises(ValueError):
        study.review(run.state, e, trusted_state=run.state["sha256"], anchors=pins(e))
    forged = dict(run.routes[5], result=run.results[2])
    with pytest.raises(ValueError):
        study.deliver(
            {},
            run.state,
            forged,
            trusted_state=run.state["sha256"],
            anchors=pins(forged),
            judgment=run.proof[0],
            trace=run.proof[1],
        )


def test_reviewer_does_not_accept_pre_freeze_state(run):
    run.shadow()
    run.account()
    with pytest.raises(ValueError):
        study.review(
            run.state, run.evidence, trusted_state=run.state["sha256"], anchors=pins(run.evidence)
        )


def test_old_paper_reader_still_requires_independent_shadow(run):
    run.shadow()
    with pytest.raises(ValueError, match="PAPER_PAIR_SHADOW"):
        paper.run(*paper.build((run.clock, run.results[1])))


def test_generation_substitution():
    from scripts.ops import prepare_double_play_independent_study_v1 as cli

    with pytest.raises(ValueError, match="GENERATION"):
        cli.generation(b"{}", "50100783401")
