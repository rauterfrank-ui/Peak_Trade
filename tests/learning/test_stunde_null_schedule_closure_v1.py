"""One private case. Synthetic sources, real registration, journal, ledger and readback."""

from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
import pytest

from scripts.ops import offline_schedule_closure_v1 as closure
from scripts.ops import scheduled_learning_research_v1 as research
from tests.learning.test_ddo_o4_n_bars_productive_chain_v1 import _decision, _o4_bar
from tests.ops import test_admit_scheduled_learning_v1 as inputs
from tests.learning.test_stunde_null_schedule_execution_v1 import (
    five as five,
    approved as approved,
    case as case,
    env as env,
    day as day,
    n1_path_reservation as n1_path_reservation,
    series as series,
    inbox as inbox,
    study as study,
    custody as custody,
    auto as auto,
    measured as measured,
    source,
)

s, a = closure.s, closure.intake
slot_reader = a._slot
pytestmark = pytest.mark.usefixtures("n1_path_reservation")


def utc(t):
    return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _archive(t, k, mp):
    start = t.start
    run = t.run
    mp.setattr(inputs, "RUN", run)
    mp.setattr(inputs, "START", utc(start))
    mp.setattr(inputs, "END", utc(start + (7200 if k in (1, 4) else 3600)))
    sample = inputs.sample
    mp.setattr(inputs, "sample", lambda n: dict(sample(n), **t.contract))
    mp.setattr(inputs, "REF", f"dec-chain-000{k}")
    if k in (2, 5):
        row = inputs.paper_case(k, mp)
        item = row["episodes"][0]
        m = a.review.read_paper_episode_outcome_v1()
        m.update(
            authority="NONE",
            execution_environment="INTERNAL_SIMULATED_EXECUTION",
            archive_manifest_sha256=s.dg(["manifest", k]),
            simulated_net_pnl=2.5,
            fees=0.5,
            funding_pnl=0,
            realized_pnl=3.0,
            slippage_already_reflected_in_fill_prices=0.1,
            outcome_digest=s.dg(["paper", k]),
            episode_id="simulated-accounting:" + s.dg(k),
        )
        item.update(
            episode=m["episode_id"],
            digest=m["outcome_digest"],
            closing_decision="close",
            known_at=None,
        )
        item["review_key"] = a.review._review_key(
            run, k, item["episode"], row["metric"], row["horizon"]
        )
        row["open_successor_excluded"] = True
        t.cash[k] = m
    else:
        mp.setattr(
            inputs,
            "_decision",
            lambda **kw: _decision(**kw, record_id=inputs.REF, event_time_utc=inputs.START),
        )

        def snapshot():
            bars = []
            for n in range(2):
                bar = _o4_bar(
                    open_iso=utc(start + n * 3600),
                    close_iso=utc(start + (n + 1) * 3600),
                    close_price=110 + n,
                )
                ids = dict(
                    canonical_instrument_id=t.contract["instrument"],
                    venue_instrument_id=t.contract["native"],
                )
                bar.update(ids, session_id=run.session(k), repository_sha=run.sha)
                bar["last_observation_identity"].update(ids)
                bars.append(bar)
            return dict(o4_bars=bars)

        mp.setattr(inputs, "_snapshot", snapshot)
        row = inputs.shadow_case(k, mp)
        row["review_key"] = a.review._review_key(
            run, k, row["decision_ref"], "MARK_LOG_RETURN", "O4:2:PT1H"
        )
        receipt = a._shadow_outcome_receipt(None)
        receipt["exact_content_digest"] = s.dg(["shadow", k])
        records, decision, _ = a.shadow._original_records(None, None)
        _, _, measurement, _ = a.shadow._evaluate(
            receipt, records, trading_epoch=decision.trading_epoch
        )
        receipt["market_observation"]["measurement"] = measurement
        t.receipts[k] = receipt
        t.records[k] = a.shadow._original_records(None, None)
        t.scopes[k] = a.ranked_shadow_observation_scope_v1
    return {name: x for name, x in row.items() if name not in inputs.sample(k)}


