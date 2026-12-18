"""Test-only timelines and safety files. No live state or allocation changes."""

from copy import deepcopy
from hashlib import sha256
import json
import pytest

from src.experiments import double_play_test_recovery_v1 as study
from src.experiments.double_play_comparison_lock_v1 import digest, sealed
from tests.ops import test_double_play_test_reference_v1 as old
from tests.ops import test_double_play_synchronized_portfolio_v1 as portfolios
from tests.ops import test_double_play_independent_study_v1 as independent

NS = 10**9
OWNER = old.OWNER


@pytest.fixture(scope="module")
def proof():
    return old.proof.__wrapped__()


def source(patch, proof, series, **criteria):
    # Separate tapes and run identities per comparison, same original policy.
    def key(x):
        return (
            digest([series, x])
            if type(x) is int or (type(x) is list and x and x[0] == "block")
            else digest(x)
        )

    patch.setattr(independent, "digest", key)
    patch.setattr(independent.paper, "digest", key)
    run = independent.Run(patch, proof)
    run.series = {slot: str(series + slot) for slot in run.series}
    # The fixture has already assigned the data digests. Only the synthetic terminal book changes.
    build = independent.paper.build

    def books(*args, **kwargs):
        raw, terms = build(*args, **kwargs)
        if args[1] == 5:
            raw["tape"]["body"]["events"][-1].update(
                mark="115", book=dict(bids=[["114", "5"]], asks=[["116", "5"]])
            )
        return raw, terms

    patch.setattr(independent.paper, "build", books)
    run.shadow()
    run.account()
    # One independent Paper outcome per disposable trial. Set its criteria on
    # both requests before registration, never by editing a sealed result.
    register = independent.reg.Trial.register

    def single_pair(trial, previous=None):
        trial.r["expires_ns"] = 900 * NS
        limits = dict(
            independent_sessions=1, effective_sample_size="1", independent_expiry=900 * NS
        )
        for key, value in (limits | criteria).items():
            trial.r["criteria"][key]["value"] = value
        return register(trial, previous)

    patch.setattr(independent.reg.Trial, "register", single_pair)
    run.freeze()
    run.shadow(4)
    run.account(5)
    a, b = [old.previous.observe(run.routes[k], proof) for k in (2, 5)]
    plan, receipt = old.previous.independent(a, b)
    controls = run.orders["5"]["body"]["request"]["criteria"]
    state = run.state["body"]
    plan["registration"] = digest(
        dict(orders=state["orders"], model=run.spec["model"], criteria=controls)
    )
    receipt.update(loaded=deepcopy(plan), plan=digest(plan), status="CONFIRMED")
    for field, key in (
        ("uncertainty", "uncertainty_method"),
        ("boundary", "decision_boundary"),
        ("stopping", "independent_stopping_rule"),
    ):
        receipt[field] = dict(
            method=controls[key]["value"], evidence=digest([series, field]), status="PASS"
        )
    receipt["uncertainty"]["effective_sample_size"] = "1"
    methods = {
        "risk": "risk_acceptance",
        "costs": "cost_stress",
        "multiple_testing": "multiplicity_correction",
    }
    verdict = old.previous.verdict(a, b, plan, receipt)
    pair = sealed(run.spec["pair"])
    portfolio = portfolios.run(*portfolios.inputs())
    checks = {
        k: sealed(
            dict(
                domain=k,
                criterion=controls[methods[k]]["value"] if k in methods else None,
                pair=pair["sha256"],
                measurement=b["body"]["source"],
                validation=verdict["sha256"],
                evidence=portfolio["sha256"] if k == "portfolio" else digest(k),
                known_ns=485 * NS,
                status="PASS",
                reason="synthetic receipt",
            )
        )
        for k in old.study.DOMAINS
    }
    return dict(
        development=a,
        independent=b,
        plan=plan,
        receipt=receipt,
        pair=pair,
        checks=checks,
        anchors=dict(
            development=a["sha256"],
            independent=b["sha256"],
            plan=digest(plan),
            receipt=digest(receipt),
            pair=pair["sha256"],
            checks=independent.pins(checks),
        ),
        study=run.state,
        registrations=run.orders,
        returns=run.evidence,
        portfolio=portfolio,
        pins=dict(
            study=run.state["sha256"],
            returns=independent.pins(run.evidence),
            portfolio=portfolio["sha256"],
        ),
    )


