"""Prospective study contract. Isolated stores, artificial clocks, no external session."""

import json
import os
import sys
from pathlib import Path
import plistlib
from types import SimpleNamespace
import pytest

from scripts.ops.autonomy_control_v1 import (
    deckung,
    empfang,
    forschungszeit as clock,
    pruefung,
    ressourcen,
    steuerung as ctl,
    studien,
    termine,
)
from scripts.ops.scheduled_test_slots_v1 import host, manual
from tests.ops._study_measurement_inputs import MeasurementInputs
from scripts.ops.autonomy_control_v1 import messung
from src.experiments import double_play_study_timing_v1 as timing
from src.experiments.double_play_comparison_lock_v1 import digest
from tests.ops import test_double_play_study_frame_v4 as frame
from tests.ops import test_double_play_study_delivery_v3 as d
from tests.ops import test_slot5_paper_preparation_v1 as setup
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

from tests.ops.test_study_capacity_concurrency_v1 import study_workers  # noqa: F401

pytestmark = pytest.mark.usefixtures("study_workers", "matching_contract_grid")
NS = d.NS


def observations():
    def trace(n):
        rows = {
            key: dict(zip(labels, range(1, 1 + n * len(labels), n), strict=True))
            for key, labels in timing.PHASES.items()
        }
        rows["capture"] = {"started": rows["dispatch"]["started"], "observed": 1 + 4 * n}
        return rows

    return dict(cold=trace(10000000), concurrent=trace(20000000))


def contract(evidence):
    return dict(
        schema=timing.VERSION,
        guard_ns=NS // 10,
        dispatch=2 * NS,
        capture=NS,
        first_capture_ns=10 * NS,
        shadow_finish=15 * NS,
        shadow_commit=5 * NS,
        evidence=evidence,
    )


