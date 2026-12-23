"""Paper source chain using real temporary archives, without venue or service access."""

import json
from fractions import Fraction
from copy import deepcopy
from time import perf_counter
from types import SimpleNamespace

import pytest

from tests.ops import test_double_play_study_delivery_v3 as delivery
from tests.ops.test_double_play_study_delivery_v3 import (  # noqa: F401
    approved,
    env,
    job,
    local,
    matching_contract_grid,
    policy,
    poll,
    queued_job,
)

paper = delivery.paper
sources = paper.sources
pytestmark = pytest.mark.usefixtures("n1_path_reservation", "matching_contract_grid")


def test_settlement_uses_booking_poll_even_when_next_get_changed(poll, local):
    x, folder, _, market, _ = poll
    due = market.funding_time_unix
    ref = delivery.originals.market.observe(x, folder.name, market, None)
    for step in (4, 37, 570):
        market, ref = delivery.next_poll(local, x, step, market, ref)
    snap = sources.capture(x.parent, ref)
    t = market.observed_unix
    model = dict(known=t, at=t + 1, expires=t + 1, guards={})
    event = paper.point(snap, ref, "HOLD", "w", None, model, due)
    delivery.booking(x, ref, event, snap)
    row = json.loads(next((x / "funding").glob("*.json")).read_bytes())
    result = paper._path(x.parent, ref)
    result.write_bytes(delivery.v.encode(dict(status="FUNDING_BOOKED", lane_id="LANE_5", **row)))
    observer = SimpleNamespace(
        directory=SimpleNamespace(receiver=x.parent), last=(ref, snap), pending=None
    )
    paper.PaperSession._after(observer, result)
    paper.PaperSession._after(observer, result)
    later, other = delivery.next_poll(local, x, 571, market, ref)
    new = sources.capture(x.parent, other)
    assert new["hashes"]["funding"] != snap["hashes"]["funding"]
    pay = dict(event["funding"], known=later.observed_unix)
    assert paper._funding(x.parent, other, pay, Fraction(-1), snap["spec"]) == delivery.digest(row)
    for key in ("funding", "funding-history", "mark-candles"):
        file = result.parent / (key + ".json")
        old = file.read_bytes()
        file.write_bytes(old + b" ")
        with pytest.raises(ValueError):
            paper._funding(x.parent, other, pay, Fraction(-1), snap["spec"])
        file.write_bytes(old)


def training_inputs(spec, fee, net=-2, *, size=-1):
    from tests.ops import test_double_play_forecast_loop_v1 as history

    p, s, t = history.sample(10, net, size=size)
    p.update(
        instrument=spec["symbol"],
        session="scheduled-80-s2",
        unit=spec["contract_size"],
        mark="10",
        currency=spec["quote_currency"],
        fee_rate=fee,
    )
    s.update(mark="10")
    return [dict(packets=[p], sources=[s], targets=[t], group=delivery.digest("training"))]