@pytest.fixture(scope="module")
def bundles(proof):
    results = []
    for n in (100, 200):
        with pytest.MonkeyPatch.context() as patch:
            results.append(source(patch, proof, n))
    return results


class Trial:
    def __init__(self, path, head, clock, bundles):
        self.path = path
        self.head = head
        self.clock = clock
        self.bundles = bundles
        self.gate = path / "safety.json"
        self.write("ACTIVE")

    def write(self, state):
        self.gate.write_text(json.dumps(dict(state=state)))

    @property
    def body(self):
        return study.history(self.path, expected=self.head)[-1]["body"]

    def guard(self, t):
        return dict(
            file=sha256(self.gate.read_bytes()).hexdigest()
            if self.gate.exists()
            else digest("missing"),
            danger=False,
            pending=[],
            position="0",
            reserved="0",
            reconciled=True,
            source=digest(t),
            cause_cleared=True,
            known_ns=t * NS,
            expires_ns=(t + 2) * NS,
        )

    def send(self, t, kind, **args):
        self.clock[0] = t
        if kind in ("READ", "SWITCH", "RESUME"):
            args.setdefault("guard", self.guard(t))
        self.cmd = sealed(dict(head=self.head, kind=kind, **args))
        output = self.submit(self.cmd)
        self.head = output["head"]
        return output

    def submit(self, cmd):
        return study.submit(self.path, cmd, trusted=cmd["sha256"])

    def candidate_input(self, t, *, approval=None, data=None, selector=None, rotation=None):
        state = self.body
        head = state["history"][-1]
        setup, select = old.prior.setup, old.prior.selection

        def bound(slot):
            pair, r = setup(slot)
            r["approval"] = head["sha256"] if approval is None else approval
            return pair, r

        def selection(o):
            s = select(o)
            if selector is not None:
                s["selector"] = selector
            if rotation is not None:
                s["rotation"] = rotation
            return s

        issue = old.prior.issue

        def register(pair, r):
            if data is not None:
                r["data"] = data
            return issue(pair, r)

        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(old.prior, "setup", bound)
            patch.setattr(old.prior, "selection", selection)
            patch.setattr(old.prior, "issue", register)
            raw = old.inputs((self.clock, None), t, "candidate")
        raw["model"] = digest("model")
        raw["forecast"]["training_known_at"] = 4
        return raw

    def read(self, t, role="baseline", **kw):
        raw = (
            self.candidate_input(t)
            if role == "candidate"
            else old.inputs((self.clock, None), t, role)
        )
        return self.send(t + 21, "READ", input=sealed(raw), **kw)

    def review(self, t=500, index=0):
        self.read(t)
        self.send(t + 22, "REVIEW", bundle=self.bundles[index])
        s = self.body
        return dict(
            scope=study.ref.SCOPE,
            owner=OWNER,
            proposal=s["proposal"]["sha256"],
            from_head=s["history"][-1]["sha256"],
            target=digest(s["pair"]["body"]["arms"]["candidate"]),
            fallback=study.ref.FALLBACK,
            issued_ns=(t + 23) * NS,
            expires_ns=(t + 80) * NS,
        )

    def switch(self, t=500, index=0):
        permit = self.review(t, index)
        self.send(t + 24, "SWITCH", permit=permit)

    def stop(self, t=500):
        self.send(
            t + 53,
            "ROLLBACK",
            incident=dict(
                head=self.body["history"][-1]["sha256"],
                reason="PROTECTION",
                known_ns=(t + 52) * NS,
                evidence=digest(["incident", t]),
            ),
        )

    def release(self, t=500):
        return dict(
            scope=study.ref.SCOPE,
            head=self.head,
            owner=OWNER,
            incident=self.body["incident"],
            basis=digest(["test recovery", t]),
            approved_ns=(t + 54) * NS,
            cooldown_ns=3 * NS,
            expires_ns=(t + 100) * NS,
        )