def archives(t, monkeypatch):
    case = s.read_v1(t.jobs / "execution.json")
    t.contract = {k: case[k] for k in ("native", "instrument")}
    t.files, t.cash, t.receipts, t.records, t.scopes = {}, {}, {}, {}, {}
    for k in (1, 4, 2, 5):
        with monkeypatch.context() as mp:
            t.files[k] = _archive(t, k, mp)

    def number(path):
        return next(i for i in t.files if t.run.session(i) in Path(path).parts)

    def completed(base, run, slot, binding, *args):
        cfg = binding["config"]
        return dict(
            t.files[slot], **t.contract, initial_selection=cfg["n5_source"]["selection_digest"]
        )

    def paper(session, *args, **kw):
        return t.cash[number(session)]

    def receipt(**kw):
        return t.receipts[number(kw["outcome_receipt"])]

    def original(args):
        k = number(args.outcome_receipt_out)
        path = args.outcome_receipt_out
        if not path.exists():
            path.write_text("synthetic original")
            (path.parent / "o4").mkdir()
            (path.parent / "binding.json").write_text("synthetic")
        return t.receipts[k]

    monkeypatch.setattr(a.review, "_completed", completed)
    monkeypatch.setattr(a.review, "_paper", lambda root, cfg, r, k, status: t.files[k])
    monkeypatch.setattr(a, "_slot", slot_reader)
    monkeypatch.setattr(a, "_binding", lambda *args: (None, "a" * 64))
    monkeypatch.setattr(
        a, "capture_public_mark_window_v1", lambda **kw: dict(available_at_utc=utc(t.start + 7200))
    )
    monkeypatch.setattr(
        a, "ranked_shadow_observation_scope_v1", lambda path: t.scopes[number(path)](path)
    )
    monkeypatch.setattr(a, "_shadow_outcome_receipt", original)
    monkeypatch.setattr(
        a.shadow, "_original_records", lambda evidence, *args: t.records[number(evidence)]
    )
    monkeypatch.setattr(
        research, "_read_shadow_outcome_receipt", lambda path: t.receipts[number(path)]
    )
    for m in (a.shadow, closure):
        monkeypatch.setattr(m, "reverify_shadow_outcome_receipt_v1", receipt)
    for m in (a.paper, a.review):
        monkeypatch.setattr(m, "read_paper_episode_outcome_v1", paper)
    t.done.update(t.files)