class Autonomous(delivery.Delivery):
    def configure_originals(self, spec):
        frames = delivery.originals.frames
        self.rule["max_exits"] = 2
        # The short V3 fixture has only four seconds of training. Allocate
        # an earlier complete 60-second label, before synthetic development.
        dev = self.p["development"]["body"]
        dev["spec"].update(trained_ns=75 * delivery.NS, registered_ns=76 * delivery.NS)
        dev["spec"]["windows"]["1"]["start_ns"] = 80 * delivery.NS
        self.p["development"] = delivery.sealed(dev)
        self.p["train"]["end_ns"] = 76 * delivery.NS
        eps = training_inputs(
            spec, self.profile["fee_rate"], size=1 if self.case == "missing_history" else -1
        )
        packet = frames.prepare(self.p, eps, spec, self.prior, delay_ms=1500)
        self.p["originals"].update(
            schema=frames.VERSION, paper=packet, packet_bytes=256000, captures=14, events=7
        )
        if self.case == "dense":
            self.p["originals"].update(events=16, captures=23)

    def observe_frame(self, local, x, folder, market, monkeypatch, bridge, writer):
        frames = delivery.originals.frames
        ctl = delivery.ctl
        now = [(delivery.T5 + int(self.via_host)) * delivery.NS]
        for mod in (ctl.study, ctl.study.lock, ctl.study.shadow, ctl.registration):
            monkeypatch.setattr(mod, "time_ns", lambda: now[0])
        # Match the injected wall clock used by independent worker processes.
        for module in (paper, delivery.signed.peer, delivery.pruefung):
            if hasattr(module, "monotonic"):
                monkeypatch.setattr(module, "monotonic", lambda: now[0] / delivery.NS)
        bridge.timeout = 15
        request = bridge.request
        messages = []
        losses = []
        latency = []

        def deliver(kind, head, value):
            address = request(kind, head, value)
            messages.append(kind)
            self.head = head
            if kind in ("frame", "producer"):
                if self.case not in ("regular", "funding_exit"):
                    assert self.produce() == "PUBLISHED"
                    if self.case == "compact":
                        self.check_answer(bridge, kind, head, value, address)
                if self.case == "timeout" and kind == "frame":
                    now[0] += 2 * delivery.NS
                if kind == "frame" and value["kind"] == "EXIT" and value["decision"] == "EXIT":
                    self.check_frame(obs, head, x, losses)

            else:
                if kind == "VERIFY" and obs.ack["step"] == "REVIEW":
                    if self.case == "compact":
                        assert self.review() == "WAIT_PHASE"
                    if self.via_host:
                        self.measure_phase(head)
                    else:
                        self.issue(
                            "phases",
                            head,
                            dict(
                                head=head,
                                study=self.key,
                                reviewer=self.p["reviewer"],
                                rule=self.p["rule"],
                                regime="early",
                                window=obs.ack["task"]["window"],
                                at_ns=now[0],
                                phase=delivery.digest("market"),
                                dependence_basis=delivery.digest("groups"),
                                stationarity_basis=delivery.digest("test"),
                                stationarity="PASS",
                                independent="PASS",
                                risk="PASS",
                            ),
                        )
                if self.case not in ("regular", "funding_exit"):
                    self.review(single_audit=self.case == "compact")
                if self.case == "late_end" and kind == "VERIFY" and obs.ack["step"] == "REVIEW":
                    # The receipt is already signed. Exactly at the cutoff it
                    # must not turn into a successful journal transition.
                    now[0] = obs.ack["task"]["end_ns"]
                if self.case == "compact" and kind == "VERIFY":
                    closing = obs.ack["step"] == "REVIEW"
                    if closing or len(obs.ack["context"]["prefix"]) == 1:
                        group = "reviews" if closing else "witnesses"
                        key = obs.ack["context"]["report"]["sha256"] if closing else head
                        path = self.d.owner / group / (key + ".json")
                        signed = path.read_bytes()
                        assert self.review(single_audit=True) == self.d.get(group, key)
                        path.unlink()
                        # A retained copy cannot excuse loss of a source.
                        book = folder / "book.json"
                        original = book.read_bytes()
                        book.write_bytes(original + b" ")
                        with pytest.raises(ValueError):
                            self.review()
                        assert not path.exists()
                        book.write_bytes(original)
                        self.review(single_audit=True)
                        assert path.read_bytes() == signed
            if kind == "VERIFY" and not self.regular_writer:
                latency.append(round(perf_counter() - start, 3))
            return address

        bridge.request = deliver
        obs = (
            self.observer
            if self.via_host
            else paper.PaperSession(
                self.root, self.head, self.key, self.d, bridge.frame, bridge.exchange()
            )
        )
        frames.load(self.d, self.p, self.ack["task"], self.ack["context"], create=True)
        self.check_model()
        if self.regular_writer:
            return self.exercise_writer(local, x, monkeypatch, obs, messages, now)
        if self.case == "interrupted":
            advance = obs._advance

            def recover():
                before = obs.ack
                count = len(before["context"].get("prefix", []))
                if before["step"] == "REVIEW":
                    expected = "REGISTER"
                elif count == 5:
                    expected = "REVIEW"
                elif count in (0, 1):
                    expected = "PAPER_EVENT"
                else:
                    return advance()
                self.head, self.ack = obs.head, before
                delivery.workers.crash_commit(self, expected)
                obs.head, obs.ack = self.head, self.ack

            obs._advance = recover
        if self.case == "late_start":
            # The plan was valid. A delayed starter leaves only the signed
            # second, less than the actual two-second exchange budget.
            obs.transport.timeout = 2
            start = delivery.T5 + 239
            now[0] = start * delivery.NS
            (x / "window.json").write_bytes(
                delivery.v.encode(dict(started_at=start, duration_seconds=7200))
            )
        obs.begin(x, self.cfg["revision"], self.symbol)
        if self.case == "late_start":
            assert obs.failure and not obs.done and not messages
            with ctl.store.reader(self.root) as db:
                state = ctl.store.latest(db, self.key)
                assert state["step"] == "STOP"
                assert state["diagnosis"]["code"] == "PAPER5_STUDY_FINISH_RESERVE"
            return
        assert not obs.failure, obs.diagnosis
        ref = delivery.originals.market.observe(x, folder.name, market, None)
        due = market.funding_time_unix
        end = delivery.T5 + delivery.PAPER_SECONDS
        seq = [
            (2, "OPEN", "1"),
            (4, "EXIT", "-1"),
            (37, "HOLD", None),
            (570, "FUNDING", None),
            (571, "HOLD", None),
            (2370, "HOLD", None),
            (3599, "END", None),
        ]
        if self.case == "dense":
            seq[3:3] = [(40 + 2 * i, "HOLD", None) for i in range(10)]
            for name in ("incomplete", "blocked"):
                failed = x / "public" / delivery.digest(name)[:32]
                failed.mkdir()
                (failed / (name + ".json")).write_bytes(b"{}")
        if self.case == "compact":
            seq.insert(-1, (2401, "EXIT", "1"))
        for step, kind, target in seq:
            if step != 2:
                market, ref = delivery.next_poll(local, x, step, market, ref)
            now[0] = paper.ns(market.observed_unix)
            obs.market(ref["capture"], market)
            assert not obs.failure, obs.diagnosis
            snap = sources.capture(x.parent, ref)
            path = paper._path(x.parent, ref)
            decision = f"HOLD-{step}" if kind == "HOLD" else kind
            start = perf_counter()
            if step == 2401:
                decision = "next_exit"
            old = obs.head
            if kind in ("OPEN", "EXIT"):
                frames.intent(x, ref, kind, decision, target)
                assert not path.exists()
                obs.before(kind, decision, target)
                if self.case == "missing_history" and kind == "EXIT":
                    assert obs.failure and not path.exists()
                    assert obs.diagnosis["code"] == "PAPER5_STUDY_NO_SIDE_HISTORY"
                    assert messages == ["frame", "producer", "RECEIVE", "VERIFY"]
                    current = ctl.current(
                        self.root,
                        program=delivery.sealed(self.p),
                        trusted=self.key,
                        directory=self.d,
                    )
                    assert current["step"] == "STOP" and current["diagnosis"] == dict(
                        obs.diagnosis, parent=old
                    )
                    assert (
                        delivery.originals.row_for(
                            self.d, self.key, old, "frame", self.p, optional=True
                        )
                        is None
                    )
                    return
                assert not obs.failure, obs.diagnosis
                point, witness = obs.pending
                assert witness["head"] == obs.head and point["decision"] == decision
                if step == 2401:
                    assert point["forecast"] is None and set(point["guards"]) == {"baseline"}
                    assert decision in obs.ack["context"]["continuations"]
                elif kind == "EXIT":
                    assert point["forecast"]["expected_net_quote"] == "-0.0068200"
                    assert obs.ack["context"]["captures"][decision]["body"]["choices"] == dict(
                        baseline="TURN", candidate="CLOSE"
                    )
                if step == 2401:
                    next_reversal(x, ref, point, snap)
                else:
                    delivery.booking(x, ref, point, snap)
            elif step in (570, 2370):
                t = market.observed_unix
                event = paper.point(
                    snap,
                    ref,
                    "HOLD",
                    decision,
                    None,
                    dict(known=t, at=t + 1, expires=t + 1, guards={}),
                    due,
                )
                delivery.booking(x, ref, event, snap)
                due = event["funding"]["next"]
                payment = (
                    x / "funding" / (str(paper.ns(event["funding"]["event"]) // 10**6) + ".json")
                )
                row = json.loads(payment.read_bytes())
                path.write_bytes(
                    delivery.v.encode(dict(status="FUNDING_BOOKED", lane_id="LANE_5", **row))
                )
                obs.after(path)
                assert not obs.failure and obs.head == old, obs.diagnosis
                if step == 570:
                    continue
                market, ref = delivery.next_poll(local, x, step + 1, market, ref)
                now[0] = paper.ns(market.observed_unix)
                obs.market(ref["capture"], market)
                path = paper._path(x.parent, ref)
                snap = sources.capture(x.parent, ref)
            if kind in ("HOLD", "END"):
                delivery.booking(x, ref, dict(kind="HOLD", decision=decision, funding=None), snap)
            obs.after(path)
            assert not obs.failure, obs.diagnosis
            if kind == "END":
                assert old == obs.head
                now[0] = (end + 1) * delivery.NS
                if self.case == "late_end":
                    now[0] = obs.ack["task"]["end_ns"] - 2 * delivery.NS
                with monkeypatch.context() as idle:
                    idle.setattr(
                        ctl.store, "_load", lambda: [2.0 if self.case == "pressure" else 0.1] * 3
                    )
                    idle.setattr(ctl.store, "_memory_pressure", lambda: "NORMAL")
                    obs.finish()
                if self.case == "late_end":
                    assert obs.failure and not obs.done
                    assert (
                        obs.diagnosis["code"] == "PEER_TIMEOUT" and obs.diagnosis["phase"] == "END"
                    )
                    with ctl.store.reader(self.root) as db:
                        state = ctl.store.latest(db, self.key)
                        assert state["step"] == "STOP"
                        assert state["diagnosis"] == dict(obs.diagnosis, parent=obs.head)
                        obs.finish()
                        assert ctl.store.latest(db, self.key)["head"] == state["head"]
                    return
            assert not obs.failure and obs.head != old, obs.diagnosis
            self.head, self.ack = obs.head, obs.ack
        assert obs.done and obs.ack["step"] == "REGISTER"
        assert messages == ["frame", "producer", "RECEIVE", "VERIFY"] * len(
            [v for v in seq if v[1] != "FUNDING"]
        )
        print("V4", self.case, "elapsed seconds to witness (includes fault probes)", latency)
        delivery.cold_block(self, x, folder, writer, extra=10 if self.case == "dense" else 0)
        if self.case == "dense":
            budget = self.p["originals"]
            assert len(latency) == budget["events"]
            count = 1 + len(list((x / "public").iterdir()))
            assert count <= budget["captures"]
            for i in range(count, budget["captures"]):
                (x / "public" / delivery.digest(["partial", i])[:32]).mkdir()
            delivery.originals.check_capacity(x, self.p)
            (x / "public" / delivery.digest("over-limit")[:32]).mkdir()
            with pytest.raises(ValueError, match="CAPTURES"):
                delivery.originals.check_capacity(x, self.p)
        if self.case == "compact":
            # Force the exact race between selecting an already answered
            # request and reopening the committed state. Never sign it again.
            first = next((self.d.owner / "frames").glob("*.json"))
            old = self.d.get("frames", first.stem)["request"]["head"]
            peer = delivery.signed.peer

            def reject(*args):
                pytest.fail("stale request reached a signer or source")

            with monkeypatch.context() as patch:
                heads = iter((old, self.head))
                patch.setattr(bridge, "head", lambda: next(heads))
                assert bridge.supply_once(reject, reject) == "WAIT"
                patch.setattr(bridge, "head", lambda: old)
                with pytest.raises(ValueError, match="PEER_HEAD"):
                    bridge.supply_once(reject, reject)
                assert bridge.review_once(reject) == "WAIT"
                with pytest.raises(ValueError, match="PEER_HEAD"):
                    peer.process(
                        self.root,
                        directory=self.d,
                        trusted=self.key,
                        expected=old,
                        kind="RECEIVE",
                        sign_reviewer=reject,
                    )
            losses.extend(
                [
                    frames._load_path(x, self.key),
                    path.with_name("terminal-wait.json"),
                    *sorted(x.glob("study-settlement-*.json")),
                ]
            )
            assert len(losses) == 7
            with ctl.store.reader(self.root) as db:
                from unittest.mock import patch

                # Seven frames share one sealed program. A new audit must reopen it.
                with patch.object(frames, "policy", wraps=frames.policy) as policy:
                    original = delivery.originals.audit(db, self.p, self.d)
                    assert policy.call_count == 1
                    assert delivery.originals.audit(db, self.p, self.d) == original
                    assert policy.call_count == 2

                rows = ctl.store.journal_rows

                def changed(db, key):
                    yield from rows(db, key)
                    self.p["originals"]["finish_ns"] += 1

                with monkeypatch.context() as delta:
                    delta.setattr(ctl.store, "journal_rows", changed)
                    delta.setitem(
                        self.p["originals"], "finish_ns", self.p["originals"]["finish_ns"]
                    )
                    with pytest.raises(ValueError, match="STUDY_ORIGINAL_PROGRAM"):
                        delivery.originals.audit(db, self.p, self.d)
                assert delivery.originals.audit(db, self.p, self.d) == original
                # Even a warm, identical manifest is insufficient if one
                # underlying ledger changed without a size or mtime change.
                import os

                ledger = writer.evidence_root / "bridge_cycle_ledger.jsonl"
                data = ledger.read_bytes()
                info = ledger.stat()
                ledger.write_bytes(b"!" + data[1:])
                os.utime(ledger, ns=(info.st_atime_ns, info.st_mtime_ns))
                with pytest.raises(ValueError):
                    delivery.originals.audit(db, self.p, self.d)
                ledger.write_bytes(data)
                assert delivery.originals.audit(db, self.p, self.d) == original
                for file in losses:
                    saved = file.read_bytes()
                    file.unlink()
                    with pytest.raises((ValueError, FileNotFoundError)):
                        delivery.originals.audit(db, self.p, self.d)
                    assert not file.exists()
                    file.write_bytes(saved)
                assert delivery.originals.audit(db, self.p, self.d) == original

    def check_answer(self, bridge, kind, head, value, address):
        ack = bridge.c.snapshot()
        assert ack["head"] == head
        assert self.d.get("inbox", head, optional=True) is None
        file = bridge.folder / kind / (address + ".json")
        deadline = file.stat().st_mtime_ns + int(bridge.timeout * delivery.NS)
        if kind == "frame":
            folder, key, tag = self.d.owner / "frames", delivery.digest(value), "FRAME"
        else:
            folder, key, tag = bridge.folder / "signatures", address, "SIGNATURE"
        reply = folder / (key + ".json")
        assert reply.is_file()
        assert not bridge.overdue(ack, deadline)
        assert bridge.overdue(ack, deadline + 1) == {"STUDY_" + tag + "_NOT_CONSUMED"}
        saved = reply.rename(reply.with_suffix(".offline"))
        assert "STUDY_" + tag + "_MISSING" in bridge.overdue(ack, deadline + 1)
        reply.write_bytes(b"{}")
        assert "STUDY_" + kind.upper() + "_UNVERIFIED" in bridge.overdue(ack, deadline + 1)
        saved.replace(reply)

    def check_model(self):
        frames = delivery.originals.frames
        ctl = delivery.ctl
        p = self.p
        rule = self.d.get("rules", p["rule"])["body"]
        frames.validate(p, rule)
        b = frames.policy(p)
        for key, bad in [
            ("schema", "SHADOW"),
            ("unit", "1"),
            ("currency", "USD"),
            ("regimes", []),
            ("revision", delivery.digest("other")),
            ("model", p["request"]["model"]),
            ("streams", {}),
            ("horizon", 11),
            ("window", p["request"]["contract"]),
        ]:
            changed = delivery.sealed(dict(b, **{key: bad}))
            with pytest.raises(ValueError, match="PAPER5_STUDY_MODEL"):
                frames.validate(dict(p, originals=dict(p["originals"], paper=changed)), rule)
        for fault in ("session", "held_out", "unit", "future", "group", "prior", "embargo"):
            copy = deepcopy(p)
            batch = frames.policy(copy)
            packet = batch["episodes"][0]["packets"][0]
            if fault == "session":
                packet["session"] = "scheduled-102-s2"
            if fault == "held_out":
                packet["session"] = "scheduled-49845966406-s2"
            if fault == "unit":
                packet["unit"] = "11"
            if fault == "future":
                batch["episodes"][0]["targets"][0]["fill"] = 75
            if fault == "group":
                batch["episodes"][0]["group"] = p["validation"]["groups"][0]
            if fault == "prior":
                batch["prior"]["body"]["session"] = "wrong"
            if fault == "embargo":
                copy["request"]["embargo_ns"] = 4 * delivery.NS
            with pytest.raises(ValueError):
                frames.prepare(copy, batch["episodes"], b["spec"], batch["prior"], delay_ms=1500)
        legacy = deepcopy(p)
        legacy["originals"].pop("paper")
        legacy["originals"].pop("timing", None)
        legacy["originals"].pop("measurement", None)
        legacy["originals"]["schema"] = delivery.v.VERSION
        ctl.originals.successor(legacy, p)
        with pytest.raises(ValueError, match="DOWNGRADE"):
            ctl.originals.successor(p, legacy)

    def check_frame(self, obs, head, x, losses):
        frames = delivery.originals.frames
        row = delivery.originals.row_for(self.d, self.key, head, "frame", self.p)
        task, ctx = obs.ack["task"], obs.ack["context"]
        ref = row["data"]["ref"]
        losses.extend([frames._event_path(x, self.key, head), frames._intent_path(x.parent, ref)])
        m = row["data"]["model"]
        req = dict(
            study=self.key,
            head=head,
            ref=ref,
            selection=ctx["selection"]["sha256"],
            kind=m["kind"],
            decision=m["decision"],
            target=m["target"],
        )
        losses.append(self.d.owner / "frames" / (delivery.digest(req) + ".json"))
        assert self.produce() == "WAIT"
        for field in ("guard", "target", "load", "regime", "amount", "time", "receipt"):
            r = deepcopy(row)
            m = r["data"]["model"]
            if field == "guard":
                m["guards"]["candidate"]["source"] = delivery.digest("invented")
            if field == "target":
                m["target"] = "-2"
            if field == "load":
                m["parents"]["load"]["body"]["loaded_ns"] += 1
            if field == "amount":
                m["forecast"]["expected_net_quote"] = "-1"
                with pytest.raises(ValueError, match="STUDY_FRAME_CONTENT"):
                    self.produce(frame=r["data"])
            if field == "time":
                m["at"] += 0.1
            if field == "regime":
                r["proof"]["basis"] = delivery.digest("other")
            if field == "receipt":
                r["data"]["ref"]["capture"] = "0"
            with pytest.raises(ValueError, match="FRAME_REPLAY"):
                frames.compare(self.d, self.p, task, ctx, r)
        assert frames.compare(self.d, self.p, task, ctx, row) == row["proof"]
        with pytest.raises(ValueError, match="CONFLICT"):
            frames.intent(x, ref, "EXIT", "other", "-1")


def next_reversal(x, ref, point, snap):
    put = delivery.signed.study.put
    plan = dict(source_hashes=snap["hashes"], decision_id=point["decision"])
    fill = dict(
        instrument_id=snap["spec"]["symbol"],
        quantity="2",
        mark_price=point["mark"],
        fill_price="0.03411",
        notional="0.6822",
        fee="0.00034110",
        slippage_cost=".0002",
        side="BUY",
        event_time_unix=point["known"] + 0.1,
    )
    result = dict(
        plan,
        fill=fill,
        accounting_output_digest=delivery.digest(fill),
        status="NET_REVERSAL_BOOKED",
        lane_id="LANE_5",
        authority="NONE",
        orders_sent=0,
        permits_created=0,
        previous_episode_id="second",
        current_contracts="-1",
        target_contracts="1",
    )
    put(x / "reversals" / "second.json", dict(result, plan=plan))
    put(paper._path(x.parent, ref), result)


@pytest.mark.parametrize(
    "storage",
    [
        "compact",
        "pressure",
        "missing_history",
        "dense",
        "interrupted",
        "late_end",
        "late_start",
        "receiver_boundary",
        "receiver_sleep",
    ],
)
def test_autonomous_paper_delivery(tmp_path, monkeypatch, poll, local, storage):
    delivery.run_delivery(tmp_path, monkeypatch, poll, local, storage, Autonomous)


def test_real_paper_writer_calls_before_first_booking(local, monkeypatch):
    """Same historical, synthetic replay as the owner control. No entry overrides in the study."""
    from scripts.ops import run_zkp_lane1_paper_v1 as driver

    class Recorder:
        def begin(self, root, revision, instrument):
            self.root = root
            self.intents = []
            self.results = []

        def market(self, cid, market):
            self.market_id = cid

        def before(self, kind, decision, target):
            folder = sources._paths(self.root.parent, self.root.name, self.market_id)[1]
            record = json.loads((folder / "pre-fill.json").read_bytes())
            assert record["ref"]["session"] == self.root.name
            assert record["ref"]["capture"] == self.market_id
            assert record["decision"] == decision and record["target"] == target
            assert record["kind"] == kind == "OPEN" and record["authority"] == "NONE"
            assert not (self.root / "opening-fill.json").exists()
            self.intents.append(record)

        def after(self, path):
            self.results.append(json.loads(path.read_bytes()))

        def finish(self):
            self.done = True

        def archive_error(self):
            pytest.fail("unexpected archive error")

    # Offline protocol labels exactly as for the original-archive fixture.
    from dataclasses import replace

    owner = delivery.owner
    observations = owner.markets._observations

    def packets(*args, **kwargs):
        receipts, policy, now = observations(*args, **kwargs)
        receipts = dict(receipts, ticker=owner.change(receipts["ticker"], last="0.03411"))
        return (
            {k: replace(v, data_safety_source_kind="real") for k, v in receipts.items()},
            policy,
            now,
        )

    monkeypatch.setattr(owner.markets, "_observations", packets)
    watch = Recorder()
    with driver.observe_paper5(watch):
        delivery.owner.test_actual_session_and_learning_boundary(local, monkeypatch, False)
    assert watch.done and len(watch.intents) == 1
    entry = watch.intents[0]
    fill = watch.results[-1]
    assert fill["status"] == "FIRST_FILL_BOOKED" and fill["decision_id"] == entry["decision"]
    assert abs(Fraction(entry["target"])) == Fraction(fill["fill"]["quantity"])
    assert fill["permits_created"] == fill["orders_sent"] == 0
    assert fill["fill"] == json.loads((watch.root / "opening-fill.json").read_bytes())["fill"]
    ref = entry["ref"]
    snap = sources.capture(watch.root.parent, ref)
    t = snap["observed"]
    event = paper.point(
        snap,
        ref,
        "OPEN",
        entry["decision"],
        entry["target"],
        dict(known=t, at=t + 1, expires=t + 1, guards={}),
        t + 60,
    )
    print("REPLAY_RECEIPT", entry["decision"], entry["target"], t, fill["fill"]["event_time_unix"])
    assert paper._booking(watch.root.parent, ref, event, dict(at_ns=paper.ns(t)), Fraction(0))
    assert len(list(watch.root.rglob("pre-fill.json"))) == 1


@pytest.mark.parametrize("fraction,action", [("-0.02", "CLOSE"), ("0", "CLOSE"), ("0.02", "TURN")])
def test_signed_quote_and_separate_guards(fraction, action):
    frames = delivery.originals.frames
    b = dict(
        streams={"SHORT": [dict(net_fraction=fraction), dict(net_fraction="0")]},
        unit="10",
        cutoff_ns=delivery.NS,
        instrument="test",
        currency="USDT",
        horizon=60,
    )
    load = delivery.sealed(dict(session="scheduled-1-s5", candidate="candidate"))
    snap = dict(
        quantities=dict(minimum="1", maximum="4", lot="1"),
        raw=dict(mark=[dict(markPx="5")], book=[dict(bids=[["4", "4"]])]),
    )

    def quote(target):
        return frames.forecast(b, "EXIT", "1", "d", target, snap, 5, 20, load)

    pred = quote("-1")
    assert Fraction(pred["expected_net_quote"]) == 25 * Fraction(fraction)
    assert Fraction(quote("-2")["expected_net_quote"]) == 50 * Fraction(fraction)
    auth = dict(actions=dict(baseline=["TURN"], candidate=[action]))
    rule = dict(quantity="2")
    m = dict(kind="EXIT", decision="d", known=5, expires=6, source="s", forecast=pred, target="-1")
    guards = frames._guards(auth, rule, m, snap, "1", False)
    assert guards["candidate"]["target"] == ("0" if action == "CLOSE" else "-1")
    assert (
        guards["baseline"]["target"] == "-1"
        and guards["candidate"]["source"] != guards["baseline"]["source"]
    )
    assert frames._guards(auth, rule, dict(m, forecast=None), snap, "1", True) == dict(
        baseline=guards["baseline"]
    )
    auth["actions"]["candidate"] = []
    with pytest.raises(ValueError, match="PROTECTION_VETO"):
        frames._guards(auth, rule, m, snap, "1", False)
    with pytest.raises(ValueError, match="PROTECTION_SIZE"):
        frames._guards(auth, rule, dict(m, target="-1.5"), snap, "1", False)
    snap["raw"]["book"][0]["bids"][0][1] = "1"
    with pytest.raises(ValueError, match="PROTECTION_DEPTH"):
        frames._guards(auth, rule, m, snap, "1", False)
    with pytest.raises(ValueError, match="NO_SIDE_HISTORY"):
        frames.forecast(b, "EXIT", "-1", "d", "1", snap, 5, 20, load)


def test_late_frame_has_no_consumer():
    from threading import Event

    peer = delivery.signed.peer
    release, entered = Event(), Event()

    def delayed():
        entered.set()
        release.wait(3)
        return "too late"

    start = perf_counter()
    try:
        with pytest.raises(ValueError, match="PEER_TIMEOUT"), peer.budget(peer.monotonic() + 0.1):
            peer.within_budget(delayed)
        assert perf_counter() - start < 1 and entered.is_set()
    finally:
        release.set()


@pytest.mark.parametrize(
    "defect",
    [
        "multiple",
        "missing",
        "replaced",
        "foreign",
        "wrong_rate",
        "wrong_mark",
        "wrong_position",
        "missing_receipt",
    ],
)
def test_settlement_fails_closed(defect, poll, local):
    x, folder, _, market, _ = poll
    due = market.funding_time_unix
    ref = delivery.originals.market.observe(x, folder.name, market, None)
    for step in (4, 37, 570):
        market, ref = delivery.next_poll(local, x, step, market, ref)
    snap = sources.capture(x.parent, ref)
    t = market.observed_unix
    event = paper.point(
        snap, ref, "HOLD", "p", None, dict(known=t, at=t + 1, expires=t + 1, guards={}), due
    )
    delivery.booking(x, ref, event, snap)
    booking = next((x / "funding").glob("*.json"))
    row = json.loads(booking.read_bytes())
    result = dict(status="FUNDING_BOOKED", lane_id="LANE_5", **row)
    file = paper._path(x.parent, ref)
    file.write_bytes(delivery.v.encode(result))
    if defect == "multiple":
        row["terms"]["event_time_unix"] -= 60
        (x / "funding" / "previous.json").write_bytes(delivery.v.encode(row))
        with pytest.raises(ValueError, match="MULTIPLE_SETTLEMENTS"):
            paper.record_settlement(x.parent, ref, json.loads(file.read_bytes()))
        assert not paper.settlement_file(x, due).exists()
        return
    receipt = paper.record_settlement(x.parent, ref, result)
    payment = dict(event["funding"], booking=delivery.digest(receipt))
    qty = -1
    if defect == "missing":
        booking.unlink()
    if defect == "replaced":
        file.write_bytes(delivery.v.encode(dict(result, status="WAIT")))
    if defect == "foreign":
        receipt["ref"]["session"] = "scheduled-11-s5"
        paper.settlement_file(x, due).write_bytes(delivery.v.encode(receipt))
    if defect == "wrong_rate":
        payment["realized_rate"] = "0.01"
    if defect == "wrong_mark":
        payment["preceding_mark"] = "0.02"
    if defect == "wrong_position":
        qty = 1
    if defect == "missing_receipt":
        paper.settlement_file(x, due).unlink()
    with pytest.raises((ValueError, FileNotFoundError)):
        paper._funding(x.parent, ref, payment, Fraction(qty), snap["spec"])


def test_legacy_not_eligible_for_new_automatic_campaign():
    legacy = SimpleNamespace(
        cfg={"operations": {}}, p={"originals": {"schema": delivery.v.VERSION}}
    )
    with pytest.raises(ValueError, match="PAPER_MODEL_REQUIRED"):
        delivery.studien.Campaign.advance(legacy, None)


def test_expired_fill_cannot_be_retried_or_relabelled(poll):
    x, folder, _, market, _ = poll
    frames = delivery.originals.frames
    ref = delivery.originals.market.observe(x, folder.name, market, None)
    frames.intent(x, ref, "OPEN", "one", "1")
    path = paper._path(x.parent, ref)
    path.write_bytes(delivery.v.encode(dict(status="WAIT", source_hashes=market.source_hashes)))
    with pytest.raises(ValueError, match="FILL_UNCONFIRMED"):
        paper._booking(x.parent, ref, {}, {}, Fraction(0))
    with pytest.raises(ValueError, match="LATE_INTENT"):
        frames.intent(x, ref, "OPEN", "one", "1")
    assert not (x / "opening-fill.json").exists()


def test_protection_requires_the_whole_signed_action_matrix():
    frames = delivery.originals.frames
    p = {
        "originals": {"paper": delivery.sealed({"schema": frames.METHOD})},
        "rule": "rule",
        "request": {"risk_policy": "risk", "regimes": ["early"]},
    }
    basis = dict(order=delivery.sealed({}), regime="early")
    with pytest.raises(ValueError, match="PROTECTION_SOURCE"):
        frames.mandate(p, basis)
    auth = frames.authorization(
        p, basis["order"], "early", actions={"baseline": ["TURN"], "candidate": ["CLOSE"]}
    )
    basis["protection"] = auth
    assert frames.mandate(p, basis) == auth
    for field in ("order", "regime", "rule", "risk", "paper", "authority"):
        with pytest.raises(ValueError, match="PROTECTION_SOURCE"):
            frames.mandate(p, dict(basis, protection=dict(auth, **{field: "other"})))


class Regular(Autonomous):
    regular_writer = True

    def configure_originals(self, spec):
        super().configure_originals(spec)
        self.rule["quantity"] = "71"

    def exercise_writer(self, local, x, monkeypatch, obs, messages, now):
        from contextlib import nullcontext
        from dataclasses import replace
        from decimal import Decimal
        from shutil import copytree
        from uuid import UUID

        owner = delivery.owner
        ctl = delivery.ctl
        scenario = self.case
        running = scenario in ("regular", "funding_exit")

        class Market:
            # One selected poll before the first payment, two settlements
            # followed by decisions on the same poll, and one final WAIT.
            end = delivery.T5 + 7200
            done = False

            def __init__(self):
                self.steps = iter([5, 37, 570, 2370, 3599])

            def __call__(self, *, label, output, previous_market):
                step = next(self.steps)
                self.done = step == 3599
                receipts, policy, t = owner.markets._observations(
                    step,
                    price=Decimal(
                        ".03470"
                        if scenario == "no_exit" or (scenario == "funding_exit" and step < 570)
                        else ".03410"
                    ),
                    depth=1000,
                    slot=local.slot,
                    funding_cut=owner.markets.C1 + (4800 if step >= 2370 else 1200),
                    settled_rate="0.0001" if step >= 570 else None,
                )
                local.clock.now = t
                bodies = {}
                with owner.retain_public_paper_sources_v1(output) as retain:
                    for key, r in receipts.items():
                        receipts[key] = replace(r, pretrade_decision_id=label + ":" + key)
                        bodies[key] = json.dumps(r.payload).encode()
                        retain(key, receipts[key], bodies[key])
                return owner.bind_zkp_paper_market_v1(
                    receipts,
                    policy=policy,
                    slot=local.slot,
                    observed_unix=t,
                    original_bodies=bodies,
                    previous_market=previous_market,
                )

        clock = self.root.parent / "paper-clock"

        def advance(at):
            now[0] = at
            tmp = clock.with_suffix(".tmp")
            tmp.write_text(str(at))
            tmp.replace(clock)

        class Watch:
            def begin(w, root, revision, symbol):
                obs.begin(root, revision, symbol)
                assert not obs.failure, obs.diagnosis

            def archive_error(w):
                pytest.fail("archive")

            def market(w, cid, market):
                advance(paper.ns(market.observed_unix))
                obs.market(cid, market)
                if scenario not in ("revoked", "timeout"):
                    assert not obs.failure, obs.diagnosis

            def before(w, kind, decision, target):
                assert kind in ("OPEN", "EXIT")
                if kind == "OPEN":
                    assert not (x / "opening-fill.json").exists()
                    if scenario == "revoked":
                        status = dict(self.status, state="REVOKED", known_ns=now[0])
                        self.issue("status", self.key, status)
                        self.latest = delivery.digest(status)
                else:
                    assert not list((x / "reversals").glob("*.json"))
                obs.before(kind, decision, target)
                if scenario in ("revoked", "timeout"):
                    assert obs.failure and not obs.pending
                else:
                    assert not obs.failure, obs.diagnosis
                    point, witness = obs.pending
                    assert witness["head"] == obs.head and point["decision"] == decision
                    assert point["target"] == target

            def after(w, path):
                obs.after(path)
                if scenario not in ("revoked", "timeout"):
                    assert not obs.failure, obs.diagnosis

            def finish(w):
                advance(paper.ns(local.clock.time()))
                obs.finish()

        def run(watch):
            sockets = []

            def offline():
                s = owner.Socket(owner.frame(local.slot, round(local.clock.time() * 1000) - 1000))
                sockets.append(s)
                return s

            local.clock.now = delivery.T5 + int(self.via_host)
            ids = iter(UUID(int=i) for i in range(1, 9))
            market = Market()
            with monkeypatch.context() as patch:
                patch.setattr(owner.ws, "_connect", offline)
                patch.setattr(owner.paper, "uuid4", lambda: next(ids))
                # Replay the same external UUID sequence for scope seals, which
                # also enter the decision, plan, reversal and accounting IDs.
                from src.ops.p5_productive_layered_core_authority_seam_v1 import seam_v1

                seals = iter(UUID(int=i) for i in range(100, 160))
                patch.setattr(seam_v1, "uuid", SimpleNamespace(uuid4=lambda: next(seals)))
                with owner.paper.observe_paper5(watch) if watch else nullcontext():
                    owner.run_session(local, patch, continuation=market)
            assert len(sockets) == 1 and sockets[0].done.is_set() and market.done
            folders = sorted((x / "public").iterdir())
            results = [
                owner.read(x / "initial-result.json"),
                *(owner.read(f / "result.json") for f in folders),
            ]
            assert len(results) == 8
            for row in results:
                assert row.get("orders_sent", 0) == row.get("permits_created", 0) == 0
            fills = [r for r in results if "fill" in r]
            assert len(fills) == (1 if scenario == "no_exit" else 2)
            assert all(
                r["orders_sent"] == r["permits_created"] == 0 and r["authority"] == "NONE"
                for r in fills
            )
            payments = [owner.read(f) for f in sorted((x / "funding").glob("*.json"))]
            assert len(payments) == 2
            inputs = [x.with_name(x.name + "-inputs"), *folders]
            funding = [owner.read(f) for f in sorted(x.glob("public/*/funding-result.json"))]
            assert len(funding) == 2
            return (
                [
                    [(f / (name + ".json")).read_bytes() for name in sources.FULL_ROUTES]
                    for f in inputs
                ],
                [r["status"] for r in results],
                fills,
                payments,
                funding,
            )

        # Only the disposable scheduler fixture is duplicated. Keep the same
        # absolute paths for both runs because the original receipts pin them.
        receiver = x.parent
        saved = receiver.rename(receiver.with_name("prepared"))
        copytree(saved, receiver)
        control = run(None)
        assert not list(x.rglob("pre-fill.json")) and not messages
        receiver.rename(receiver.with_name("control"))
        saved.rename(receiver)
        if running:
            advance(now[0])
            assert self.produce(clock_file=str(clock)) == "READY"
            assert self.review(clock_file=str(clock)) == "READY"
        observed = run(Watch())
        assert observed == control
        print("Writer", scenario, observed[1], len(observed[2]), len(observed[3]), obs.diagnosis)
        if not running:
            assert obs.failure and not obs.done
            if scenario == "no_exit":
                assert obs.diagnosis["code"] == "PAPER5_STUDY_NO_CAPTURE"
            else:
                assert len(messages) <= 1
                assert obs.diagnosis["code"] == (
                    "PEER_TIMEOUT" if scenario == "timeout" else "STUDY_TRUST_REVOCATION"
                )
            with ctl.store.reader(self.root) as db:
                state = ctl.store.latest(db, self.key)
                assert state["step"] == "STOP" and state["diagnosis"] == dict(
                    obs.diagnosis, parent=obs.head
                )
            return
        assert obs.done and not obs.failure, obs.diagnosis
        if scenario == "funding_exit":
            # The first post-reversal book in this sparse replay is too late.
            assert obs.ack["step"] == "STOP" and obs.ack["action"] == "STOP_NO_PAIRED_CHANGE"
            assert obs.ack["context"]["report"]["body"]["primary"]["status"] == "LATE"
        else:
            assert obs.ack["step"] == "REGISTER"
        assert messages == ["frame", "producer", "RECEIVE", "VERIFY"] * 6
        with ctl.store.reader(self.root) as db:
            chain = ctl.store.latest(db, self.key)["original_chain"]
            assert delivery.originals.audit(db, self.p, self.d) == chain
            splits = sorted(x.glob("public/*/funding-result.json"))
            assert len(splits) == 2
            for index, split in enumerate(splits):
                expected = (
                    "NET_REVERSAL_BOOKED" if scenario == "funding_exit" and index == 0 else "WAIT"
                )
                assert owner.read(split.with_name("result.json"))["status"] == expected
                raw = split.read_bytes()
                split.unlink()
                with pytest.raises(ValueError, match="FUNDING_SOURCE"):
                    delivery.originals.audit(db, self.p, self.d)
                assert not split.exists()
                split.write_bytes(delivery.v.encode(dict(json.loads(raw), lane_id="LANE_2")))
                with pytest.raises(ValueError, match="FUNDING_SOURCE"):
                    delivery.originals.audit(db, self.p, self.d)
                split.write_bytes(raw)
            assert delivery.originals.audit(db, self.p, self.d) == chain
        delivery.source.cold(self.root, self.d, self.p, chain)


@pytest.mark.parametrize("scenario", ["regular", "funding_exit", "timeout", "revoked", "no_exit"])
def test_regular_writer_pair(tmp_path, monkeypatch, poll, local, scenario):
    delivery.run_delivery(tmp_path, monkeypatch, poll, local, scenario, Regular)


def sidecars(root):
    frames = delivery.originals.frames
    key = delivery.digest("study")
    ref = dict(session=root.name, capture="a" * 32)
    return {
        "load": frames._load_path(root, key),
        "event": frames._event_path(root, key, delivery.digest("parent")),
        "intent": frames._intent_path(root.parent, ref),
        "settlement": paper.settlement_file(root, 10),
        "terminal": paper._path(root.parent, ref).with_name("terminal-wait.json"),
    }


@pytest.mark.parametrize("kind", ["load", "event", "intent", "settlement", "terminal"])
@pytest.mark.parametrize(
    "phase,visible",
    [
        ("before_file", False),
        ("after_file", False),
        ("before_rename", False),
        ("after_rename", True),
        ("before_dir", True),
        ("after_dir", True),
    ],
)
def test_paper_publication_process_loss(tmp_path, phase, visible, kind):
    import subprocess

    workers = delivery.workers
    peer = delivery.signed.peer
    path = sidecars(tmp_path.resolve() / "scheduled-124-s5")[kind]
    path.parent.mkdir(parents=True, exist_ok=True)
    packet = dict(kind=kind, authority="NONE")
    body = json.dumps(packet).encode()
    result = subprocess.run(
        workers.command("interrupt_publication()"),
        cwd=workers.ROOT,
        input=json.dumps([str(path), None, packet, phase]).encode(),
        timeout=45,
    )
    assert result.returncode == 39 and path.exists() == visible
    if visible:
        assert sources.raw(path) == body and path.stat().st_nlink == 1
    peer.publish_bytes(path, body)
    peer.publish_bytes(path, body)
    with pytest.raises(ValueError, match="CONFLICT"):
        peer.publish_bytes(path, body + b" ")
    assert sources.raw(path) == body and path.stat().st_nlink == 1


def test_paper_no_publication_below_storage_reserve(tmp_path, monkeypatch):
    peer = delivery.signed.peer
    gib = 1024**3
    with monkeypatch.context() as patch:
        for path in sidecars(tmp_path.resolve() / "scheduled-124-s5").values():
            path.parent.mkdir(parents=True, exist_ok=True)
            usage = SimpleNamespace(f_blocks=20 * gib, f_bavail=gib + 4, f_frsize=1)
            patch.setattr(peer.store.os, "statvfs", lambda _: usage)
            with pytest.raises(ValueError, match="CAPACITY_STOP"):
                peer.publish_bytes(path, b"size")
            assert not path.exists()
            usage.f_bavail += 1
            peer.publish_bytes(path, b"size")
            assert sources.raw(path) == b"size"


def test_warm_originals_never_mask_changes(poll, monkeypatch):
    import os
    from dataclasses import replace

    x, folder, _, market, _ = poll
    frames = delivery.originals.frames
    ref = delivery.originals.market.observe(x, folder.name, market, None)
    expected = sources.capture(x.parent, ref)

    def reopen():
        return frames.Replay().capture(x.parent, ref)

    reopened = reopen()
    assert reopened == expected
    reopened["raw"]["book"].clear()
    hits = frames._ordinary.cache_info().hits
    assert reopen() == expected and frames._ordinary.cache_info().hits == hits + 1
    for path in [
        folder / (k + ".json") for k in (*sources.FULL_ROUTES, "observation", "receipts")
    ] + [x / "paper-profile.json"]:
        data = path.read_bytes()
        times = path.stat()
        path.write_bytes(b"!" + data[1:])
        os.utime(path, ns=(times.st_atime_ns, times.st_mtime_ns))
        with pytest.raises(ValueError):
            reopen()
        path.write_bytes(data)
        alias = path.with_suffix(".alias")
        alias.hardlink_to(path)
        with pytest.raises(ValueError):
            reopen()
        alias.unlink()
    for blocker in ("blocked.json", "incomplete.json", "stale-get"):
        path = folder / blocker
        path.touch()
        with pytest.raises(ValueError):
            reopen()
        path.unlink()
    with monkeypatch.context() as patch:
        load = frames.market.load_paper_liquidity_policy_v1
        patch.setattr(
            frames.market,
            "load_paper_liquidity_policy_v1",
            lambda root: replace(load(root), adv_days=999),
        )
        with pytest.raises(ValueError, match="POLICY"):
            reopen()
    with monkeypatch.context() as patch:

        def withdrawn(*args):
            raise ValueError("ORIGINAL_N5")

        patch.setattr(frames.market, "_assignment", withdrawn)
        with pytest.raises(ValueError, match="N5"):
            reopen()
    assert reopen() == expected


@pytest.mark.parametrize("group", ["measurements", "frames", "witnesses", "events", "originals"])
def test_warm_signature_binds_complete_envelope_and_role(tmp_path, group):
    receiver = tmp_path.resolve() / "receiver"
    receiver.mkdir()
    d, sign = delivery.source.authorities(receiver)
    trust = delivery.source.trust
    key = delivery.digest("sample")
    path = d.owner / group / (key + ".json")
    path.parent.mkdir(exist_ok=True)
    role = trust.ROLE[group]
    packet = d.wrap(group, key, {"quantity": "2"}, sign(role))
    raw = delivery.v.encode(packet)
    path.write_bytes(raw)
    d.get(group, key)["quantity"] = "3"
    hits = trust._verified_archive.cache_info().hits
    assert d.get(group, key) == {"quantity": "2"}
    assert trust._verified_archive.cache_info().hits == hits + 1
    with pytest.raises(ValueError, match="PACKET_BYTES"):
        d.get(group, key, max_bytes=len(raw) - 1)
    for changed in (
        dict(packet, signature="0" * 128),
        dict(packet, body=dict(packet["body"], value={"quantity": "3"})),
        sign(role)(dict(packet["body"], key=delivery.digest("other"))),
    ):
        path.write_bytes(delivery.v.encode(changed))
        with pytest.raises(ValueError):
            d.get(group, key)
    path.write_bytes(raw)
    d.keys[role] = d.keys["mandate"]
    with pytest.raises(ValueError, match="ADDRESS"):
        d.get(group, key)


def finish_plan():
    ns = delivery.NS

    def window(start):
        return dict(
            start_ns=start * ns,
            end_ns=(start + 8100) * ns,
            data=delivery.digest(start),
            groups=[delivery.digest([start])],
        )

    # Registered start at 12,898. The regular 7,200 s job leaves precisely 2 s.
    block = dict(shadow=window(20), funding_due=13000, end=18500)
    program = dict(
        originals=dict(schema=delivery.originals.frames.VERSION, finish_ns=ns),
        request=dict(
            issued_ns=ns,
            expiry_ns=30000 * ns,
            embargo_ns=ns,
            windows=[window(12000)],
            economics=dict(duration_ns=5602 * ns),
            design=dict(capacity=1),
        ),
        calendar=[block],
    )
    ops = dict(signal="study_clock_v1", delivery_s=120, preparation_s=60, max_age_s=3600)
    return program, ops


@pytest.mark.parametrize("planner", ["calendar", "followup", "offer", "offer_without_clock"])
def test_finish_reserve_exact_boundary(planner):
    from scripts.ops.autonomy_control_v1 import folge, termine

    p, ops = finish_plan()

    def admit(timeout):
        if planner == "calendar":
            return (
                termine.calendar(p, ops, timeout=timeout)[1]["start_by_ns"] == 12898 * delivery.NS
            )
        if planner == "followup":
            folge.feasible(p, timeout=timeout)
            return True
        template = deepcopy(p)
        offer = dict(
            template=template,
            pairs=[
                dict(block=template["calendar"].pop(), window=template["request"]["windows"].pop())
            ],
        )
        return termine.select(offer, 1, ops if planner == "offer" else None, timeout=timeout) == p

    for signed, timeout, expected in [
        (10**9, 2, True),
        (10**9, 2.0000000001, False),
        (2 * 10**9, 1, True),
        (2 * 10**9 + 1, 1, False),
    ]:
        p["originals"]["finish_ns"] = signed
        initial = deepcopy(p)
        if expected or planner.startswith("offer"):
            assert admit(timeout) is expected
        else:
            with pytest.raises(ValueError, match="STUDY_FUNDING"):
                admit(timeout)
        assert p == initial


@pytest.mark.parametrize("bad", [None, True, 0, -1, float("inf"), float("nan"), "2"])
def test_finish_reserve_rejects_missing_or_invalid_transport(bad):
    from scripts.ops.autonomy_control_v1 import termine

    p, _ = finish_plan()
    with pytest.raises(ValueError, match="STUDY_FINISH_BUDGET"):
        termine.finish_reserve(p, 5, bad)
    assert termine.finish_reserve(p, 4, bad) == delivery.NS
    p["originals"]["schema"] = delivery.originals.provenance.VERSION
    assert termine.finish_reserve(p, 5, bad) == delivery.NS


def test_finish_reserve_checked_again_at_selection(monkeypatch):
    from scripts.ops.autonomy_control_v1 import studien

    p, _ = finish_plan()
    w = p["request"]["windows"][0]
    run = SimpleNamespace(
        created=12897, sha="revision", manual=False, research=True, identity=lambda: "job"
    )
    c = SimpleNamespace(p=p, cfg=dict(revision=run.sha, timeout=2), directory=None, key="study")
    task = dict(step="PAPER_BIND", due=True, slot=5, block=0, window=w)
    monkeypatch.setattr(delivery.originals.provenance, "fetch", lambda *args: dict(published_ns=1))

    def choose():
        return studien.Campaign.choose(c, dict(task=task), run, 12898 * delivery.NS, 13000)

    assert choose()["end_ns"] == w["end_ns"]
    w["end_ns"] -= 1
    assert choose() is None
    c.cfg["timeout"] = 1
    assert choose()["slot"] == 5
    p["originals"]["finish_ns"] = 2 * delivery.NS
    assert choose() is None


@pytest.mark.parametrize("fallback", [True, False])
def test_original_reader_reopens_each_file_and_rejects_links(tmp_path, monkeypatch, fallback):
    import os

    if fallback:
        monkeypatch.delattr(os, "O_NOFOLLOW_ANY", raising=False)
    root = tmp_path.resolve()
    folder = root / "folder"
    folder.mkdir()
    original = folder / "book"
    original.write_bytes(b"abc")
    assert sources.raw(original) == b"abc"
    original.write_bytes(b"xyz")
    assert sources.raw(original) == b"xyz"
    leaf = root / "leaf"
    leaf.symlink_to(original)
    parent = root / "parent"
    parent.symlink_to(folder, target_is_directory=True)
    for path in (leaf, parent / "book", folder, folder / ".." / "folder" / "book"):
        with pytest.raises(ValueError, match="ORIGINAL_PATH"):
            sources.raw(path)
    with pytest.raises(FileNotFoundError):
        sources.raw(folder / "absent")
    other = root / "second"
    other.hardlink_to(original)
    with pytest.raises(ValueError, match="ORIGINAL_PATH"):
        sources.raw(original)
    other.unlink()
    assert sources.raw(original) == b"xyz"