@pytest.fixture
def trial(monkeypatch, bundles):
    clock = [491]
    monkeypatch.setattr(study.ref.lock, "time_ns", lambda: clock[0] * NS)
    pair = bundles[0]["pair"]
    setup = old.prior.setup

    def bound(slot):
        _, r = setup(slot)
        r.update(pair=pair["sha256"])
        return deepcopy(pair["body"]), r

    monkeypatch.setattr(old.prior, "setup", bound)
    with study.sandbox(pair, trusted_pair=pair["sha256"], owner=OWNER) as (root, head):
        yield Trial(root, head, clock, deepcopy(bundles))


def test_two_rounds(trial):
    for i, t in enumerate((500, 700)):
        if i:
            trial.send(t - 1, "NEXT", pair=trial.bundles[i]["pair"])
        trial.switch(t, i)
        assert trial.body["stage"] == "TRIAL"
        x = trial.read(t + 30, "candidate")["decision"]
        assert x["first"]["action"] == "CLOSE" and x["original_action"] == "TURN" and x["changed"]
        trial.stop(t)
        assert trial.body["stage"] == "STOP"
        trial.send(t + 54, "AUTHORIZE", release=trial.release(t))
        trial.send(t + 55, "RESUME")
        assert trial.body["result"]["status"] == "WAIT_FOR_COOLDOWN"
        trial.send(t + 57, "RESUME")
        assert trial.body["stage"] == "CLEARED"
        assert not trial.body["history"][-1]["body"]["blocked"]
        assert trial.body["result"]["release"] == digest(
            trial.release(t) | {"head": trial.body["release"]["head"]}
        )
        y = trial.read(t + 60)["decision"]
        assert not y["changed"] and y["first"]["action"] == "TURN"
        assert (
            y["original_arm"]
            == x["original_arm"]
            == digest(trial.bundles[0]["pair"]["body"]["arms"]["baseline"])
        )
        assert trial.body["generation"] == i + 1 and trial.body["stage"] == "RESTORED"


def recovered(trial):
    trial.switch()
    trial.read(530, "candidate")
    trial.stop()
    trial.send(554, "AUTHORIZE", release=trial.release())


@pytest.mark.parametrize(
    "bad",
    [
        "owner",
        "incident",
        "head",
        "basis",
        "scope",
        "approved_ns",
        "cooldown_ns",
        "expires_ns",
        "live",
        "boolean",
    ],
)
def test_separate_authority(trial, bad):
    trial.switch()
    trial.stop()
    a = trial.release()
    a[bad] = {
        "scope": "LIVE",
        "approved_ns": 553 * NS,
        "cooldown_ns": -1,
        "expires_ns": 557 * NS,
    }.get(bad, "wrong")
    if bad == "boolean":
        del a[bad]
        a["cooldown_ns"] = False
    with pytest.raises(ValueError, match="RELEASE"):
        trial.send(554, "AUTHORIZE", release=a)
    assert trial.body["stage"] == "STOP"


