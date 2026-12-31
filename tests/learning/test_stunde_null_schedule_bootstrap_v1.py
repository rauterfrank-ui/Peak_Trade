"""Simulated isolated clocks and public pages only. No registration or activation."""

from copy import deepcopy
import json

import pytest

from scripts.ops import offline_schedule_bootstrap_v1 as boot
from tests.learning import test_stunde_null_schedule_freshness_v1 as fixture
from tests.learning.test_stunde_null_schedule_observer_v1 import (
    n1_path_reservation as n1_path_reservation,
)

p, q, s, NS, MIN = boot.p, boot.q, boot.s, boot.NS, boot.MIN
pytestmark = pytest.mark.usefixtures("n1_path_reservation")
ADA, ETH = "ADA-USDT-SWAP", "ETH-USDT-SWAP"


@pytest.fixture
def lab(tmp_path, monkeypatch):
    clock = [1893456002 * NS]
    history = []
    root = tmp_path.resolve() / "first"
    policy = fixture.base.policy(clock[0])
    del policy["calibration"]
    policy["freshness"] = fixture.split_limits()

    def wake(at):
        clock[0] = at

    monkeypatch.setattr(p, "clock", lambda: clock[0])
    monkeypatch.setattr(p.trace.roles, "_clock", p.clock)
    monkeypatch.setattr(p.fresh.time, "sleep", lambda delay: wake(clock[0] + round(delay * NS)))
    original = boot._capture

    def capture(native, policy, start, stop, guard):
        history.append((native, start))
        opening = start // MIN * MIN + MIN
        fixture.base.pages(
            native, opening, monkeypatch, lambda seconds: wake(clock[0] + seconds * NS)
        )
        base = p.HTTPSConnection

        class Response(base):
            def read(self, limit):
                body = json.loads(super().read(limit))
                row = body["data"][0]
                for field in ("fundingRate", "minFundingRate", "maxFundingRate"):
                    if field in row:
                        row[field] = str(float(row[field]))
                if "fundingTime" in row:
                    if "ts" in row:
                        row["prevFundingTime"] = str((opening - 3600 * NS) // p.MS)
                    else:
                        row["fundingTime"] = str((opening - 3600 * NS) // p.MS)
                if "tickSz" in row:
                    row["minSz"] = "1"
                if "fundingTime" in row and "ts" not in row:
                    row["realizedRate"] = "0.0001"
                    row["fundingRate"] = "0.0001"
                return json.dumps(body).encode()

        monkeypatch.setattr(p, "HTTPSConnection", Response)
        return original(native, policy, start, stop, guard)

    monkeypatch.setattr(boot, "_capture", capture)

    def start(names=None, *, source=None, **change):
        if source is not None:
            policy["freshness"]["xperp_source"] = source
        args = dict(
            minimum=1,
            attempts=2,
            budget_ns=20 * NS,
            before_ns=clock[0] + 12 * 3600 * NS,
            lead_ns=40 * NS,
            floor_ns=NS,
            step_ns=NS // 10,
            guard=lambda: None,
        )
        args.update(change)
        return boot.initialize(root, [ETH, ADA] if names is None else names, policy, **args)

    return root, start, history, wake


def advance(root, state):
    return boot.advance(root, trusted=state["head"], guard=lambda: None)


def test_empty_to_verified_proposal_and_cold_read(lab, monkeypatch):
    root, start, history, wake = lab
    first = start()
    assert first["native"] == ADA and not history
    pins = []
    state = boot.provision(
        root, trusted=first["head"], guard=lambda: None, wait_until=wake, checkpoint=pins.append
    )
    assert state["status"] == "PROPOSAL_ONLY" and len(pins) == len(history) == 4
    assert [n for n, _ in history] == [ADA, ETH, ADA, ETH]
    assert history[2][1] - history[1][1] > 100 * MIN
    assert len(state["fit"]["by_native"]) == 2 and state["result"]["authority"] == "NONE"
    for native, groups in state["result"]["calibration"]["samples"].items():
        for [sample] in groups.values():
            assert sample["raw"]["previous"][1]["instId"] == native
            assert len(sample["raw"]["pages"]) == 22
    monkeypatch.setattr(boot, "_capture", lambda *a: pytest.fail("reacquired"))
    assert advance(root, state) == state
    with pytest.raises(ValueError, match="BOOT_PIN"):
        advance(root, first)
    with pytest.raises(ValueError, match="BOOT_ROOT"):
        start()


def test_training_does_not_cross_freeze(lab):
    root, start, history, wake = lab
    first = advance(root, start([ADA]))
    assert first["status"] == "control" and first["wake_ns"] > p.clock() + 100 * MIN
    wake(first["wake_ns"] - 1)
    assert advance(root, first) == first and len(history) == 1
    wake(first["wake_ns"])
    last = advance(root, first)
    assert last["status"] == "PROPOSAL_ONLY"
    proof = last["result"]
    report = deepcopy(proof["calibration"])
    report["samples"][ADA]["control"][0]["raw"]["previous"] = None
    policy = deepcopy(proof["preparation"])
    policy["calibration"]["source"] = s.dg(report)
    with pytest.raises(ValueError, match="SEED_LINK"):
        q._calibration(dict(preparation=policy), report, proof["options"], p.clock())


def test_retry_budget_and_other_contract(lab, monkeypatch):
    root, start, history, wake = lab
    fn = boot._capture

    def fail(native, *args):
        if native == ADA:
            raise TimeoutError
        return fn(native, *args)

    monkeypatch.setattr(boot, "_capture", fail)
    state = boot.provision(
        root,
        trusted=start()["head"],
        guard=lambda: None,
        wait_until=wake,
        checkpoint=lambda x: None,
    )
    assert len(state["failures"]) == 2 and state["status"] == "BLOCKED" and state["result"] is None
    assert [n for n, _ in history] == [ETH]


def test_interrupted_claim_cannot_be_replaced(lab, monkeypatch):
    root, start, history, wake = lab
    state = start()

    def interrupt(*args):
        raise RuntimeError("interruption")

    monkeypatch.setattr(boot, "_capture", interrupt)
    with pytest.raises(RuntimeError):
        advance(root, state)
    with pytest.raises(ValueError, match="BOOT_INTERRUPTED"):
        advance(root, state)
    assert not history


@pytest.mark.parametrize("names", [[], [ADA, ADA], ["ADA-USD"], ["ABC-USD_UM_XPERP-311331"]])
def test_bad_universe(lab, names):
    root, start, history, wake = lab
    with pytest.raises(ValueError):
        start(names)
    assert not history and not root.exists()


def test_control_failure_never_fitted_away(lab, monkeypatch):
    root, start, history, wake = lab
    state = advance(root, start([ETH]))
    wake(state["wake_ns"])

    def timeout(*args):
        raise TimeoutError

    monkeypatch.setattr(boot, "_capture", timeout)
    final = advance(root, state)
    assert final["status"] == "BLOCKED" and final["fit"] == state["fit"]
    assert advance(root, final) == final


def test_veto_and_expiry(lab):
    root, start, history, wake = lab
    state = start()

    def veto():
        raise RuntimeError("stopped")

    with pytest.raises(RuntimeError, match="stopped"):
        boot.advance(root, trusted=state["head"], guard=veto)
    wake(p.clock() + 13 * 3600 * NS)
    assert advance(root, state)["status"] == "EXPIRED" and not history


def test_young_listing_waits_for_a_full_lookback(lab, monkeypatch):
    root, start, history, wake = lab
    issued = p.clock()
    state = start([ETH])
    original = p._page

    def young(req, sent, until):
        page = original(req, sent, until)
        if req[0] == "venue":
            body = json.loads(page["body"])
            body["data"][0]["listTime"] = str((issued - NS) // p.MS)
            page["body"] = json.dumps(body)
        return page

    monkeypatch.setattr(p, "_page", young)
    state = advance(root, state)
    assert state["wake_ns"] == issued // MIN * MIN + 101 * MIN
    assert not state["failures"] and state["fit"] is None
    wake(state["wake_ns"] - 1)
    assert advance(root, state) == state
    wake(state["wake_ns"])
    state = advance(root, state)
    assert state["status"] == "control" and len(history) == 2


def test_separate_intervals_and_no_backdating(lab, monkeypatch):
    root, start, history, wake = lab
    original = q.propose_gaps

    def delayed(*args, **kwargs):
        result = original(*args, **kwargs)
        wake(p.clock() + NS)
        return result

    monkeypatch.setattr(q, "propose_gaps", delayed)
    state = advance(root, start([ADA], minimum=2))
    wake(state["wake_ns"])
    state = advance(root, state)
    row = s.read_v1(root / "1/receipt.json")["row"]
    assert row["finished_ns"] + NS == state["fit"]["frozen_ns"]
    assert history[1][1] // MIN * MIN - 100 * MIN > history[0][1]
    result = boot.provision(
        root, trusted=state["head"], guard=lambda: None, wait_until=wake, checkpoint=lambda _: None
    )
    assert result["status"] == "PROPOSAL_ONLY" and len(history) == 4


def test_veto_during_read_is_not_a_source_failure(lab, monkeypatch):
    root, start, history, wake = lab
    state = start()
    armed = False

    def veto():
        if armed:
            raise TimeoutError

    def read(native, policy, start, stop, guard):
        nonlocal armed
        armed = True
        guard()

    monkeypatch.setattr(boot, "_capture", read)
    with pytest.raises(RuntimeError, match="BOOT_VETO"):
        boot.advance(root, trusted=state["head"], guard=veto)
    with pytest.raises(ValueError, match="BOOT_INTERRUPTED"):
        advance(root, state)


@pytest.mark.parametrize(
    "bad", ["prior", "source", "deadline", "identity", "mark", "terms", "funding", "wrong_control"]
)
def test_cold_originals_must_agree(lab, bad):
    root, start, _, wake = lab
    state = advance(root, start([ADA]))
    wake(state["wake_ns"])
    result = advance(root, state)["result"]
    report = result["calibration"]
    [point] = report["samples"][ADA]["control"]
    seed, raw = point["seed"], point["raw"]
    if bad == "prior":
        raw["previous"][0] += 1
    if bad == "source":
        seed["current"]["request"]["host"] = "other"
    if bad == "deadline":
        seed["stop_ns"] = point["known_ns"] - 1
    if bad == "identity":
        seed["venue"]["query"]["instId"] = ETH
    if bad == "mark":
        page = raw["pages"][-1]
        body = json.loads(page["body"])
        body["data"][0]["ts"] = str((page["received"] - 7 * NS) // p.MS)
        page["body"] = json.dumps(body)
    if bad == "terms":
        seed["venue"]["body"] = seed["venue"]["body"].replace('"minSz": "1"', '"minSz": "5"')
    if bad == "funding":
        body = json.loads(raw["pages"][4]["body"])
        body["data"][0]["nextFundingTime"] = str(int(body["data"][0]["nextFundingTime"]) + 1000)
        raw["pages"][4]["body"] = json.dumps(body)
    if bad == "wrong_control":
        report["samples"][ADA]["control"] = report["samples"][ADA]["train"]
    result["preparation"]["calibration"]["source"] = s.dg(report)
    with pytest.raises(ValueError):
        q._calibration(result, report, result["options"], p.clock())


def test_study_selects_all_options_and_preserves_input(lab):
    root, _, history, wake = lab
    design = fixture.base.policy(p.clock())
    del design["calibration"]
    design["freshness"] = fixture.split_limits()
    date = p.clock() + 24 * 3600 * NS
    window = dict(start=q.ctx._iso(date), end=q.ctx._iso(date + 24 * 3600 * NS))
    options = {ETH: {}, ADA: {}}
    draft = dict(
        windows={"day": window},
        preparation=design,
        journal=dict(lead_ns=40 * NS, funding={"day": dict.fromkeys(options)}),
        qualification=dict(days={"day": options}),
    )
    original = deepcopy(draft)
    pins = []

    def run(pin):
        return boot.provision_study(
            root,
            draft,
            trusted=pin,
            guard=lambda: None,
            wait_until=wake,
            checkpoint=pins.append,
            constraints=dict(
                minimum=1,
                attempts=2,
                budget_ns=20 * NS,
                before_ns=date - 2 * MIN,
                floor_ns=NS,
                step_ns=NS // 10,
            ),
        )

    receipt = run(None)
    fit = receipt["study"]["preparation"]["freshness"]["gap_fit"]
    assert receipt["result"]["calibration"]["gap_fit"] == fit
    assert receipt["authority"] == "NONE" and set(fit["by_native"]) == set(options)
    assert original == draft and len(pins) == 9
    assert fit["windows"]["count"] == 2
    assert run(pins[-1]) == receipt
    draft["preparation"]["spacing_ns"] += 1
    with pytest.raises(ValueError, match="BOOT_DRAFT"):
        run(pins[-1])
    assert len(history) == 8


def test_original_chain_requires_independent_head(lab, monkeypatch):
    from types import SimpleNamespace

    root, start, history, wake = lab
    with pytest.raises(ValueError, match="BOOT_WINDOWS"):
        start([ADA], source=p.fresh.BOOK_FIRST)
    first = start([ADA], minimum=2, source=p.fresh.BOOK_FIRST)
    pins = []
    state = boot.provision(
        root, trusted=first["head"], guard=lambda: None, wait_until=wake, checkpoint=pins.append
    )
    assert state["status"] == "PROPOSAL_ONLY" and len(history) == 4
    ref = state["archive"]
    assert ref == dict(root=str(root), head=pins[-1])
    data = state["result"]
    body = dict(archive=ref, calibration=data["calibration"], universe=[ADA], release={})
    policy = data["preparation"]
    monkeypatch.setattr(boot, "_capture", lambda *a: pytest.fail("reacquired"))
    addresses = q.anchors(dict(open_ns=1, revision="offline"), body)
    keeper = SimpleNamespace(lookup=addresses.get)
    q._archive(body, policy, keeper)
    with pytest.raises(ValueError, match="QUAL_ARCHIVE"):
        q._archive(dict(body, archive=dict(ref, head=pins[0])), policy, keeper)
    with pytest.raises(ValueError, match="QUAL_CHAIN"):
        q._archive(dict(body, calibration=dict(body["calibration"], minimum=1)), policy, keeper)
    with pytest.raises(ValueError, match="QUAL_CHAIN"):
        q._archive(body, dict(policy, spacing_ns=1), keeper)
    (root / "1" / "receipt.json").unlink()
    with pytest.raises((ValueError, FileNotFoundError)):
        q._archive(body, policy, keeper)