@pytest.fixture
def ready(measured, monkeypatch):
    t = measured
    t.start = (source.NOW // 3600 + 1) * 3600
    t.run_roles = closure.RoleClosure(t.handler, t.run_roles.approval)
    assert t.step()["status"] == "WAIT_ROLES"
    archives(t, monkeypatch)
    t.clock.now = t.start + 7200 + 15
    t.private = t.vault / s.dg(s.read_v1(t.folder / "request.json"))
    return t


def test_from_public_to_closed_case(ready):
    t = ready
    result = t.step()
    assert result["status"] == "ROLES_RECEIVED"
    final = s.read_v1(t.jobs / "complete.json")
    signed = s.read_v1(t.private / "answers.json")
    assert result["complete"] == s.dg(final) and result["witness"] == s.dg(signed)
    assert result["slot"] == 5 and result["selected"] == final["returns"]["5"]["selected"]
    assert set(final["returns"]) == {"1", "4", "2", "5"} and len(signed["tasks"]) == 4
    for slot, reply in final["returns"].items():
        proof = signed["tasks"][reply["task"]]
        assert proof["slot"] == int(slot) and proof["response"] == reply["reply"]
        assert proof["source"] == reply["source"]
        assert reply["unit"] == (
            "LOG_RETURN" if slot in ("1", "4") else a.review.NET_PNL_QUOTE_CURRENCY_V1
        )
    assert len(list(t.store.rglob("admitted.json"))) == 4
    t.run_roles = replace(t.run_roles)
    t.clock.now += 1800
    assert t.step() == result and len(t.starts) == 4
    assert not list(t.store.rglob("chain.json")) and not (t.db.root / "s4-cycles").exists()


def _delivered(t):
    runner = t.run_roles
    t.run_roles = closure.execution.RoleExecution(t.handler, runner.approval)
    assert t.step()["status"] == "RESPONSES_READY"
    t.run_roles = runner


def _change(path, body):
    path.unlink()
    s.publish_v1(path, body)


@pytest.mark.parametrize(
    "reason", ["foreign", "reseal", "original", "late", "clock", "summary", "kill", "pause"]
)
def test_before_admission(ready, monkeypatch, reason):
    t = ready
    _delivered(t)
    path = t.jobs / "response-2.json"
    packet = s.read_v1(path)
    if reason == "foreign":
        _change(path, s.read_v1(t.jobs / "response-5.json"))
    if reason == "reseal":
        packet["body"]["row"]["episodes"][0]["digest"] = s.dg("invented")
        fake = s.sealed(packet["body"])
        _change(path, fake)
        summary = s.read_v1(t.jobs / "responses.json")
        summary["answers"]["2"]["response"] = fake["sha256"]
        _change(t.jobs / "responses.json", summary)
    if reason == "original":
        t.files[5]["episodes"][0]["currency"] = "EUR"
    if reason == "late":
        t.receipts[4]["market_observation"]["evaluated_at_utc"] = utc(t.start + 7801)
        t.clock.now += 1200
    if reason == "clock":
        name = t.jobs / "confirmed-observe-1.json"
        _change(name, dict(s.read_v1(name), known_ns=(t.clock.now + 1) * 10**9))
    if reason == "summary":
        name = t.jobs / "responses.json"
        _change(name, dict(s.read_v1(name), case=s.dg("other")))
    if reason == "kill":
        monkeypatch.setattr(a.host, "kill_switch_should_block_trading", lambda: True)
    if reason == "pause":
        (t.vault / "PAUSE").touch()
    with pytest.raises(
        ValueError, match="RETURN_MISMATCH|RETURN_WINDOW|RETURN_CLOCK|RETURN_SUMMARY|VETO|STOP"
    ):
        t.step()
    assert not list(t.store.rglob("admitted.json"))
    assert not (t.jobs / "complete.json").exists() and len(t.starts) == 4


@pytest.mark.parametrize("failure", ["lost", "swapped", "admission", "complete"])
def test_no_replacement_on_replay(ready, failure):
    t = ready
    before = t.step()
    name = t.private / "answers.json"
    data = s.read_v1(name)
    if failure == "lost":
        name.unlink()
    if failure == "swapped":
        x, y, *_ = data["tasks"]
        data["tasks"][x], data["tasks"][y] = data["tasks"][y], data["tasks"][x]
        _change(name, data)
    if failure == "admission":
        path = next(t.store.rglob("admitted.json"))
        _change(path, dict(s.read_v1(path), binding={}))
    if failure == "complete":
        (t.jobs / "complete.json").unlink()
    error = {
        "lost": "RETURN_WITNESS_LOST",
        "swapped": "RETURN_WITNESS_CHANGED",
        "admission": "RETURN_ADMISSION_LOST",
        "complete": "RETURN_COMPLETE_LOST",
    }[failure]
    with pytest.raises(ValueError, match=error):
        t.step()
    assert (
        len(t.starts) == 4
        and s.read_v1(t.private / "closed.json")["complete"] == before["complete"]
    )
    if failure == "lost":
        assert not name.exists()


def test_interrupt_after_two_admissions(ready, monkeypatch):
    t = ready
    original = closure.roles._save

    def pause(root, name, body, veto):
        value = original(root, name, body, veto)
        if name == "return-4.json":
            t.a.day.stop = True
        return value

    with monkeypatch.context() as mp:
        mp.setattr(closure.roles, "_save", pause)
        with pytest.raises(ValueError, match="VETO"):
            t.step()
    assert not (t.jobs / "complete.json").exists()
    early = {p: p.read_bytes() for p in t.store.rglob("admitted.json")}
    assert len(early) == 2
    t.a.day.stop = False
    t.clock.now += 90
    assert t.step()["status"] == "ROLES_RECEIVED"
    assert all(p.read_bytes() == body for p, body in early.items()) and len(t.starts) == 4


def test_veto_or_change_after_last_admission(ready, monkeypatch):
    t = ready
    original = closure.roles._save

    def swap(root, name, body, veto):
        value = original(root, name, body, veto)
        if name == "return-5.json":
            _change(t.jobs / "response-1.json", s.read_v1(t.jobs / "response-4.json"))
        return value

    monkeypatch.setattr(closure.roles, "_save", swap)
    with pytest.raises(ValueError, match="RETURN_MISMATCH"):
        t.step()
    assert len(list(t.store.rglob("admitted.json"))) == 4
    assert not (t.jobs / "complete.json").exists() and not (t.private / "closed.json").exists()


def test_missing_paper_waits(ready, monkeypatch):
    t = ready
    t.done.remove(5)
    result = t.step()
    assert result["status"] == "INCOMPLETE_EXECUTION" and set(result["answers"]) == {"1", "2", "4"}
    assert not (t.private / "answers.json").exists() and not (t.jobs / "complete.json").exists()
    t.done.add(5)
    t.clock.now += 10
    packet = t.packet()
    state = t.run_roles.drive(packet, trusted=packet["sha256"], copy_pin=t.pin, event=NeverWait())
    assert state["days"][0]["status"] == "ROLES_RECEIVED" and len(t.starts) == 4


class NeverWait:
    def clear(self):
        pass

    def wait(self, delay):
        pytest.fail("unexpected wait")


def test_fractional_journal_waits_for_next_second(ready):
    t = ready
    t.clock.now += 0.25
    state = t.step()
    assert state["status"] == "WAIT_ROLES"
    assert set(state["pending"].values()) == {"WAIT_JOURNAL"}
    assert not (t.jobs / "complete.json").exists()
    assert not list(t.store.rglob("admitted.json"))
    t.clock.now += 0.75
    assert t.step()["status"] == "ROLES_RECEIVED"
    assert len(t.starts) == 4


def test_resume_if_confirmation_interrupted(ready, monkeypatch):
    t = ready
    save = closure.roles._save

    def stop(root, name, body, veto):
        if name == "closed.json":
            raise InterruptedError
        return save(root, name, body, veto)

    with monkeypatch.context() as mp:
        mp.setattr(closure.roles, "_save", stop)
        with pytest.raises(InterruptedError):
            t.step()
    assert not (t.private / "closed.json").exists()
    original = (t.jobs / "complete.json").read_bytes()
    assert t.step()["status"] == "ROLES_RECEIVED"
    assert (t.jobs / "complete.json").read_bytes() == original
    assert len(t.starts) == 4