@pytest.mark.parametrize(
    "bad",
    [
        "missing",
        "invalid",
        "ambiguous",
        "DISABLED",
        "KILLED",
        "RECOVERING",
        "unknown_submit",
        "cancel_pending",
        "unreconciled",
        "danger",
        "funds",
        "exposure",
        "stale",
        "future",
        "wrong_state",
        "cause",
        "veto",
        "symlink",
    ],
)
def test_no_release_on_time_alone(trial, bad, monkeypatch):
    recovered(trial)
    if bad in ("KILLED", "RECOVERING", "DISABLED"):
        trial.write(bad)
    if bad == "missing":
        trial.gate.unlink()
    if bad == "invalid":
        trial.gate.write_text("{")
    if bad == "ambiguous":
        trial.gate.write_text('{"state":"KILLED","state":"ACTIVE"}')
    if bad == "symlink":
        other = trial.path / "other.json"
        trial.gate.rename(other)
        trial.gate.symlink_to(other)
    if bad == "veto":
        monkeypatch.setenv("PEAK_KILL_SWITCH", "1")
    g = trial.guard(557)
    g.update(
        {
            "unknown_submit": dict(pending=["SUBMISSION_UNKNOWN"]),
            "cancel_pending": dict(pending=["CANCEL_PENDING"]),
            "unreconciled": dict(reconciled=False),
            "danger": dict(danger=True),
            "funds": dict(reserved="0.01"),
            "exposure": dict(position="-1"),
            "stale": dict(expires_ns=557 * NS),
            "future": dict(known_ns=558 * NS),
            "wrong_state": dict(file=digest("wrong")),
            "cause": dict(cause_cleared=False),
        }.get(bad, {})
    )
    out = trial.send(557, "RESUME", guard=g)
    assert not out["decision"] and trial.body["stage"] == "STOP"
    event = trial.body["result"]
    assert not event["gate"]["allowed"]
    assert event["learning_a"]["body"]["recipient"] == "LEARNING_A"
    assert event["learning_a"]["body"]["trainable"] is False
    assert event["learning_a"]["body"]["quality"] == "UNRESOLVED"
    assert not trial.submit(trial.cmd)["fresh"]
    with pytest.raises(ValueError, match="STAGE"):
        trial.read(560)


def test_second_veto_or_expiry_before_first_action(trial):
    recovered(trial)
    trial.send(557, "RESUME")
    trial.write("KILLED")
    assert trial.read(560)["decision"] is None
    assert trial.body["stage"] == "STOP"
    trial.write("ACTIVE")
    with pytest.raises(ValueError, match="STAGE"):
        trial.read(590)


def test_permission_expires_after_clearance(trial):
    recovered(trial)
    trial.send(557, "RESUME")
    assert trial.read(579)["decision"] is None
    assert trial.body["result"]["status"] == "RELEASE_EXPIRED"


@pytest.mark.parametrize(
    "bad",
    [
        "target",
        "owner",
        "expires_ns",
        "scope",
        "fallback",
        "from_head",
        "proposal",
        "issued_ns",
        "risk",
    ],
)
def test_permit_binding(trial, bad):
    a = trial.review()
    a[bad] = {"expires_ns": 524 * NS, "issued_ns": 522 * NS}.get(bad, digest("wrong"))
    with pytest.raises(ValueError, match="PERMIT"):
        trial.send(524, "SWITCH", permit=a)
    assert trial.body["stage"] == "PROPOSED"