class Prospective(MeasurementInputs, frame.Regular):
    via_host = True

    def configure_originals(self, spec):
        super().configure_originals(spec)
        _, source = self.load_trace()
        key = messung.qualify(
            self.d,
            revision=self.profile["repository_sha"],
            timeout=15,
            shadow_bytes=self.p["originals"]["shadow_bytes"],
            packet_bytes=self.p["originals"]["packet_bytes"],
            public=self.p["originals"]["measurement"]["source_key"],
            source=source,
            sign=self.sign("assessor"),
        )
        self.p["originals"].update(timing=contract(key), finish_ns=20 * NS)

    def install(self, c, q, mp, local, advance):
        self.queue, self.mp, self.local, self.advance_clock = q, mp, local, advance
        self.runs = []
        self.bridges = []
        self.cfg["timeout"] = 15
        root = q.root.parent
        for name in ("checkpoints", "budget"):
            (root / name).mkdir(mode=0o700)
        ops = dict(
            signal="study_clock_v1",
            max_age_s=3600,
            delivery_s=1,
            preparation_s=1,
            checkpoint_age_s=20000,
            renew_before_s=10,
            budget=str(root / "budget"),
        )
        if hasattr(self, "qualification"):
            ops["qualification"] = self.qualification
        self.cfg.update(
            operations=ops,
            root=str(c.root),
            owner=str(c.directory.owner),
            inbox=str(c.directory.inbox),
            checkpoints=str(root / "checkpoints"),
            authority="NONE",
            measurement_from_ns=1,
            keys=self.d.keys,
            program=c.key,
        )
        ops["bytes_per_block"] = dict.fromkeys(ressourcen.folders(c), 65536)
        mp.setattr(ressourcen.store, "_load", lambda: [0, 0, 0])
        mp.setattr(ressourcen.store, "_memory_pressure", lambda: "NORMAL")
        for attr, path in dict(
            receiver=root,
            learning=root / "unused",
            directory=root / "gate",
            agents=root / "adapters",
        ).items():
            mp.setattr(ctl, attr, path)
        mp.setattr(manual, "BASE", root)
        mp.setenv("PEAK_TRADE_PAPER_ONLY", "1")
        rev = c.cfg["revision"]
        (Path(c.cfg["requests"]) / "renewal").mkdir()
        packet = self.d.wrap(
            "checkpoints",
            c.key,
            dict(
                study=c.key,
                digest=self.latest,
                at_ns=(d.T4 - 8) * NS,
                expires_ns=(d.T5 + 8500) * NS,
            ),
            self.sign("assessor"),
        )
        ctl.dump(Path(c.cfg["checkpoints"]) / (c.key + ".json"), packet)
        config = root / "local.json"
        ctl.dump(config, c.cfg)
        folder = root / "isolated"
        for f0 in (ctl.directory, ctl.agents, folder):
            f0.mkdir(mode=0o700)
        for name in ctl.names:
            ctl.save(folder / name, b"non executable test fixture")
        ctl.save(
            folder / "receiver_host.py",
            b"return receiver.poll(journal, REV, workers=inputs)\n            receiver.study_wait(journal, REV, inputs)\n",
        )
        ctl.dump(folder / "active-slots.json", dict(revision=rev, slots=[1, 2, 4, 5]))
        adapter = plistlib.dumps(
            dict(
                WorkingDirectory=str(host.REPO),
                ProgramArguments=[str(host.REPO / "scripts/pt"), "-B"],
                EnvironmentVariables=dict(PEAK_TRADE_PAPER_ONLY="1"),
            )
        )
        ctl.save(folder / (ctl.labels[0] + ".plist"), adapter)
        for name, path in ctl.files().items():
            assert path.resolve().is_relative_to(root)
            ctl.save(path, ctl.private(folder / name))
        binding = dict(path=str(config), digest=ctl.sha(config.read_bytes()))
        item = dict(
            path=str(folder),
            digest=ctl.fingerprint(ctl.payload(folder)),
            paper_only=True,
            study=binding,
            study_clock="study_clock_v1",
        )
        ctl.dump(
            ctl.directory / "enabled.json",
            dict(
                scope="LOCAL_SCHEDULED_TEST_SERVICES_V1",
                expires=d.T5 + (600000 if self.cfg.get("followups") else 9000),
                releases={rev: item},
            ),
        )
        mp.setattr(local.clock, "time_ns", lambda: round(local.clock.time() * NS), raising=False)
        for mod in (ctl, clock, empfang):
            mp.setattr(mod, "time", local.clock)
        advance(d.T4 - 6)
        self.c = studien.enrollment(q, rev)
        assert self.c.cfg == self.cfg
        if hasattr(self, "partners") and self.cfg.get("followups"):
            _rehearse(self, self.c)
        self.c.admit_new()
        assert not deckung.inspect(self.c, (d.T4 - 6) * NS)

    def progress(self, step):
        self.ack = self.c.progress(recovery=True, polling=True)
        self.head = self.ack["head"]
        assert self.ack["step"] == step, self.ack["action"]
        if step == "SHADOW_OUTCOME":
            witness = self.review()
            assert witness["at_ns"] < self.ack["witness_before_ns"]
            if "research_parent" in self.p:
                record = self.ack["context"]["commit"]["body"]["record"]["body"]
                self.decision = dict(
                    study=witness["study"],
                    parent=self.p["research_parent"]["study"],
                    target=record["target_ns"],
                    session=self.ack["context"]["selection"]["body"]["session"],
                )
                self.child_witness = witness
                assert witness["head"] == self.head and record["decision"]

    def start_slot(self, slot, shadow):
        q, advance = self.queue, self.advance_clock
        advance(d.T4 if slot == 4 else d.T5 - 4)
        revision = self.cfg["revision"]
        assert empfang.delay(self.c, self.c.snapshot(), self.local.clock.time_ns()) == 0
        held = []

        def enqueue(queue, run, unused):
            assert queue is q and run.research and not held
            held.append(run)

        if slot == 4 and not self.runs:
            # A provisioned CI runner can run tests but is not a study host.
            # Exercise the rejection with its real prefix before modelling the
            # offline host. Local checkouts use their actual venv for both slots.
            expected = host.REPO / ".venv"
            local_runtime = Path(sys.prefix) == expected
            with self.mp.context() as wrong:
                if local_runtime:
                    wrong.setattr(clock, "sys", SimpleNamespace(prefix=str(q.root)))
                with pytest.raises(ValueError, match="STUDY_CLOCK_RUNTIME"):
                    clock.authorize(q, self.c, revision)
            if not local_runtime:
                assert os.environ.get("GITHUB_ACTIONS") == "true"
                assert Path(os.environ["pythonLocation"]).resolve() == Path(sys.prefix).resolve()
                self.mp.setattr(clock, "sys", SimpleNamespace(prefix=str(expected)))
        empfang.turn(q, revision, SimpleNamespace(schedule=enqueue), self.c, self.c.snapshot())
        (run,) = held
        self.runs.append(run)
        assert q.plan(run)["requested"] == [slot]
        assert clock.issue(q, self.c, self.c.snapshot(), revision) == run
        assert d.journal.DURATION == 7200
        with self.mp.context() as patch:
            if slot == 4:
                ranks = self.shadow_ranks
                patch.setattr(host, "_forecast", lambda *a: dict(status="UNAVAILABLE"))
                patch.setattr(host, "_observe_preflight", lambda *a: {"offline": True})
            else:
                folder = q.root.parent / "paper-rank"
                folder.mkdir()
                ranks = d.schedule.approved.__wrapped__(SimpleNamespace(folder=folder))
                environment = SimpleNamespace(
                    j=q,
                    run=run,
                    clock=self.local.clock,
                    clean=SimpleNamespace(git_sha=run.sha, working_tree_status="CLEAN"),
                )
                self.local = setup.preparation_inputs(environment, ranks, patch)
                self.local.mode = "fresh"
                patch.setattr(d.owner.ws, "RECEIVER", q.root)
            self.config = host.selection(run, slot, ranks.sources(q))
            saved = pruefung.Bridge.request

            def answer(bridge, kind, head, value):
                address = saved(bridge, kind, head, value)
                if kind == "selection":
                    if slot == 5:
                        advance(d.T5 - 1)
                        assert self.produce() == "WAIT_ORIGINAL"
                        advance(d.T5)
                    assert self.produce() == "PUBLISHED"
                    assert isinstance(self.review(), dict)
                    if slot == 5:
                        advance(d.T5 + 1)
                return address

            patch.setattr(pruefung.Bridge, "request", answer)
            if slot == 5:
                from scripts.ops.scheduled_test_slots_v1 import __main__ as poller

                original_source = poller.dispatch_source

                def boundary(queue, job, rev):
                    with patch.context() as probe:
                        replies = iter((rev, "d" * 40))
                        probe.setattr(
                            poller, "github", lambda _: {"commit": {"sha": next(replies)}}
                        )
                        with pytest.raises(ValueError, match="STUDY_MAIN_CHANGED"):
                            original_source(queue, job, rev)
                    approval = original_source(queue, job, rev)
                    assert approval["body"]["latest_ns"] == (d.T5 + 9) * NS
                    for delta in (1, NS, 9 * NS, 9 * NS + 1):
                        instant = d.T5 * NS + delta
                        with patch.context() as probe:
                            probe.setattr(
                                clock,
                                "time",
                                SimpleNamespace(time_ns=lambda: instant, time=lambda: instant / NS),
                            )
                            if delta > 9 * NS:
                                with pytest.raises(ValueError, match="TICK_EXPIRED"):
                                    original_source(queue, job, rev)
                            else:
                                assert (
                                    original_source(queue, job, rev)["body"]["checked_ns"]
                                    == instant
                                )
                    return approval

                patch.setattr(poller, "dispatch_source", boundary)
            original = studien.dispatch

            def dispatch(observer, root, start):
                if slot == 5:
                    self.observer, self.bridge = observer
                return original(observer, root, start)

            patch.setattr(studien, "dispatch", dispatch)

            def starter(lane, cmd, lock):
                assert slot == lane
                if cmd[0] == "prepare":
                    assert slot == 5 and self.local.prepare() == 0
                    advance(d.T5 - 2)
                    return
                self.ack = self.c.snapshot()
                self.head = self.ack["head"]
                assert q.job(run, slot)["state"] == "STARTING"
                self.bridges.append(slot)
                if slot == 4:
                    try:
                        shadow(run, self.config)
                    except Exception:
                        import traceback

                        pytest.fail(traceback.format_exc())
                else:
                    try:
                        self.observe_frame(
                            self.local, self.local.root, None, None, patch, self.bridge, None
                        )
                    except Exception as exc:
                        pytest.fail(f"Paper writer failed: {exc!r}")

            change = q.change

            def guard(job, lane, old, new, **options):
                if old == "PREPARING" and new == "STARTING":
                    assert job == run and lane == slot
                    good = options["binding"]
                    receipt = good["study_start"]
                    body = receipt["body"]
                    for bad in (
                        None,
                        {},
                        {"config": good["config"]},
                        dict(good, study_start=receipt | {"sha256": "a" * 64}),
                        *(
                            dict(good, study_start=d.sealed(body | mutation))
                            for mutation in (
                                dict(latest_ns=body["latest_ns"] + 1),
                                dict(checked_ns=body["latest_ns"] + 1),
                                dict(checked_ns=1),
                                dict(study="0" * 64),
                                dict(tick="0" * 64),
                                dict(selection=None),
                                dict(head=None),
                                dict(schema="legacy"),
                            )
                        ),
                    ):
                        with pytest.raises(ValueError, match="STUDY_START_RECEIPT"):
                            change(job, lane, old, new, binding=bad)
                        assert q.job(job, lane)["state"] == "PREPARING"
                return change(job, lane, old, new, **options)

            patch.setattr(q, "change", guard)
            patch.setattr(host, "call_starter", starter)
            advance(d.T4 + 1 if slot == 4 else d.T5 - 2)
            result = host.drive(q, run, slot, ranks)
            assert result == "RETURNED", (result, q.job(run, slot)["reason"])
            job = q.job(run, slot)
            binding = json.loads(job["binding"])
            receipt = binding["study_start"]["body"]
            assert receipt["session"] == run.session(slot)
            if slot == 5:
                assert receipt["checked_ns"] == (d.T5 + 1) * NS
            assert host.drive(q, run, slot, ranks) == "RETURNED"
            print("Host", slot, job["reason"], receipt["checked_ns"], receipt["latest_ns"])

    def finish_host(self):
        assert self.bridges == [4, 5]
        for folder in ("receiver", "control"):
            state = d.owner.read(
                self.queue.root.parent / folder / self.runs[1].session(5) / "slot5-ddo/status.json"
            )
            assert state["status"] == "DDO_VERIFIED" and state["packets"] > 0, state
            print("DDO", folder, state["status"], state["packets"])
        assert self.observer.done and self.observer.ack["step"] == "REGISTER"
        assert self.c.snapshot()["head"] == self.observer.head
        with self.queue.transaction() as db:
            assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            assert db.execute("SELECT COUNT(*) FROM research_ticks_v1").fetchone()[0] == 2
            for slot, run in zip((4, 5), self.runs, strict=True):
                tick = clock.verify(db, run, [slot])
                assert tick["timing"]["schema"] == timing.VERSION
        # The next predeclared registration is missed. All scheduled windows,
        # the reviewed first block and the loss must survive an independent reopen.
        self.advance_clock(d.T5 + 8400)
        from scripts.ops.autonomy_control_v1 import quelle, folge, lieferungen

        if quelle.enabled(self.c):
            folder = Path(self.cfg["requests"])
            files = sorted(
                p
                for p in folder.glob("*.json")
                if json.loads(p.read_bytes()).get("body", {}).get("status") == "OBSERVED"
            )
            assert len(files) == 7
            saved = [p.read_bytes() for p in files]
            for p in files:
                p.unlink()
            with pytest.raises(ValueError, match="STUDY_DELIVERY_UNVERIFIED"):
                self.c.progress()
            closed = self.c.snapshot()
            with pytest.raises(ValueError, match="STUDY_DELIVERY_UNVERIFIED"):
                folge.follow(self.c, closed)
            assert not list((folder / "followup").glob("*.json"))
            for path, data in zip(files, saved, strict=True):
                path.write_bytes(data)
        proof = self.c.progress()
        assert proof["step"] == "STOP" and proof["action"] == "MISSED_REGISTER"
        packet = proof["acceptance"]
        assert packet["body"]["reviewed"] == [0] and len(packet["body"]["gaps"]) == 30
        assert packet["body"]["gaps"][0]["reason"] == "MISSED_REGISTER"
        again = studien.Campaign(self.cfg, self.queue.root)
        assert again.progress()["acceptance"] == packet
        if hasattr(self, "partners"):
            from scripts.ops.autonomy_control_v1 import messauftrag

            probe = messauftrag.trial(again)
            assert probe["acceptance"] == packet["sha256"]
            assert not probe["reasons"] and probe["evidence"][0]["block"] == 0
            assert probe["external_acceptance"] == "UNVERIFIED"
        import subprocess

        payload = dict(d.workers.request(self), deliveries=proof["deliveries"])
        reopened = subprocess.check_output(
            d.workers.command("reopen_acceptance()"),
            input=json.dumps(payload),
            text=True,
            timeout=60,
        )
        assert reopened.splitlines()[-1] == packet["sha256"]
        for name in (
            "basis",
            "decision",
            "protection",
            "start",
            "target",
            "witness",
            "mark",
            "phase",
        ):
            source = self.inputs[name]
            hidden = source.with_suffix(".offline")
            source.rename(hidden)
            try:
                with pytest.raises(FileNotFoundError):
                    again.snapshot()
            finally:
                hidden.rename(source)
        assert again.progress()["acceptance"] == packet
        print("Independent source withdrawal checked", sorted(self.inputs))
        if quelle.enabled(again):
            assert packet["body"]["schema"] == "study.acceptance.v2"
            result = packet["body"]["suitability"]
            assert result["result"] == ("PASS" if self.cfg.get("followups") else "FAIL")
            assert result["planned"] == 31 and result["decisions"] == result["delivered"] == 1
            assert result["yield_ppm"] == 32258 and result["delivery_ppm"] == 1000000
            receipts = packet["body"]["supplier_receipts"]
            assert len(receipts) == 31 and not any(receipts[1:])
            assert [item["kind"] for item in receipts[0]] == [
                "basis",
                "decision",
                "start",
                "target",
                "protection",
                "basis",
                "phase",
            ]
            assert {item["receipt"] for item in receipts[0]} == {
                digest(json.loads(raw)["body"]) for raw in saved
            }
            for path in files:
                path.unlink()
            with pytest.raises(ValueError, match="STUDY_DELIVERY_UNVERIFIED"):
                lieferungen.reconcile(again, proof, proof["deliveries"])
            failed = subprocess.run(
                d.workers.command("reopen_acceptance()"),
                input=json.dumps(payload),
                text=True,
                capture_output=True,
                timeout=60,
            )
            assert failed.returncode != 0 and "STUDY_DELIVERY_UNVERIFIED" in failed.stderr
            for path, data in zip(files, saved[1:] + saved[:1], strict=True):
                path.write_bytes(data)
            with pytest.raises(ValueError, match="STUDY_DELIVERY_UNVERIFIED"):
                again.progress()
            for path, data in zip(files, saved, strict=True):
                path.write_bytes(data)
            body = json.loads(saved[0])["body"]
            for change in (
                dict(head=digest("wrong-head")),
                dict(source=digest("wrong-source")),
                dict(limit_ns=body["limit_ns"] + 1),
                dict(at_ns=body["limit_ns"]),
            ):
                files[0].write_bytes(quelle.encode(self.external(dict(body, **change))))
                with pytest.raises(ValueError, match="STUDY_DELIVERY_UNVERIFIED"):
                    quelle.receipts(again, proof["head"], [dict(status="REVIEWED")])
            files[0].write_bytes(saved[0])
            assert again.progress()["acceptance"] == packet
        else:
            assert packet["body"]["schema"] == "study.acceptance.v1"
            assert "supplier_receipts" not in packet["body"]

        assert packet["body"]["demand"] == digest(folge.demand(proof["research"]))
        if self.cfg.get("followups"):
            _follow_to_witness(self, proof)
            return
        if quelle.enabled(self.c):
            folder = Path(self.cfg["requests"]) / "followup"
            folder.mkdir(mode=0o700, exist_ok=True)
            assert folge.follow(again, proof) == ("SUITABILITY_HOLD", None)
            (held,) = folder.glob("*.json")
            assert json.loads(held.read_bytes())["value"]["suitability"] == result
        address = proof["deliveries"]["address"]
        path = Path(self.cfg["requests"]) / (address + ".json")
        backup = path.read_bytes()
        path.write_bytes(b"{}")
        with pytest.raises(ValueError, match="STUDY_PROTOCOL_COPY"):
            lieferungen.reconcile(again, proof, proof["deliveries"])
        path.write_bytes(backup)
        with self.queue.transaction() as db:
            db.execute(
                "UPDATE jobs SET reason='TAMPERED' WHERE run=? AND slot=5", (self.runs[1].id,)
            )
        with pytest.raises(ValueError, match="STUDY_PROTOCOL_LEDGER"):
            lieferungen.reconcile(again, proof, proof["deliveries"])
        print("Closed pair", packet["body"]["disposition"], len(packet["body"]["gaps"]))