@pytest.mark.parametrize(
    "bad",
    [
        "return",
        "study",
        "portfolio",
        "pair",
        "costs",
        "plan",
        "receipt",
        "holdout",
        "ledger",
        "missing",
        "failed",
        "risk",
    ],
)
def test_review_does_not_confer_rights(trial, bad):
    trial.read(500)
    b = trial.bundles[0]
    if bad == "return":
        b["returns"]["5"] = b["returns"]["2"]
    if bad == "study":
        b["study"] = trial.bundles[1]["study"]
    if bad == "portfolio":
        b["pins"]["portfolio"] = digest("unbound")
    if bad == "pair":
        b["pair"]["body"]["revision"] = "c" * 40
    if bad == "costs":
        b["checks"]["costs"]["body"]["known_ns"] = 600 * NS
    if bad == "plan":
        b["plan"]["version"] = digest("new")
    if bad == "receipt":
        b["receipt"]["measurement"] = digest("unrelated")
    if bad == "holdout":
        b["receipt"]["training_used"] = True
    if bad == "ledger":
        b["portfolio"]["body"]["ledgers"]["rise"]["complete"] = False
    if bad == "missing":
        for v in (b["checks"], b["anchors"]["checks"]):
            del v["multiple_testing"]
    if bad in ("failed", "risk"):
        k = "regime" if bad == "failed" else "risk"
        row = sealed(dict(b["checks"][k]["body"], status="FAIL"))
        b["checks"][k] = row
        b["anchors"]["checks"][k] = row["sha256"]
    if bad in ("failed", "risk", "missing"):
        trial.send(522, "REVIEW", bundle=b)
        if bad == "risk":
            assert trial.body["result"]["review"]["body"]["action"] == "BLOCK"
            assert trial.body["stage"] == "STOP"
        assert (
            trial.body["result"]["status"]
            == {"failed": "KEEP", "risk": "PROTECTION", "missing": "WAIT"}[bad]
        )
    else:
        with pytest.raises(ValueError):
            trial.send(522, "REVIEW", bundle=b)
    assert trial.body["stage"] in ("STOP", "READY")
    assert trial.body["proposal"] is None


@pytest.mark.parametrize(
    "bad", ["forecast", "artifact", "expired", "guard", "early", "gate", "late"]
)
def test_bad_candidate_restores_only_verified_base(trial, bad):
    trial.switch()
    original = trial.body["history"][1]["sha256"]
    x = trial.candidate_input(530)
    if bad == "forecast":
        x["forecast"] = None
    if bad == "artifact":
        x["load"]["body"]["loaded"]["candidate"] = digest("other")
    if bad == "guard":
        x["guard"]["answer"] = "STOP"
    if bad == "gate":
        trial.write("KILLED")
    if bad == "late":
        x["forecast"]["frozen_at"] = 552
    if bad == "early":
        x["load"] = sealed(dict(x["load"]["body"], loaded_ns=532 * NS))
    trial.send(580 if bad == "expired" else 551, "READ", input=sealed(x))
    s = trial.body
    assert s["stage"] == "STOP" and s["result"]["decision"] is None
    assert s["history"][-1]["body"]["restored"] == original
    assert s["history"][-1]["body"]["blocked"] is True


def test_repeated_delivery_is_not_a_second_decision(trial):
    trial.switch()
    out = trial.read(530, "candidate")
    same = trial.submit(trial.cmd)
    assert same["receipt"] == out["receipt"] and not same["fresh"] and same["decision"] is None
    trial.stop()
    assert trial.body["version"] == 5


def test_conflicting_versions_stay_locked(trial):
    trial.switch()
    old_cmd = trial.cmd
    trial.read(530, "candidate")
    req = deepcopy(old_cmd["body"])
    req["permit"]["owner"] = digest("other")
    trial.head = trial.submit(sealed(req))["head"]
    assert trial.body["stage"] == "LOCKED"
    with pytest.raises(ValueError, match="LOCKED"):
        trial.stop()


def test_same_validation_may_not_start_second_trial(trial):
    recovered(trial)
    trial.send(557, "RESUME")
    trial.read(560)
    trial.send(600, "NEXT", pair=trial.bundles[0]["pair"])
    trial.read(601)
    with pytest.raises(ValueError, match="REUSE"):
        trial.send(623, "REVIEW", bundle=trial.bundles[0])


def test_reject_rewritten_baseline(trial):
    recovered(trial)
    trial.send(557, "RESUME")
    trial.read(560)
    p = trial.bundles[1]["pair"]["body"]
    p["arms"]["baseline"]["parameters"] = digest("rewrite")
    with pytest.raises(ValueError, match="ORIGINAL"):
        trial.send(600, "NEXT", pair=sealed(p))


def test_corrupt_previous_record_stops(trial):
    from contextlib import closing

    trial.switch()
    with closing(study._connect(trial.path)) as db, db:
        db.execute(
            "UPDATE journal SET packet=(SELECT packet FROM journal WHERE version=0) WHERE version=1"
        )
    with pytest.raises(ValueError, match="JOURNAL"):
        trial.read(530, "candidate")


def test_wrong_sandbox_path(tmp_path):
    with pytest.raises(ValueError, match="SANDBOX"):
        study.history(tmp_path, expected=digest("missing"))
    assert not list(tmp_path.iterdir())


def worker(trial, t, cmd, crash=False):
    import subprocess

    program = """
import sys,json,os
from pathlib import Path
from src.experiments import double_play_test_recovery_v1 as study
root,t,cmd,crash=json.load(sys.stdin)
study.ref.lock.time_ns=lambda:t*10**9
if crash:
    original=study._append
    def interrupt(*args):
        original(*args)
        os._exit(73)
    study._append=interrupt
print(json.dumps(study.submit(Path(root),cmd,trusted=cmd['sha256'])))
"""
    call = subprocess.run(
        ["./scripts/pt", "-B", "-c", program],
        text=True,
        input=json.dumps([str(trial.path), t, cmd, crash]),
        capture_output=True,
        timeout=60,
    )
    if crash:
        assert call.returncode == 73, call.stderr
        return None
    assert call.returncode == 0, call.stderr
    return json.loads(call.stdout.splitlines()[-1])


def test_crash_and_first_action_in_new_worker(trial):
    permit = trial.review()
    cmd = sealed(dict(kind="SWITCH", head=trial.head, permit=permit, guard=trial.guard(524)))
    worker(trial, 524, cmd, crash=True)
    assert trial.body["stage"] == "PROPOSED"
    trial.head = worker(trial, 524, cmd)["head"]
    assert trial.body["stage"] == "TRIAL"
    assert not trial.submit(cmd)["fresh"]
    trial.read(530, "candidate")
    trial.stop()
    trial.send(554, "AUTHORIZE", release=trial.release())
    cmd = sealed(dict(kind="RESUME", head=trial.head, guard=trial.guard(557)))
    trial.head = worker(trial, 557, cmd)["head"]
    assert trial.body["stage"] == "CLEARED"
    data = old.inputs((trial.clock, None), 560, "baseline")
    cmd = sealed(dict(kind="READ", head=trial.head, guard=trial.guard(581), input=sealed(data)))
    out = worker(trial, 581, cmd)
    trial.head = out["head"]
    assert out["decision"]["first"]["action"] == "TURN" and trial.body["stage"] == "RESTORED"
    assert trial.submit(cmd)["decision"] is None


def test_new_active_generation_invalidates_clearance(trial, tmp_path, monkeypatch):
    from tests.ops import test_managed_filegate_v1 as managed

    recovered(trial)
    trial.gate.unlink()
    real = managed.ManagedFilegateV1

    def in_sandbox(*, state_path, root, clock):
        return real(state_path=trial.gate, root=root, clock=clock)

    monkeypatch.setattr(managed, "ManagedFilegateV1", in_sandbox)
    g = managed.safety.__wrapped__(tmp_path, monkeypatch)
    g.path = trial.gate
    monkeypatch.setenv("PEAK_KILL_SWITCH_STATE_PATH", str(g.path))
    g.writer.release_v1(**managed._approved(g))
    trial.send(557, "RESUME")
    assert trial.body["stage"] == "CLEARED"
    g.writer.kill_v1(cause="R01", reason="new incident")
    g.writer.release_v1(**managed._approved(g))
    assert trial.read(560)["decision"] is None
    assert trial.body["result"]["status"] == "SAFETY_CHANGED"
    assert trial.body["stage"] == "STOP"