@pytest.fixture(autouse=True)
def bind_revision(request, monkeypatch):
    if request.node.name.startswith("test_prospective_pair_through_host"):
        import subprocess
        from tests.ops import test_checked_lane_selection_publication_v1 as publication

        # The real DDO recorder independently reads HEAD. Build the synthetic
        # ranking for this same revision instead of the archive fixture's SHA.
        revision = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
        monkeypatch.setattr(d.schedule, "REV", revision)
        monkeypatch.setattr(d.schedule.fixtures, "REPO_SHA", revision)
        monkeypatch.setattr(publication, "REPO_SHA", revision)


def test_prospective_pair_through_host(tmp_path, monkeypatch, poll, local):
    d.run_delivery(tmp_path, monkeypatch, poll, local, "regular", Prospective)


@pytest.mark.parametrize("endpoint", ["start", "target"])
@pytest.mark.parametrize("case", ["funding", "off-grid", "revision"])
def test_prospective_pair_through_host_gap(tmp_path, monkeypatch, poll, local, endpoint, case):
    """Stop the synthetic host at the mark. Keep real file, signer and journal boundaries."""
    from time import monotonic
    from unittest.mock import patch
    from scripts.ops.autonomy_control_v1 import betrieb
    from scripts.ops.scheduled_test_slots_v1.shadow_evidence import shadow_evidence
    from src.experiments.double_play_comparison_lock_v1 import encode

    class AtMark(BaseException):
        # The host catches ordinary worker errors. Only this fixture pause may escape.
        pass

    class Paused(Prospective):
        def install(self, c, q, mp, local, advance):
            if case == "funding":
                for name in ("capacity", "followup", "next", "approval"):
                    (Path(c.cfg["requests"]) / name).mkdir(mode=0o700, exist_ok=True)
                root = q.root.parent / "isolated-learning"
                root.mkdir(mode=0o700)
                self.cfg.update(
                    followups=True,
                    learning_store=str(root),
                    scope=None,
                    max_blocks=31 if endpoint == "start" else 100000,
                )
            super().install(c, q, mp, local, advance)

        def turn(self, kind):
            if kind == endpoint:
                raise AtMark(self)
            return super().turn(kind)

    with pytest.raises(AtMark) as paused:
        d.run_delivery(tmp_path, monkeypatch, poll, local, "regular", Paused)
    (fixture,) = paused.value.args
    c = fixture.c
    ack = c.snapshot()
    session = ack["context"]["selection"]["body"]["session"]
    witness = c.directory.get("witnesses", ack["head"])
    assert (
        witness["at_ns"] + c.p["originals"]["measurement"]["uncertainty_ns"]
        < ack["witness_before_ns"]
    )
    key = messung.v.locator(c.p, ack["task"], endpoint, session)
    path = shadow_evidence(c.directory.receiver / session, 4) / "market_data_sequence.jsonl"
    assert path.resolve().is_relative_to(tmp_path.resolve())
    lines = path.read_bytes().splitlines(keepends=True)
    row = messung.m.market.decode(lines.pop())
    assert row["sequence"] == (2 if endpoint == "start" else 14)

    def write(**changes):
        path.write_bytes(b"".join(lines) + encode(dict(row, **changes)) + b"\n")

    def forbidden(_):
        pytest.fail("No measurement may be signed for this mark")

    block = "I17_SWAP_FUNDING_OUTSIDE_WINDOW"
    facts = dict(row["swap_public_facts"], decision_blocker=block)
    funding = case != "off-grid"
    if funding:
        write(swap_public_facts=dict(facts, decision_blocker="UNKNOWN"))
        with pytest.raises(ValueError, match="STUDY_MEASUREMENT_SEQUENCE"):
            messung.once(c, forbidden)
        write(swap_public_facts=facts, mark_price_field="last")
        with pytest.raises(ValueError, match="STUDY_MEASUREMENT_SEQUENCE"):
            messung.once(c, forbidden)
        write(swap_public_facts=dict(facts, source_sha256={"mark": "d" * 64}))
        with pytest.raises(ValueError, match="STUDY_MEASUREMENT_RECEIPT"):
            messung.once(c, forbidden)
        write(swap_public_facts=facts, mark_px=17)
        with pytest.raises(ValueError, match="STUDY_MEASUREMENT_PRICE"):
            messung.once(c, forbidden)
        write(swap_public_facts=facts)
    else:
        write(event_ts_unix=row["event_ts_unix"] + 0.001)

    for _ in range(2):
        with patch.object(messung, "once", wraps=messung.once) as turns:
            until = monotonic() + 15
            stop = SimpleNamespace(
                is_set=lambda: turns.call_count >= 2 or monotonic() >= until, wait=lambda _: False
            )
            assert (
                betrieb.supervise_role(c, "assessor", forbidden, lambda *_: True, stop) == "STOPPED"
            )
            assert turns.call_count == 2
        assert messung.once(c, forbidden) == "WAIT"
        assert c.directory.get("measurements", key, optional=True) is None
        assert c.advance(ack["head"])["head"] == ack["head"]

    deadline = ack["task"]["end_ns"]
    assert deadline % NS == 0
    fixture.advance_clock(deadline // NS)
    if case == "revision":
        messung.study.expire_revision(c.root, c.key, ack["head"], c.directory)
        closed = c.snapshot()
        assert closed["diagnosis"]["code"] == "MAIN_REVISION_MISMATCH"
        assert closed["diagnosis"]["parent"] == ack["head"]
    else:
        closed = c.progress(recovery=True, polling=True)
    assert (closed["step"], closed["action"]) == ("STOP", "MISSED_SHADOW_OUTCOME")
    again = studien.Campaign(c.cfg, fixture.queue.root)
    assert again.progress(recovery=True)["head"] == closed["head"]
    assert again.directory.get("witnesses", ack["head"]) == witness
    assert again.directory.get("measurements", key, optional=True) is None
    with messung.study.store.reader(again.root) as db:
        state = messung.study.store.latest(db, again.key)
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    expected = endpoint.upper() + "_MISSING"
    assert state["interruption"]["receipt"] == expected
    assert state["interruption"].get("decision_blocker") == (block if funding else None)
    windows = state["research"]["body"]["coverage"]["body"]["windows"]
    assert len(windows) == len(c.p["calendar"]) == 31
    assert windows[0]["status"] == "INTERRUPTED" and windows[0]["receipt"] == expected
    assert all(w["status"] == "NOT_REACHED" for w in windows[1:])
    assert closed["authority"] == "NONE" and not closed["productive_apply_authorized"]
    # Even an exact and usable row arriving after closure earns no retroactive credit.
    write()
    assert messung.once(again, forbidden) == "IDLE"
    assert again.progress(recovery=True)["research"] == state["research"]
    assert again.directory.get("measurements", key, optional=True) is None
    assert windows[0]["diagnosis"] == state["interruption"]["diagnosis"]
    assert windows[0].get("decision_blocker") == state["interruption"].get("decision_blocker")
    assert windows[0]["diagnosis"]["cause"] == (block if funding else "NO_EXACT_TICK_IN_SEQUENCE")
    if case == "funding":
        from scripts.ops.autonomy_control_v1 import folge

        assert fixture.queue.job(fixture.runs[0], 4)["state"] == "STARTING"
        with pytest.raises(ValueError, match="STUDY_PROTOCOL_UNRESOLVED"):
            again.progress()
        fixture.queue.change(
            fixture.runs[0], 4, "STARTING", "RETURNED", reason="SIMULATED_TERMINAL_RETURN"
        )
        channel, status = (
            ("capacity", "CAPACITY_HOLD")
            if endpoint == "start"
            else ("followup", "WAIT_ORIGINAL_WINDOWS")
        )
        assert again.progress(polling=True)["followup"] == status
        (file,) = (Path(c.cfg["requests"]) / channel).glob("*.json")
        raw = file.read_bytes()
        packet = json.loads(raw)["value"]
        assert packet["report"] == state["research"]["sha256"]
        assert packet["coverage"] == folge.demand(state["research"])["coverage"]
        assert packet["coverage"]["windows"][0]["decision_blocker"] == block
        assert (
            studien.Campaign(c.cfg, fixture.queue.root).progress(polling=True)["followup"] == status
        )
        assert list(file.parent.glob("*.json")) == [file] and file.read_bytes() == raw
    print("GAP_VERIFIED", endpoint, case, expected, len(windows))


def timed_plan():
    p, ops = frame.finish_plan()
    p["originals"].update(timing=contract(digest("assessment")), finish_ns=15 * NS)
    p["request"]["windows"][0]["end_ns"] += 15 * NS
    return p, ops


@pytest.mark.parametrize("delta", [-2 * NS, -1, 0, 1, 7 * NS, 70 * NS])
def test_one_limit_for_new_and_followup_calendars(delta):
    from scripts.ops.autonomy_control_v1 import folge

    p, ops = timed_plan()
    r = p["request"]
    w = r["windows"][0]
    b = p["calendar"][0]
    w["end_ns"] += delta
    offer = dict(
        template=dict(p, calendar=[], request=dict(r, windows=[])), pairs=[dict(block=b, window=w)]
    )
    for config in (ops, None):
        assert termine.select(offer, 1, config, timeout=2) == (p if delta >= 0 else None)
    if delta < 0:
        with pytest.raises(ValueError, match="TIMING_WINDOW"):
            termine.calendar(p, ops, timeout=2)
        with pytest.raises(ValueError, match="TIMING_WINDOW"):
            folge.feasible(p, timeout=2)
        return
    row = termine.calendar(p, ops, timeout=2)[1]
    assert row["selection_by_ns"] == 12898 * NS
    assert row["start_by_ns"] == 12898 * NS + min(9 * NS, 2 * NS + delta)
    assert row["prepare_by_ns"] == 12838 * NS


@pytest.mark.parametrize(
    "field,bad",
    [
        ("guard_ns", 0),
        ("dispatch", False),
        ("capture", -1),
        ("first_capture_ns", 3 * NS - 1),
        ("first_capture_ns", 102 * NS),
        ("schema", "future"),
        ("shadow_commit", 0),
        ("shadow_finish", 15 * NS + 1),
        ("evidence", ""),
        ("unknown", 1),
    ],
)
def test_bad_budgets_are_not_grace_periods(field, bad):
    p, ops = timed_plan()
    p["originals"]["timing"][field] = bad
    with pytest.raises(ValueError, match="TIMING_"):
        termine.calendar(p, ops, timeout=2)


def test_no_legacy_retiming_or_daily_clock_upgrade():
    p, ops = timed_plan()
    daily = dict(ops, signal="github")
    with pytest.raises(ValueError, match="TIMING_SIGNAL"):
        termine.calendar(p, daily, timeout=2)
    p["originals"].pop("timing")
    old = termine.calendar(p, ops, timeout=2)[1]
    assert "timing" not in old and old["start_by_ns"] == 12898 * NS
    with pytest.raises(ValueError, match="TIMING_REQUIRED"):
        timing.assessment(None, p, "a" * 40, NS)


@pytest.mark.parametrize(
    "failure", ["lost", "late", "reversed", "incomplete", "clock", "cold", "missing"]
)
def test_shadow_budget_covers_complete_measured_chain(failure):
    trials = observations()
    assert timing.spans(trials)["shadow_finish"] == 80000000
    row = trials["concurrent"]["shadow_finish"]
    if failure == "lost":
        del row["received"]
    if failure == "incomplete":
        row["reviewed"] = None
    if failure == "reversed":
        row["received"] = 1
    if failure == "clock":
        trials["cold"]["capture"]["started"] = 2
    if failure == "cold":
        del trials["cold"]
    if failure == "missing":
        del trials["concurrent"]["shadow_commit"]
    if failure == "late":
        row["reviewed"] = 15 * NS + 1
    data = dict(
        schema=timing.VERSION,
        revision="r",
        trust="test",
        timeout_ns=NS,
        shadow_bytes=123,
        samples=trials,
        source=digest("source"),
        known_ns=20 * NS,
        authority="NONE",
    )
    directory = SimpleNamespace(identity="test", get=lambda *args, **kwargs: data)
    p, ops = timed_plan()
    p["request"]["issued_ns"] = 21 * NS
    p["originals"].update(shadow_bytes=123, timing=contract(digest(data)), packet_bytes=100000)
    with pytest.raises(ValueError, match="TIMING_"):
        timing.assessment(directory, p, "r", NS)


def test_wake_for_mark_and_before_strict_witness_cutoff():
    p, ops = timed_plan()
    c = SimpleNamespace(
        cfg=dict(operations=ops),
        schedule=termine.calendar(p, ops, timeout=2),
        directory=SimpleNamespace(get=lambda *a, **kw: None),
    )
    ack = dict(
        step="PAPER_BIND", task=dict(slot=5, block=0, end_ns=p["request"]["windows"][0]["end_ns"])
    )
    first = c.schedule[1]["first_ns"]
    assert empfang.delay(c, ack, first - 22 * NS) == 22
    assert empfang.delay(c, ack, first - 1) == 1 / NS
    assert empfang.delay(c, ack, first + 120 * NS) == 0
    assert empfang.delay(c, ack, first + 120 * NS + 1) == 60
    ack.update(step="SHADOW_COMMIT", head=digest(0))
    ack["task"]["slot"] = 4
    assert empfang.delay(c, ack, first) < 1
    ack.update(step="SHADOW_OUTCOME", witness_before_ns=first + NS)
    assert empfang.delay(c, ack, first) < 1


def test_new_adapter_only_replaces_exact_idle_wait():
    from scripts.ops.autonomy_control_v1.paket import study_wait_adapter

    run = b"return receiver.poll(journal, REV, workers=inputs)\n"
    pause = b"            time.sleep(60)\n"
    result = study_wait_adapter(run + pause, ctl.check)
    assert study_wait_adapter(result, ctl.check) == result
    assert result == run + b"            receiver.study_wait(journal, REV, inputs)\n"
    for wrong in (pause, run, run + pause * 2, result + pause):
        with pytest.raises(ValueError, match="PAPER_ADAPTER_WAIT"):
            study_wait_adapter(wrong, ctl.check)


def test_idle_loop_wakes_for_mark_and_mail(monkeypatch, tmp_path):
    from contextlib import nullcontext

    p, ops = timed_plan()
    c = SimpleNamespace(
        cfg=dict(operations=ops),
        p=p,
        schedule=termine.calendar(p, ops, timeout=2),
        directory=SimpleNamespace(inbox=tmp_path, owner=tmp_path),
    )
    row = c.schedule[0]
    now = [0.0]
    start = row["first_ns"] - 4 * NS

    def sleep(seconds):
        assert seconds > 0
        now[0] = round((now[0] + seconds) * NS) / NS

    monkeypatch.setattr(
        empfang,
        "time",
        SimpleNamespace(
            sleep=sleep, monotonic=lambda: now[0], time_ns=lambda: start + round(now[0] * NS)
        ),
    )
    monkeypatch.setattr(studien, "enrollment", lambda *a: c)
    monkeypatch.setattr(manual, "BASE", tmp_path)
    monkeypatch.setattr(ctl, "work_section", lambda *a, **kw: nullcontext())

    def message(seconds):
        sleep(min(0.01, seconds))

    monkeypatch.setattr(empfang, "mailbox_wait", lambda *a: nullcontext(message))
    steps = iter(["SHADOW_BIND", "SHADOW_COMMIT", "PAPER_EVENT"])
    state = [next(steps)]
    c.snapshot = lambda: dict(step=state[0], task=dict(block=0, slot=4, end_ns=start + 8000 * NS))
    calls = []

    def record(*args):
        calls.append((state[0], now[0]))
        state[0] = next(steps)

    monkeypatch.setattr(empfang, "turn", record)
    with host.BackgroundSlots() as pool:
        empfang.wait(SimpleNamespace(root=tmp_path / "receiver"), "rev", pool)
    assert calls[0] == ("SHADOW_BIND", 4)
    assert calls[1][0] == "SHADOW_COMMIT" and 4 < calls[1][1] < 4.1
    assert now == [60]


@pytest.mark.parametrize("state", ["QUEUED", "PREPARING", "STARTING", "UNCERTAIN", "RETURNED"])
def test_elapsed_work_never_relaunches_a_starter(tmp_path, state):
    import fcntl

    run = d.journal.Run(d.journal.RESEARCH_BASE + 1, "a" * 40, 100, 1)
    events = []
    queue = SimpleNamespace(
        root=tmp_path,
        job=lambda *a: {"state": state},
        change=lambda *a, **kw: events.append((a, kw)),
    )
    with (tmp_path / "slot-5.lock").open("ab") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        host.expire_preparation(queue, run, 5)
        assert not events
    host.expire_preparation(queue, run, 5)
    assert events == (
        [((run, 5, state, "EXPIRED"), dict(reason="STUDY_START_EXPIRED"))]
        if state in ("QUEUED", "PREPARING")
        else []
    )


@pytest.mark.parametrize("point", [-1, 0, 1])
def test_last_instant_before_commit_and_starter(monkeypatch, point):
    run = d.journal.Run(d.journal.RESEARCH_BASE + 1, "a" * 40, 100, 1)
    monkeypatch.setattr(ctl, "paused", lambda: False)
    monkeypatch.setattr(d.journal, "time", SimpleNamespace(time_ns=lambda: 101 * NS + point))
    permit = d.sealed(
        dict(session=run.session(5), checked_ns=100 * NS, latest_ns=101 * NS, authority="NONE")
    )
    if point == 1:
        with pytest.raises(ValueError, match="STUDY_START_EXPIRED"):
            d.journal.check_study_start(run, 5, permit)
    else:
        d.journal.check_study_start(run, 5, permit)
    monkeypatch.setattr(ctl, "paused", lambda: True)
    with pytest.raises(ValueError, match="STUDY_START_EXPIRED"):
        d.journal.check_study_start(run, 5, permit)


@pytest.mark.parametrize("kind", ["RECEIVE", "VERIFY"])
@pytest.mark.parametrize("version", [2, 3])
def test_review_defers_only_a_moved_original_request(tmp_path, monkeypatch, kind, version):
    from tests.ops import test_autonomy_operations_v1 as operations

    if version == 2:
        # Bind the original V2 archive before the program is signed.
        series = operations.fixture.SignedSeries
        enroll = series.enroll

        def older(self):
            spec = self.p["originals"]
            spec["schema"] = d.originals.VERSION
            spec.pop("shadow_bytes")
            spec.pop("finish_ns")
            return enroll(self)

        monkeypatch.setattr(series, "enroll", older)
    _, c, _ = operations._bound(tmp_path, monkeypatch, archive=True)
    bridge = pruefung.Bridge(c)
    current = bridge.head()
    old = digest(["earlier", current])
    bridge.notify(kind, old)

    def reject(*args):
        pytest.fail("stale request reached reviewer")

    with monkeypatch.context() as change:
        change.setattr(bridge, "head", lambda: old)
        assert bridge.review_once(reject) == "WAIT"
    assert bridge.head() == current
    assert bridge.review_once(reject) == "WAIT"
    assert c.directory.get("events", old, optional=True) is None
    with pytest.raises(ValueError, match="PEER_HEAD"):
        pruefung.peer.process(
            c.root,
            directory=c.directory,
            trusted=c.key,
            expected=old,
            kind=kind,
            sign_reviewer=reject,
        )


def test_prospective_pair_through_host_with_busy_producer(
    tmp_path,
    monkeypatch,
    poll,
    local,
    study_workers,  # noqa: F811
):
    overrides, started = study_workers
    overrides["serve('producer')"] = (
        "from tests.ops.test_study_capacity_concurrency_v1 import _busy_producer; _busy_producer()"
    )
    d.run_delivery(tmp_path, monkeypatch, poll, local, "regular", Prospective)
    assert started == ["serve('producer')"]


def _follow_to_witness(s, proof):
    """Continue the same signed v2 campaign with new data, not a second parent fixture."""
    from copy import deepcopy
    from scripts.ops.autonomy_control_v1 import folge

    # Return the two existing key holders from continuous Paper work to stepped Shadow input.
    assert s.review(rejoin=True) == s.produce(rejoin=True) == "IDLE"
    req = Path(s.cfg["requests"])

    def reopen():
        return studien.Campaign(s.cfg, s.queue.root)

    assert proof["followup"] == "WAIT_ORIGINAL_WINDOWS"
    (original,) = (req / "followup").glob("*.json")
    raw = original.read_bytes()
    demand = json.loads(raw)["value"]
    parent, report = s.key, proof["research"]
    n = demand["requirements"]["total"]
    assert demand["report"] == report["sha256"] and demand["study"] == parent
    assert demand["suitability"] == proof["acceptance"]["body"]["suitability"]
    balance = demand["balance"]
    assert balance == proof["acceptance"]["body"]["balance"]
    assert balance["missing"] == [dict(regime="early", side="LONG", blocks=0)]
    assert balance["turn_targets"][1] == dict(regime="early", side="SHORT", blocks=1)
    assert balance["pairs"] == balance["opportunities"] == balance["credited"] == 1
    assert balance["unknown"] == 0 and not balance["unconfirmed"]
    assert balance["windows"][1]["opportunity"]["status"] == "EXPIRED_UNSTARTED"
    assert all(r["opportunity"]["status"] == "NOT_REACHED" for r in balance["windows"][2:])
    assert len(balance["windows"]) == 31 and balance["windows"][0]["primary"]["index"] == 0
    assert 0 < n <= s.cfg["max_blocks"]
    assert reopen().progress()["followup"] == "WAIT_ORIGINAL_WINDOWS"
    # No extra demand on restart, even if a single receipt has gone missing.
    for p in req.glob("*.json"):
        if json.loads(p.read_bytes()).get("body", {}).get("status") != "OBSERVED":
            continue
        offline = p.rename(p.with_suffix(".offline"))
        try:
            with pytest.raises(ValueError, match="STUDY_DELIVERY_UNVERIFIED"):
                reopen().progress()
        finally:
            offline.rename(p)
    assert original.read_bytes() == raw and list((req / "followup").glob("*.json")) == [original]
    assert not list((req / "next").iterdir())
    # All dates and partition ids are fresh. No override of the research allocation.
    base = d.T5 + 32 * 16000
    now = d.T5 + 8401
    s.advance_clock(now)
    draft = deepcopy(s.p)
    draft.pop("purpose")
    draft["family"] = digest(["new", parent])
    r = draft["request"]
    r["issued_ns"] = now * NS
    end = r["expiry_ns"] = (base + n * 16000) * NS
    w = d.fixture.window
    r["windows"] = []
    draft["calendar"] = []
    for i in range(n):
        t = base + 16000 * i
        r["windows"].append(dict(w(1001 + 2 * i, t), start_ns=(t - 4) * NS, end_ns=(t + 7440) * NS))
        shadow = dict(w(1000 + 2 * i, t), start_ns=(t - 7601) * NS, end_ns=(t - 200) * NS)
        draft["calendar"].append(dict(shadow=shadow, funding_due=t + 1135, end=t + d.PAPER_SECONDS))
    terms = s.d.get("guarantees", s.rule["guarantee"])["terms"]["body"]
    replacement = d.sealed(dict(terms, coverage=dict(terms["coverage"], through_ns=end)))
    ref = replacement["sha256"]
    rule = d.sealed(dict(s.rule, through_ns=end, guarantee=ref))
    draft["rule"] = rule["sha256"]
    s.issue("rules", draft["rule"], rule)
    s.issue("guarantees", ref, dict(status="VALID", terms=replacement))
    s.issue("drafts", original.stem, dict(demand=digest(demand), draft=draft))
    assert reopen().progress()["followup"] == "WAIT_MANDATE"
    (packet,) = (req / "approval").iterdir()
    child = json.loads(packet.read_bytes())["value"]
    key = digest(child)
    assert key != parent and child["research_parent"] == folge.research.parent(
        s.p, proof["head"], report
    )
    assert child["originals"]["measurement"] == s.p["originals"]["measurement"]
    s.issue("programs", key, d.sealed(child))
    s.issue(
        "orders",
        key,
        dict(s.order, study=key, reviewer=child["reviewer"], issued_ns=now * NS, through_ns=end),
    )
    status = dict(s.status, terms=ref, study=key, known_ns=now * NS, expires_ns=end)
    s.issue("status", key, status)
    assert reopen().progress()["followup"] == "WAIT_COVERAGE"
    s.issue(
        "coverage",
        ref,
        dict(s.coverage, terms=ref, limits=replacement["body"]["coverage"], through_ns=end),
    )
    cp = Path(s.cfg["checkpoints"])

    def renew(k, st, at, until):
        row = dict(study=k, digest=digest(st), at_ns=at * NS, expires_ns=until)
        ctl.dump(cp / (k + ".json"), s.d.wrap("checkpoints", k, row, s.sign("assessor")))

    renew(key, status, now, end)
    assert reopen().progress()["step"] == "REGISTER"
    s.advance_clock(now + 1)
    assert reopen().progress()["step"] == "SHADOW_BIND"
    s.c = reopen()
    assert s.c.key == key
    with d.ctl.store.reader(s.root) as db:
        assert db.execute(
            "SELECT study FROM used_v1 WHERE kind='followup' AND value=?", (report["sha256"],)
        ).fetchall() == [(key,)]
    s.p, s.key, s.latest = child, key, digest(status)
    s.ack = s.c.snapshot()
    s.head = s.ack["head"]
    start = base - 7600
    s.advance_clock(start - 10)
    renew(key, status, start - 10, end)
    job = d.journal.Run(125, s.cfg["revision"], start, 1)
    s.shadow_ranks = d.ranked_shadow(s.queue, job, return_host=True)
    s.mp.setattr(d, "T4", start)
    # A new exit must have a distinct producer input, even for the same instrument.
    from tests.trading.master_v2 import test_double_play_entry_exit_policy_v0 as inputs

    with s.mp.context() as patch:
        patch.setattr(inputs, "_EPOCH", 45)
        patch.setattr(inputs, "_CONTEXT_REF", "trading-context-epoch-45")
        s.new_shadow(job)
    assert s.bridges == [4, 5, 4]
    assert s.decision["study"] == key
    assert s.bindings["design"]["study"] == key and s.bindings["design"]["previous"]
    assert s.bindings["classification"]["study"] == parent
    assert s.decision["parent"] == parent and s.decision["target"] == (start + 82) * NS
    assert s.decision["session"] == s.runs[-1].session(4) != s.runs[0].session(4)
    reader = reopen()
    assert reader.snapshot()["head"] == s.head
    assert reader.directory.get("witnesses", s.child_witness["head"]) == s.child_witness
    print("v2 successor", parent, key, n, s.child_witness["head"])
    assert original.read_bytes() == raw


@pytest.mark.parametrize("successor", [False, True])
def test_prospective_pair_through_host_independent_supplier(
    tmp_path, monkeypatch, poll, local, successor
):
    from nacl.signing import SigningKey
    from scripts.ops.autonomy_control_v1 import quelle, betrieb, rollen
    from src.ops.filegate_recovery_authority_v1 import _signed
    from src.experiments.double_play_comparison_lock_v1 import encode

    m = messung.m

    class Original(Prospective):
        def start(self, run):
            self.test_clock = run.clock
            super().start(run)

        def install(self, c, q, *args):
            if successor:
                for name in ("capacity", "next", "followup", "approval"):
                    (Path(c.cfg["requests"]) / name).mkdir(mode=0o700)
                store = q.root.parent / "child-learning"
                store.mkdir(mode=0o700)
                self.cfg.update(
                    followups=True, learning_store=str(store), scope=None, max_blocks=512
                )
            return super().install(c, q, *args)

        def configure_originals(self, spec):
            frame.Regular.configure_originals(self, spec)
            self.test_clock[0] = 30000
            self.p["request"]["issued_ns"] = self.order["issued_ns"] = 30000 * NS
            if successor:
                # A separate synthetic economic design, fixed before registration.
                for name in ("candidate", "delta"):
                    self.p["request"]["economics"][name].update(
                        gain="1000", contribution_limit="500", probability_limit=".1"
                    )
            self.origin_key = SigningKey.generate()
            self.partners = {k: SigningKey.generate() for k in m.supplier.PARTNERS}
            o = self.p["originals"]
            config = dict(
                schema=m.supplier.VERSION,
                uncertainty_ns=1000,
                source_key=bytes(self.origin_key.verify_key).hex(),
                partners={k: bytes(v.verify_key).hex() for k, v in self.partners.items()},
                methods={
                    k: digest(["synthetic", k])
                    for k in ("phase", "stationarity_basis", "dependence_basis", "finality")
                },
            )
            o["measurement"] = config
            refs = {}
            rev = self.profile["repository_sha"]
            from scripts.ops.autonomy_control_v1 import eignung

            self.qualification = dict(
                environment=eignung.environment(self.d.receiver),
                archives={},
                minimum_bytes=9000000,
                horizon_seconds=60,
                session_extra_bytes=1000000,
                minimum_pairs=1,
                minimum_windows=1,
                minimum_decisions=1,
                reached_ppm=30000,
                delivery_ppm=1000000,
                yield_ppm=30000 if successor else 1000000,
            )
            for i, (mode, times) in enumerate(observations().items(), 1):
                # Generated times, archive fingerprints and sample limits, never measurements.
                archive = self.d.receiver.parent / ("archive-" + mode)
                archive.mkdir()
                evidence = archive / "evidence"
                evidence.mkdir()
                inputs = archive / "swap-public-facts"
                inputs.mkdir()
                (inputs / "mark.json").write_bytes(encode(dict(mode=mode)))
                for ledger, size in zip(eignung.LEDGERS, (5000000, 4000000, 1000000 - i + 1)):
                    with (evidence / ledger).open("wb") as stream:
                        stream.write(mode.encode())
                        stream.truncate(size)
                files = eignung.inventory(archive, workload=True)
                self.qualification["archives"][mode] = files
                dispatch = times["dispatch"]["started"]
                times["shadow_commit"] = {
                    k: v + dispatch - 1 for k, v in times["shadow_commit"].items()
                }
                times["shadow_finish"] = {
                    k: v + dispatch - 1 + d.journal.DURATION * NS
                    for k, v in times["shadow_finish"].items()
                }
                base = i * 10000 * NS
                run = digest(mode)
                events = [
                    dict(
                        run=run,
                        phase=k,
                        boundary=b,
                        at_ns=t + base,
                    )
                    for k, points in times.items()
                    for b, t in points.items()
                ]
                row = dict(
                    schema="study.load.events.v1",
                    session_extra_bytes=self.qualification["session_extra_bytes"],
                    shadow_bytes=o["shadow_bytes"],
                    minimum_bytes=self.qualification["minimum_bytes"],
                    revision=rev,
                    timeout_ns=15 * NS,
                    mode=mode,
                    id=run,
                    events=events,
                    archive=digest(files),
                    environment=self.qualification["environment"],
                    process_ns=base,
                    known_ns=base + 7210 * NS,
                    bytes=files["bytes"],
                    clock="UTC_NS",
                    authority="NONE",
                    trust=self.d.identity,
                )
                if i == 1:
                    row.update(prior_reads=0, cold_reader=True)
                else:
                    row.update(
                        parallel=dict(start_ns=base, end_ns=base + 7210 * NS, id=digest("parallel"))
                    )
                params = dict(
                    revision=rev,
                    timeout=15,
                    shadow_bytes=o["shadow_bytes"],
                    packet_bytes=o["packet_bytes"],
                )
                if i == 1:
                    (evidence / "extra").write_bytes(b"x")
                    over = eignung.inventory(archive, workload=True)
                    oversized = dict(row, archive=digest(over), bytes=over["bytes"])
                    with pytest.raises(ValueError, match="STUDY_LOAD_INTAKE"):
                        rollen.receive_load(
                            self.d,
                            config,
                            _signed(oversized, self.partners["benchmark"]),
                            archive,
                            **params,
                        )
                    (evidence / "extra").unlink()
                refs[mode], checked = rollen.receive_load(
                    self.d, config, _signed(row, self.partners["benchmark"]), archive, **params
                )
                assert checked == files
            source = rollen.supply_load(self.d, config, refs, self.external, **params)
            key = rollen.qualify_load(self.d, config, source, self.sign("assessor"), **params)
            o.update(timing=contract(key), finish_ns=20 * NS)

        def submit(self, role, scope, packet):
            (request,) = (
                r for r in rollen.requests(self.c, role, self.c.snapshot()) if r["scope"] == scope
            )

            def permit(name, key, revision):
                return (name, key, revision) == (role, self.key, self.cfg["revision"])

            if not getattr(self, "tested_partner", False):
                self.tested_partner = True
                target = self.d.owner / "measurements" / (digest(scope) + ".json")
                with pytest.raises(ValueError, match="STUDY_PARTNER_STALE"):
                    rollen.deliver(
                        self.c, role, dict(request, head=digest("stale")), packet, permit
                    )
                replies = iter([True, False])
                with pytest.raises(ValueError, match="STUDY_PARTNER_PAUSED"):
                    rollen.deliver(self.c, role, request, packet, lambda *_: next(replies))
                with pytest.raises(ValueError):
                    rollen.deliver(
                        self.c,
                        role,
                        request,
                        _signed(packet["body"], self.partners["benchmark"]),
                        permit,
                    )
                with pytest.raises(ValueError, match="STUDY_PARTNER_FACT"):
                    rollen.deliver(
                        self.c,
                        role,
                        request,
                        _signed(
                            dict(packet["body"], known_ns=m.registration.time_ns() + 1),
                            self.partners[role],
                        ),
                        permit,
                    )
                assert not target.exists()

                class Done:
                    def is_set(self):
                        return target.exists()

                    def wait(self, _):
                        assert target.exists()

                def answer(r):
                    assert r == request
                    return packet

                assert (
                    rollen.run(
                        self.cfg["revision"],
                        self.key,
                        role,
                        permitted=permit,
                        exchange=answer,
                        stop=Done(),
                    )
                    == "STOPPED"
                )
                assert target.exists()
            if scope["component"] == "finality":
                body = packet["body"]
                wrong = dict(body, value=dict(body["value"], method_id=digest("unapproved")))
                with pytest.raises(ValueError, match="STUDY_PARTNER_METHOD"):
                    rollen.deliver(
                        self.c, role, request, _signed(wrong, self.partners[role]), permit
                    )
            from scripts.ops.autonomy_control_v1 import gegenstelle
            from concurrent.futures import ThreadPoolExecutor
            import socket

            private = tmp_path.resolve() / ("peer-" + role)
            private.mkdir(mode=0o700, exist_ok=True)
            if not hasattr(self, "bindings"):
                self.bindings = {}
            old = self.bindings.get(role)
            if not old or old["study"] != self.key:
                current = gegenstelle.binding(
                    self.c,
                    role,
                    self.p["request"]["expiry_ns"],
                    previous=digest(old) if old else None,
                )
                self.bindings[role] = current
            active = self.bindings[role]

            def provide(b, action, query):
                assert b == active and action == "FACT" and query == request
                return packet

            local, remote = socket.socketpair()
            with remote, ThreadPoolExecutor(max_workers=1) as pool:
                worker = pool.submit(
                    gegenstelle.serve,
                    remote,
                    private,
                    active,
                    permitted=lambda b: b == active and b["study"] == self.key,
                    resolve=provide,
                    clock=m.registration.time_ns,
                )
                with local:
                    granted, exchange = rollen.channel(local, self.cfg["revision"], self.key, role)
                    assert granted(role, self.key, self.cfg["revision"])
                    actual = exchange(request)
                    assert actual == packet
                    assert rollen.deliver(self.c, role, request, actual, granted) == digest(scope)
                assert worker.result() == "STOPPED"

        def put_external(self, kind, session, data):
            ack = self.c.snapshot()
            address = m.address(self.p, ack["task"], kind, session)
            now = m.registration.time_ns()

            def emit(name, role, value):
                scope = m.supplier.scope(self.d, self.p, address, name)
                body = dict(scope, value=value, known_ns=now)
                packet = _signed(body, self.partners[role])
                if kind == "protection":
                    self.safety = (role, scope, packet)
                else:
                    self.submit(role, scope, packet)

            if kind == "basis":
                for k, v in data.items():
                    emit(k, "design", v)
            elif kind == "phase":
                fields = {"phase", "stationarity_basis", "dependence_basis"}
                for k in fields:
                    emit(k, "classification", data[k])
                emit(
                    "classification",
                    "classification",
                    {k: v for k, v in data.items() if k not in fields},
                )
            elif kind == "decision":
                raise AssertionError("decision must come from host")
            elif kind == "protection":
                emit("reference", "safety", data["reference"])
            else:
                meta = dict(data)
                meta.pop("sequence")
                emit(
                    "finality",
                    "finality",
                    dict(
                        meta,
                        method_id=digest(["synthetic", "finality"]),
                        event_ns=data["valid_until_ns"] - 2 * NS,
                    ),
                )
            if kind == "protection":
                self.pending_safety = address
            else:
                self.deliver(kind, address)

        def turn(self, kind):
            if kind == "protection":
                self.submit(*self.safety)
                self.deliver(kind, self.pending_safety)
            super().turn(kind)

        def measure_input(self, kind, session, value):
            if kind != "decision":
                return super().measure_input(kind, session, value)
            task = self.c.snapshot()["task"]
            address = m.address(self.p, task, kind, session)
            # Independent test partners provide terms and forecasts, never the observation.
            t = d.T4
            from scripts.ops.scheduled_test_slots_v1.shadow_evidence import shadow_evidence

            root = shadow_evidence(self.d.receiver / session, 4)
            ref, _ = m.supplier.first_exit(root, self.p["originals"]["shadow_bytes"], session)
            packet = dict(
                session=session,
                decision=ref,
                instrument=self.symbol,
                currency="USDT",
                observed=t + 20,
                funding_deadline=t + 100,
            )
            basis = m.origin.fetch(self.d, self.p, task, "basis")
            for name, role, record in [
                (
                    "comparison",
                    "design",
                    dict(
                        currency="USDT",
                        decision=ref,
                        funding_deadline=t + 100,
                        fill_cutoff=t + 22,
                        status="COMMON_EXIT",
                        divergence=None,
                        old="-1",
                        target="1",
                    ),
                ),
                (
                    "forecast",
                    "forecast",
                    dict(
                        packet=m.origin.lock.owner.digest(packet),
                        currency="USDT",
                        training_known_at=4,
                        frozen_at=t + 20,
                        expected_net_quote="-0.4",
                        horizon_seconds=60,
                        candidate=digest("candidate"),
                    ),
                ),
                (
                    "response",
                    "guard",
                    dict(
                        active=True,
                        answer="STOP",
                        key=digest([basis["order"]["sha256"], session, ref]),
                        source="guard",
                        known=(t + 19) * NS,
                        expires=(t + 21) * NS,
                    ),
                ),
            ]:
                scope = m.supplier.scope(self.d, self.p, address, name)
                body = dict(scope, value=record, known_ns=m.registration.time_ns())
                packet = _signed(body, self.partners[role])
                self.submit(role, scope, packet)
            self.deliver(kind, address)
            self.turn(kind)

        def deliver(self, kind, address):
            path = self.d.owner / "measurements" / (address + ".json")
            target = Path(self.cfg["requests"]) / (
                digest(["study.delivery.v2", address, "OBSERVED"]) + ".json"
            )
            assert not path.exists()
            now = m.registration.time_ns()
            if kind == "basis" and self.c.snapshot()["task"]["slot"] == 4 and not self.runs:
                assert quelle.alerts(self.c, now) == {
                    "STUDY_SUPPLIER_UNVERIFIED",
                    "STUDY_ASSESSOR_UNVERIFIED",
                }
                assert quelle.progress(self.c, self.c.snapshot(), now) == {
                    "STUDY_SOURCE_MISSING_BASIS"
                }
            from time import monotonic

            end = monotonic() + 15

            class Stop:
                def is_set(self):
                    assert monotonic() < end, kind
                    return target.exists()

                def wait(self, delay):
                    assert target.exists(), kind
                    return True

            def permitted(role, key, rev):
                return (role, key, rev) == ("supplier", self.key, self.cfg["revision"])

            if kind == "basis" and not self.runs:
                # The isolated release pins this checkout and the real host adapter.
                assert (
                    rollen.run(
                        self.cfg["revision"],
                        self.key,
                        "supplier",
                        permitted=permitted,
                        exchange=self.external,
                        stop=Stop(),
                    )
                    == "STOPPED"
                )
            else:
                assert (
                    betrieb.supervise_role(self.c, "supplier", self.external, permitted, Stop())
                    == "STOPPED"
                )
            first = path.read_bytes()
            assert m.market.decode(first)["body"]["proofs"]
            report = target.read_bytes()
            assert "STUDY_ASSESSMENT_PENDING_" + kind.upper() in quelle.progress(
                self.c, self.c.snapshot(), now
            )
            target.unlink()

            def forbidden(_):
                pytest.fail("A lost supplier receipt is not a measurement")

            assert messung.once(self.c, forbidden) == "WAIT"
            assert quelle.once(self.c, self.external) in m.INPUTS
            assert path.read_bytes() == first and target.read_bytes() == report
            assert encode(m.market.decode(first)) == first
            if not hasattr(self, "inputs"):
                self.inputs = {}
            self.inputs[kind] = path

    d.run_delivery(tmp_path, monkeypatch, poll, local, "regular", Original)


def test_prospective_pair_through_host_arrivals(tmp_path, monkeypatch, poll, local):
    """Publish exactly inside the first source read. The running assessor must rediscover it."""
    from unittest.mock import patch

    m = messung.m
    arrivals = []

    class Racing(Prospective):
        def put_external(self, kind, session, data):
            self.pending = (kind, session, data)

        def turn(self, kind):
            ack = self.c.snapshot()
            item, session, data = self.pending
            assert item == kind
            key = m.address(self.p, ack["task"], kind, session)
            read = m.upstream
            now = m.registration.time_ns()
            clock = [now - 1]
            turns = []

            def inject(directory, program, address):
                if address == key and clock[0] < now:
                    clock[0] = now
                    super(Racing, self).put_external(kind, session, data)
                    arrivals.append((kind, ack["task"]["slot"]))
                return read(directory, program, address)

            original = messung.once

            def measured(c, sign):
                value = original(c, sign)
                turns.append(value)
                return value

            with (
                patch.object(m.registration, "time_ns", lambda: clock[0]),
                patch.object(m, "upstream", inject),
                patch.object(messung, "once", measured),
            ):
                super().turn(kind)
            assert turns == ["WAIT", kind]
            with pytest.raises(m.LaterSource):
                m.document(self.d, self.p, ack["task"], kind, session, now - 1)

    d.run_delivery(tmp_path, monkeypatch, poll, local, "regular", Racing)
    assert arrivals == [
        ("basis", 4),
        ("decision", 4),
        ("protection", 4),
        ("start", 4),
        ("target", 4),
        ("basis", 5),
        ("phase", None),
    ]


def _rehearse(s, c):
    """Replay the pre-mandate handoff before the fixture admits or reserves a study."""
    from scripts.ops.autonomy_control_v1 import vorbereitung as v, rollenplan, messauftrag
    from src.ops.filegate_recovery_authority_v1 import _signed
    from src.experiments.double_play_comparison_lock_v1 import encode
    from unittest.mock import patch

    root = c.directory.receiver.parent
    unused = root / "unregistered"
    unused.mkdir(mode=0o700)
    c = studien.Campaign(dict(c.cfg, root=str(unused)), c.directory.receiver)
    q = s.qualification
    o = c.p["originals"]
    roster = {
        r: {k: digest([r, k]) for k in ("operator", "principal", "service", "home", "revocation")}
        for r in rollenplan.NAMES
    }
    limits = dict(
        minimum_bytes=q["minimum_bytes"],
        shadow_bytes=o["shadow_bytes"],
        session_extra_bytes=q["session_extra_bytes"],
        guard_ns=o["timing"]["guard_ns"],
        from_ns=1,
        timeout=15,
        packet_bytes=o["packet_bytes"],
    )
    request = dict(
        revision=c.cfg["revision"],
        package=digest("inactive"),
        owner=c.cfg["owner"],
        inbox=c.cfg["inbox"],
        keys=c.cfg["keys"],
        max_blocks=c.cfg["max_blocks"],
        roster=roster,
        draft=v.frozen(c.p),
        limits=limits,
        thresholds={
            k: q[k]
            for k in (
                "minimum_windows",
                "minimum_pairs",
                "minimum_decisions",
                "reached_ppm",
                "delivery_ppm",
                "yield_ppm",
            )
        },
    )
    now = messung.m.registration.time_ns()
    with patch.object(messauftrag, "source", lambda: s.source):
        prepared, _ = v.prepare(request, c.directory.receiver, 1)
        assert prepared["reasons"] == ["SIDE_HISTORY"]
        assert prepared["development"]["needs"]["total"] == 123
        for mode in ("cold", "concurrent"):
            (root / ("archive-" + mode)).rename(root / mode)
        try:
            result = v.audit(request, c, prepared, root, now)
            assert result["reasons"] == ["SIDE_HISTORY"] and "bindings" not in result
            assert result["child_lower_bound"] == 123 and result["min_reached"] == 1
            assert len(prepared["roles"]) == 13 and result["loads"]["archives"] == q["archives"]
            assert not (c.root / "study-v1.sqlite").exists()
            assert not (Path(c.cfg["operations"]["budget"]) / "allocations.json").exists()
            with pytest.raises(ValueError, match="PLAN_CHANGED"):
                v.audit(dict(request, max_blocks=100), c, prepared, root, now)
            assert len(rollenplan.peers(c, now + NS)) == 10
        finally:
            for mode in ("cold", "concurrent"):
                (root / mode).rename(root / ("archive-" + mode))