def test_new_generation_before_candidate(trial):
    trial.switch()
    trial.gate.write_text(json.dumps(dict(state="ACTIVE", generation=2)))
    assert trial.read(530, "candidate")["decision"] is None
    assert trial.body["result"]["status"] == "SAFETY_CHANGED"
    assert trial.body["history"][-1]["body"]["role"] == "baseline"


def test_concurrent_retries(trial):
    from concurrent.futures import ThreadPoolExecutor

    trial.switch()
    data = trial.candidate_input(530)
    cmd = sealed(dict(kind="READ", head=trial.head, guard=trial.guard(551), input=sealed(data)))
    trial.clock[0] = 551
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(trial.submit, [cmd, cmd]))
    assert len({r["receipt"] for r in results}) == 1
    assert sum(r["fresh"] for r in results) == sum(r["decision"] is not None for r in results) == 1


def test_danger_during_wait_invalidates_release(trial):
    recovered(trial)
    trial.send(555, "RESUME", guard=dict(trial.guard(555), danger=True))
    assert trial.body["stage"] == "STOP"
    assert trial.body["result"]["learning_a"]["body"]["guard"]["evidence"]["danger"] is True
    with pytest.raises(ValueError, match="STAGE"):
        trial.send(557, "RESUME")


def test_no_change_is_not_an_improvement(trial):
    trial.switch()
    data = trial.candidate_input(530)
    data["forecast"]["expected_net_quote"] = "0.4"
    out = trial.send(551, "READ", input=sealed(data))
    assert out["decision"]["first"]["action"] == out["decision"]["original_action"] == "TURN"
    assert out["decision"]["changed"] is False
    assert trial.body["independent_improvement"] is None
    assert not trial.body["training_allowed"]


def test_reconcile_uses_exact_amounts_and_rejects_residue():
    from scripts.ops.prepare_double_play_test_recovery_v1 import reconcile

    gate = dict(block=True, reduce=True)
    b = dict(
        scope="ISOLATED_PAPER_BOOKS",
        prior_gate=dict(block=False),
        entry=gate,
        reversal=gate,
        cancel=gate,
        exit=gate,
        reentry=gate,
        reduce_fill=dict(reduce_only=True),
        cancellation="NO_PENDING_ORDER",
        initial=dict(equity="25.030400"),
        after=dict(
            fills=2,
            margin="0.00",
            position="0",
            equity="25.099967",
            free="25.09996700",
            fees="0.02443300",
            realized="0.094",
            funding="0",
        ),
        actual_slot_effect=None,
        quality="UNRESOLVED",
    )
    assert reconcile(b) == b
    for field in ("margin", "position", "fees", "free", "realized", "funding"):
        with pytest.raises(ValueError, match="RECONCILE"):
            reconcile(dict(b, after=dict(b["after"], **{field: "0.00000001"})))


def test_final_rejection_cannot_be_relabelled(trial):
    trial.read(500)
    b = deepcopy(trial.bundles[0])
    review = sealed(dict(b["checks"]["costs"]["body"], status="FAIL"))
    b["checks"]["costs"] = review
    b["anchors"]["checks"]["costs"] = review["sha256"]
    trial.send(522, "REVIEW", bundle=b)
    assert trial.body["result"]["status"] == "KEEP"
    with pytest.raises(ValueError, match="REUSE"):
        trial.send(523, "REVIEW", bundle=trial.bundles[0])
    assert trial.body["stage"] == "READY" and trial.body["proposal"] is None


def test_missing_review_can_arrive_later(trial):
    trial.read(500)
    b = deepcopy(trial.bundles[0])
    del b["checks"]["regime"], b["anchors"]["checks"]["regime"]
    trial.send(522, "REVIEW", bundle=b)
    assert trial.body["result"]["status"] == "WAIT"
    trial.send(523, "REVIEW", bundle=trial.bundles[0])
    assert trial.body["stage"] == "PROPOSED"
    assert trial.body["history"][-1]["body"]["role"] == "baseline"
