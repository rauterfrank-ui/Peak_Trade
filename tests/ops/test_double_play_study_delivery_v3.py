"""Local study acceptance. Synthetic sessions and keys, real original readers."""

import json
from dataclasses import replace
from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace

import pytest

from scripts.ops.autonomy_control_v1 import pruefung, studien, termine
from scripts.ops.scheduled_test_slots_v1 import host, journal
from src.experiments import double_play_study_control_v1 as ctl
from src.experiments import double_play_study_originals_v2 as originals
from src.experiments import double_play_study_paper_v1 as paper
from src.experiments import double_play_study_provenance_v3 as v
from src.experiments.double_play_comparison_lock_v1 import digest, sealed
from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1 import (
    bundle_verifier_v1 as verifier,
)
from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1 import (
    wallclock_evidence_v1 as writers,
)
from tests.ops import _study_delivery_workers_v3 as workers
from tests.ops import test_double_play_independent_study_v1 as fixture
from tests.ops import test_double_play_study_paper_v1 as signed
from tests.ops import test_double_play_study_provenance_v3 as source
from tests.ops import test_scheduled_test_slots_v1 as schedule
from tests.ops.test_double_play_study_originals_v2 import (  # noqa: F401
    approved,
    env,
    job,
    local,
    matching_contract_grid,
    owner,
    policy,
    poll,
    queued_job,
    save,
)

NS = 10**9
pytestmark = pytest.mark.usefixtures("n1_path_reservation", "matching_contract_grid")


def session_bundle(q, cfg, start):
    session = cfg["session_id"]
    home = q.root / session
    evidence = home / "sources" / "shadow" / session / "evidence"
    evidence.mkdir(parents=True)
    a = originals.ranked.read_ranked_run_slot_v1(cfg)
    assignment = a.reference()
    revision = cfg["n5_source"]["repository_sha"]
    symbol = cfg["native_instrument_id"]
    adm = dict(
        occupancy=assignment,
        selection_digest=a.selection.integrity_digest,
        selection_root=str(a.selection_root),
        ranking_root=cfg["n5_source"]["ranking_root"],
        universe_root=cfg["n5_source"]["universe_root"],
    )
    profile = dict(
        cfg,
        slot4_position_binding=dict(session_id=session, assignment=assignment),
        shadow_entry_admission=adm,
    )
    (home / "slot-gebunden.json").write_bytes(v.encode(profile))
    writer = writers.WallclockEvidenceWriterV1(evidence)
    writer.ensure_append_files()
    component = verifier.ranked_shadow_component_v1(session, revision, assignment)
    manifest = dict(
        session_id=session,
        lane_id="LANE_4",
        n5_assignment=assignment,
        venue_instrument_id=symbol,
        canonical_instrument_id=cfg["canonical_instrument_id"],
        mapping_digest=digest(assignment),
        capability_id=verifier.CAPABILITY_ID,
        execution_class=verifier.EXECUTION_CLASS_ANALYTICAL,
        paper_execution=False,
        book_receive_clock="unix_seconds",
        ranked_shadow_component=component,
    )
    writer.write_immutable_text("repo_sha.txt", revision)
    writer.write_immutable_json("session_manifest.json", manifest)
    writer.write_immutable_json(
        "venue_instrument_binding.json",
        dict(
            manifest,
            mapping_source="I17_SHADOW_LANE_4_INSTRUMENT_SCOPE",
            instrument_type="SWAP",
            contract_family="linear_perpetual",
            settlement_currency="USDT",
        ),
    )
    writer.write_immutable_json(
        "prereg.json",
        dict(
            session_id=session,
            expected_repository_sha=revision,
            instrument_allowlist=[symbol],
            strategy_component_identities=[component],
        ),
    )
    writer.write_immutable_json(
        "planned_actual_timestamps.json",
        dict(started_wall=start, planned_duration_seconds=7200, expires_at=start + 7400),
    )
    return writer


def capture(writer, cfg, sec):
    root = writer.evidence_root
    ref, origin = source.capture_exit(root, cfg, sec)
    cycle = owner.read(root / "bridge_cycle_ledger.jsonl")
    quote = owner.read(root / "market_data_sequence.jsonl")
    manifest = owner.read(root / "session_manifest.json")
    fields = next(
        json.loads(line)["payload"]["producer_input_fields"]
        for line in (root / "ddo_ledger_v0.jsonl").read_text().splitlines()
        if "producer_input_fields" in json.loads(line)["payload"]
    )
    basis = verifier.build_explicit_mid_price_basis_v2(
        mid_price=98.0,
        event_ts_unix=float(sec - 2),
        receive_ts_unix=float(sec - 1),
        price_field="markPx",
        bid_px=97,
        ask_px=99,
        quote_source="public_book",
    )
    cycle.update(
        cycle_index=1,
        terminal_outcome_class="EXIT_INTENT_NO_FILL",
        decision_outcome="exit",
        market_data_reference=basis.market_data_reference,
        price_basis=basis.to_dict(),
        cap65_exit_producers=dict(time_exit=fields["time_exit_signal"]),
    )
    cycle["shadow_decision_timing"]["decision_cycle_ts_unix"] = sec
    quote.update(
        mid_price=98.0,
        receive_ts_unix=sec - 1,
        mapping_digest=manifest["mapping_digest"],
        mark_price_field="markPx",
        mark_price_endpoint="/api/v5/public/mark-price",
    )
    quote["price_basis_quote"].update(
        acquired_at_utc=datetime.fromtimestamp(sec - 1, timezone.utc).isoformat()
    )
    for name, row in (("bridge_cycle_ledger.jsonl", cycle), ("market_data_sequence.jsonl", quote)):
        (root / name).write_bytes(v.encode(row) + b"\n")
    return ref, origin


def close(writer, ref, count):
    writer.write_immutable_json("observation_cycle_counters.json", dict(cycle_count=count))
    writer.finalize(verdict=writers.TerminalVerdict.PASS, incomplete=False)
    read = verifier.verify_wallclock_evidence_bundle_v1
    result = read(evidence_root=writer.evidence_root, select_shadow_decision_ref=ref)
    assert result.verified and result.typed_ddo_requirement_met, result.to_dict()
    assert result.selected_shadow_decision["decision_event_ref"] == ref
    assert not read(
        evidence_root=writer.evidence_root, select_shadow_decision_ref=ref + "0"
    ).selected_shadow_decision


T5 = schedule.NOW + 65
T4 = T5 - 7600
PAPER_SECONDS = 7196


def ranked_shadow(q, run, *, return_host=False):
    # Independent earlier N5 epoch. Rotate the universe order before ranking.
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(schedule, "NOW", run.created)
        patch.setattr(schedule.fixtures, "OBSERVED_UNIX", float(run.created))
        patch.setattr(schedule.fixtures, "SOURCE_EVENT", str((run.created - 100) * 1000))
        perp = schedule.fixtures._perp

        def instruments(name, *, base, **kw):
            base = {"AKE": "BTC", "BTC": "AKE"}.get(base, base)
            return perp(base + "-USDT-SWAP", base=base, **kw)

        patch.setattr(schedule.fixtures, "_perp", instruments)
        folder = q.root.parent / f"shadow-rank-{run.id}"
        folder.mkdir()
        ranks = schedule.approved.__wrapped__(SimpleNamespace(folder=folder))
    return ranks if return_host else host.selection(run, 4, ranks.sources(q))


class Delivery(signed.SignedSeries):
    via_host = False
    regular_writer = False

    def configure_originals(self, spec):
        pass

    def enroll(self):
        # Synthetic accepted inputs at the study boundary. No historical run
        # or external operator credentials are used to create this program.
        profile = self.profile
        rev = profile["repository_sha"]
        spec = profile["contract"]
        self.symbol = symbol = spec["symbol"]
        currency = spec["quote_currency"]
        fee = profile["fee_rate"]
        self.source.update(revision=rev)
        b = self.p["development"]["body"]
        c = b["spec"]["contract"]
        c.update(instrument=symbol, spec=digest(spec), currency=currency, taker=fee)
        costs = b["spec"]["terms"]["costs"] = dict(fixture.COSTS, taker=fee)
        pair = b["spec"]["pair"]
        pair.update(revision=rev)
        pair["compatibility"].update(
            instrument=symbol, spec=digest(spec), currency=currency, costs=digest(costs)
        )
        identity = dict(
            self.dev["body"]["identity"], pair=digest(pair), compatibility=pair["compatibility"]
        )
        self.dev = sealed(dict(self.dev["body"], identity=identity))
        b["completed"]["1"]["result"] = self.dev["sha256"]
        self.prior = sealed(dict(self.prior["body"], pair=digest(pair), shadow=self.dev["sha256"]))
        b["completed"]["2"]["result"] = self.prior["sha256"]
        self.p.update(development=sealed(b), source=digest(self.source), **source.strict())
        self.p["originals"].update(events=6, captures=10)
        self.configure_originals(spec)
        self.p["archive"] = signed.study.archive(
            self.a,
            "scheduled-102-s2",
            297,
            limits=("100000", "400000") if self.regular_writer else ("10", "50"),
            profile=dict(
                contract=spec,
                authority="NONE",
                fee_rate=fee,
                fee_model=profile["fee_model"],
                repository_sha=rev,
                binding=dict(
                    session_id="scheduled-102-s2",
                    fee_rate=fee,
                    venue_native_id=symbol,
                    environment="INTERNAL_SIMULATED_EXECUTION",
                ),
            ),
        )
        r = self.p["request"]
        expiry = (T5 + 31 * 16000) * NS
        r.update(
            contract=digest(c),
            instrument=symbol,
            currency=currency,
            model=digest(self.model),
            expiry_ns=expiry,
        )
        r["economics"].update(contract=digest(c), currency=currency, duration_ns=PAPER_SECONDS * NS)
        for i, (w, block) in enumerate(zip(r["windows"], self.p["calendar"], strict=True)):
            t = T5 + i * 16000
            w.update(start_ns=(t - 4) * NS, end_ns=(t + 7440) * NS)
            block.update(funding_due=t + 1135, end=t + PAPER_SECONDS)
            block["shadow"].update(start_ns=(t - 7601) * NS, end_ns=(t - 200) * NS)
        self.order.update(through_ns=expiry)
        self.rule.update(
            max_settlements=2,
            low="0.03",
            high="3",
            max_mark="3",
            through_ns=expiry,
            contract=digest(c),
            duration_ns=PAPER_SECONDS * NS,
            revision=rev,
            fee_model=profile["fee_model"],
        )
        terms = self.a.get("guarantees", self.rule.pop("guarantee"))["terms"]["body"]
        terms.update(coverage=dict(self.rule))
        terms["units"][1] = currency
        self.rule.update(guarantee=digest(terms))
        self.owner("guarantees", digest(terms), dict(status="VALID", terms=sealed(terms)))
        super().enroll()
        self.status.update(expires_ns=expiry)
        self.latest = digest(self.status)
        self.issue("status", self.key, self.status)


@pytest.mark.parametrize(
    "case", ["complete", "pressure", "training", "cutoff", "late", "late_book"]
)
def test_delivery(tmp_path, monkeypatch, poll, local, case):
    run_delivery(tmp_path, monkeypatch, poll, local, case, Delivery)


def run_delivery(tmp_path, monkeypatch, poll, local, case, scenario):
    x, folder, _, market, _ = poll
    profile = owner.read(x / "paper-profile.json")
    assert x.resolve().is_relative_to(tmp_path.resolve())
    old = x.parent.rename(tmp_path.resolve() / "fixture")
    q = journal.Journal(tmp_path.resolve() / "receiver" if scenario.via_host else x.parent)
    local.clock.now = T4 - 30
    q.initialize(3600)
    run = journal.Run(123, schedule.REV, T4, 1)
    ranks = ranked_shadow(q, run, return_host=True)
    cfg = host.selection(run, 4, ranks.sources(q))
    assert cfg["native_instrument_id"] == profile["contract"]["symbol"]
    root = tmp_path.resolve() / "study"
    root.mkdir()
    d = scenario(root, monkeypatch)
    with (
        workers.worker(d, "reviewer") as (reviewer, d.review),
        workers.worker(d, "producer") as (producer, d.produce),
    ):
        del d.signers["reviewer"], d.signers["producer"]
        d.d = source.trust.VerifiedDirectory(
            d.a.owner,
            q.root,
            d.a.inbox,
            keys=dict(d.d.keys, producer=producer, reviewer=reviewer),
            checkpoint=lambda _: d.latest,
        )
        d.a.receiver = q.root
        d.shadow_ranks = ranks
        d.case = case
        exercise(d, q, root, run, cfg, profile, monkeypatch, local, market, x, folder, old)


def exercise(d, q, root, run, cfg, profile, monkeypatch, local, market, x, folder, old):
    d.profile = profile
    sim = fixture.Run(monkeypatch, fixture.proof.__wrapped__())
    d.model = dict(version=v.online.initial(v.signal.METRIC, digest("scope")), method="persistence")
    sim.spec["model"] = digest(d.model)
    sim.start()
    sim.shadow(model=d.model)
    sim.account()
    d.dev = sim.results[1]
    d.prior = sim.results[2]
    d.start(sim)
    schedule_rows = termine.calendar(
        d.p, dict(signal="study_clock_v1", max_age_s=3600, delivery_s=1, preparation_s=1), timeout=2
    )
    assert len(schedule_rows) == 62
    assert schedule_rows[1]["selection_by_ns" if d.via_host else "start_by_ns"] == T5 * NS
    sim.clock[0] = max(300, sim.clock[0] + 1)
    assert d.tick()["step"] == "SHADOW_BIND"

    mail = root / "mail"
    for group in (
        "selection",
        "shadow",
        "producer",
        "frame",
        "VERIFY",
        "RECEIVE",
        "signatures",
        "completion",
    ):
        (mail / group).mkdir(parents=True)
    campaign = SimpleNamespace(
        directory=d.d,
        p=d.p,
        key=d.key,
        root=d.root,
        cfg=dict(revision=run.sha, requests=str(mail), timeout=2),
        snapshot=lambda: ctl.current(d.root, program=sealed(d.p), trusted=d.key, directory=d.d),
    )
    bridge = pruefung.Bridge(campaign)
    d.cfg = campaign.cfg

    def notify(kind, head):
        bridge.notify(kind, head)
        return d.review()

    def producer(body):
        return d.produce(proposal=body)

    d.exchange = signed.peer.Exchange(d.d, producer, notify, 10)

    def clock(t):
        local.clock.now = sim.clock[0] = t

    if d.via_host:
        d.install(campaign, q, monkeypatch, local, clock)

    def missing():
        head = d.head
        assert d.produce() == "WAIT_ORIGINAL"
        assert d.review() == (d.d.get("witnesses", head, optional=True) or "WAIT")
        assert d.d.get("events", head, optional=True) is None
        assert d.tick()["head"] == head
        assert not (d.d.inbox / (head + ".json")).exists()

    def advance(step):
        before = d.ack["sequence"]
        assert d.produce() == "PUBLISHED"
        assert d.produce() == "WAIT"
        receipt = d.review()
        if d.case == "complete":
            published = d.d.owner / "events" / (d.head + ".json")
            raw = published.read_bytes()
            published.unlink()
            assert d.review() == receipt and published.read_bytes() == raw
        assert receipt == d.review()
        if step == "SHADOW_OUTCOME" and d.case in ("receiver_boundary", "receiver_sleep"):
            campaign.advance = lambda expected: studien.Campaign.advance(campaign, expected)
            clock(T4 + (22 if d.case == "receiver_boundary" else 60))
            stopped = studien.Campaign.progress(campaign, recovery=True, polling=True)
            assert stopped["step"] == "STOP" and stopped["action"] == "INVALID_SHADOW_SIGNAL_WINDOW"
            assert campaign.snapshot()["head"] == stopped["head"]
            assert d.d.get("witnesses", stopped["head"], optional=True) is None
            return
        if d.via_host:
            d.progress(step)
        elif step == "SHADOW_OUTCOME" and d.case == "complete":
            workers.crash_commit(d)
            assert d.ack["step"] == step
        elif step == "SHADOW_OUTCOME" and d.case in ("cutoff", "late"):
            with monkeypatch.context() as patch:

                def overdue(kind, head):
                    bridge.notify(kind, head)
                    return d.review(now=d.ack["witness_before_ns"] + int(d.case == "late"))

                patch.setattr(d.exchange, "notify", overdue)
                with pytest.raises(ValueError, match="LATE"):
                    d.tick()
            assert d.d.get("witnesses", d.head, optional=True) is None
            clock(T4 + 23)
            assert d.tick()["step"] == "STOP" and "WITNESS_MISSED" in d.ack["action"]
            return
        else:
            assert d.tick()["step"] == step, d.ack["action"]
        assert d.ack["sequence"] == before + 1
        assert d.produce() == "WAIT"
        assert d.ack["authority"] == "NONE" and d.ack["authenticated"]

    def bind(job, slot, config):
        t = job.created
        clock(t - 5)
        task = d.ack["task"]
        w = task["window"]
        state = d.ack["context"]["native"]
        pair = state["body"]["spec"]["pair"]
        _, r = fixture.lock.setup(slot)
        r.update(
            pair=digest(pair),
            approval=state["sha256"],
            group=[d.symbol],
            data=w["data"],
            cutoff_ns=(t - 8) * NS,
            completed_ns=(t - 7) * NS,
            registered_ns=(t - 6) * NS,
            expires_ns=(t + 10000) * NS,
        )
        if slot == 5:
            r["plan"] = digest(
                dict(
                    schema=fixture.paper.study.VERSION,
                    terms=state["body"]["test_terms"],
                    shadow=d.ack["context"]["shadow"]["sha256"],
                    prior=d.prior["sha256"],
                    pair=r["pair"],
                    data=w["data"],
                )
            )
        order = fixture.lock.issue(pair, r)
        group = w["groups"][0]
        if d.via_host:
            d.measure_basis(slot, order, group, t)
            return d.start_slot(slot, shadow)
        if slot == 4:
            basis = v.precommit(order, d.dev, d.model, (t + 82) * NS, group)
        else:
            basis = dict(group=group, regime="early", order=order, known_ns=(t - 5) * NS)
            if originals.frames.active(d.p):
                basis["protection"] = originals.frames.authorization(
                    d.p,
                    order,
                    basis["regime"],
                    actions=dict(
                        baseline=["OPEN", "TURN", "HOLD"],
                        candidate=["OPEN", "TURN", "CLOSE", "HOLD"],
                    ),
                )
        saved = v.supply(d.d, d.p, task, "basis", None, basis, d.sign("assessor"))
        clock(t + 1)
        ack = campaign.snapshot()
        held = studien.Campaign.choose(campaign, ack, job, (t + 1) * NS, t + 3600)
        assert held and held["slot"] == slot and held["identity"] == job.identity()
        if slot == 5:
            assert studien.Campaign.choose(campaign, ack, job, (t + 1) * NS, T5) is None
            assert studien.Campaign.choose(campaign, ack, job, T5 * NS, t + 3600) == held
            assert studien.Campaign.choose(campaign, ack, job, T5 * NS + 1, t + 3600) is None
        assert q.enqueue(job, requested=[slot], study=held)
        q.change(job, slot, "QUEUED", "PREPARING", binding=dict(config=config))
        if d.case == "complete" and slot == 4:
            workers.crash_preparation(q, job, task, config, d.key, saved, (t + 1) * NS)
        v.remember(q, job, task, config, d.key, saved, (t + 1) * NS)
        clock(t + 1 if slot == 4 else T5)
        request = dict(reservation=held, session=job.session(slot), config=config, study=d.key)
        bridge.request("selection", d.head, request)
        file = d.d.owner / "measurements" / (v.locator(d.p, task, "basis", None) + ".json")
        withheld = file.rename(file.with_suffix(".offline"))
        missing()
        withheld.rename(file)
        advance("SHADOW_COMMIT" if slot == 4 else "PAPER_EVENT")
        binding = dict(config=config, dispatch_at=t + 2)
        if slot == 5 and d.regular_writer:
            binding.update(scope=host.SCOPE, profile_digest=owner.ws.canonical_digest_v1(config))
        q.change(job, slot, "PREPARING", "STARTING", binding=binding)

    def shadow(bound, config):
        session = bound.session(4)
        t = T4
        writer = session_bundle(q, config, t + 3)

        def wait_shadow():
            bridge.request("shadow", d.head, dict(task=d.ack["task"], head=d.head, session=session))
            missing()

        clock(t + 4)
        wait_shadow()
        ref, origin = capture(writer, config, t + 20)
        clock(t + 21)

        def supply(kind, value):
            if d.via_host:
                return d.measure_input(kind, session, value)
            return v.supply(d.d, d.p, d.ack["task"], kind, session, value, d.sign("assessor"))

        obs = source.exit_observation(session, d.symbol, ref, origin, t, "USDT")
        guard = dict(
            active=True,
            answer="STOP",
            key=digest(
                [v.fetch(d.d, d.p, d.ack["task"], "basis")["order"]["sha256"], session, ref]
            ),
            source="guard",
            known=(t + 19) * NS,
            expires=(t + 21) * NS,
        )
        obs = sealed(
            dict(
                obs["body"],
                response=guard,
                forecast=dict(
                    obs["body"]["forecast"], training_known_at=5 if d.case == "training" else 4
                ),
            )
        )
        supply("decision", dict(observation=obs, known_ns=(t + 21) * NS))
        if d.case == "complete":
            rollover(d, q, session)
        if d.case == "training":
            advance("STOP")
            assert d.ack["action"] == "INVALID_I12_TRAINING"
            return
        supply(
            "protection",
            dict(
                known_ns=(t + 20) * NS,
                decision=ref,
                reference=dict(
                    key=guard["key"],
                    known=(t + 20) * NS,
                    expires=(t + 21) * NS,
                    source="independent",
                    independent=True,
                    danger=True,
                ),
            ),
        )
        advance("SHADOW_OUTCOME")
        if d.case in ("cutoff", "late", "receiver_boundary", "receiver_sleep"):
            return
        assert d.ack["witness_before_ns"] == (t + 22) * NS
        wait_shadow()
        clock(t + 23)
        if d.via_host:
            d.measure_marks(writer, t, session, config)
        else:
            supply("start", source.mark((t + 22) * NS, "100", d.symbol))
            clock(t + 83)
            supply("target", source.mark((t + 82) * NS, "99", d.symbol))
        clock(t + 7204)
        missing()
        count = fill_window(writer, session, t, measured=d.via_host)
        close(writer, ref, count)
        if d.case in ("complete", "pressure"):
            clock(t + 7392)
            missing()
            assert not v.finished(q.root / session, 10**7, (t + 7393) * NS - 1)
            assert v.finished(q.root / session, 10**7, (t + 7393) * NS)
        clock(t + 7398)
        advance("PAPER_BIND")
        result = d.ack["context"]["shadow"]["body"]
        assert result["status"] == "MEASURED" and result["authority"] == "NONE"
        return writer

    bind(run, 4, cfg)
    if not d.via_host:
        writer = shadow(run, cfg)
        if writer is None:
            return
    job5 = journal.Run(124, run.sha, T5 - 2, 1)
    bind(job5, 5, profile["ranked_config"])
    if d.via_host:

        def new_shadow(job):
            campaign.p, campaign.key = d.p, d.key
            bind(job, 4, None)

        d.new_shadow = new_shadow
        d.finish_host()
        return
    assert d.ack["context"]["selection"]["body"]["session"] == x.name
    if d.regular_writer:
        # Only the prepared assignment. No market, clock, booking or result from setup.
        entry = x.name + "-entry"
        (old / entry).rename(q.root / entry)
        assert not x.exists() and not (q.root / (x.name + "-inputs")).exists()
    else:
        for name in (x.name, x.name + "-inputs"):
            (old / name).rename(q.root / name)
        (x / "window.json").write_bytes(v.encode(dict(started_at=T5, duration_seconds=7200)))
    if originals.frames.active(d.p):
        d.observe_frame(local, x, folder, market, monkeypatch, bridge, writer)
        return
    ctx = d.ack["context"]
    selection = ctx["selection"]
    order = v.fetch(d.d, d.p, d.ack["task"], "basis")["order"]
    _, loaded = fixture.lock.load(
        order, fixture.lock.bind(order, selection["body"]), fixture.lock.artifacts()
    )
    parents = dict(
        order=order, load=loaded, prior=d.prior, shadow=ctx["shadow"], selection=selection
    )
    paper_block(d, local, x, folder, market, parents, monkeypatch)
    if d.case in ("complete", "pressure"):
        cold_block(d, x, folder, writer)


def next_poll(local, x, step, first, previous):
    cid = digest(step)[:32]
    receipts, _, now = owner.markets._observations(
        step,
        funding_cut=owner.markets.C1 + (4800 if step >= 2370 else 1200),
        price=Decimal(".03410"),
        slot=local.slot,
        settled_rate="0.0001" if step >= 570 else None,
    )
    receipts = {
        name: replace(row, pretrade_decision_id=f"{x.name}:{cid}:{name}")
        for name, row in receipts.items()
    }
    bodies = {k: json.dumps(r.payload).encode() for k, r in receipts.items()}
    save(x / "public" / cid, (receipts, bodies))
    market = owner.bind_zkp_paper_market_v1(
        receipts,
        policy=local.policy,
        observed_unix=now,
        slot=local.slot,
        original_bodies=bodies,
        previous_market=first,
    )
    return market, originals.market.observe(x, cid, market, previous)


def booking(x, ref, event, snap):
    put = signed.study.put
    kind = event["kind"]
    hashes = snap["hashes"]
    result = dict(status="WAIT", decision_id=event["decision"], source_hashes=hashes)
    if kind in ("OPEN", "EXIT"):
        opened = kind == "OPEN"
        fill = dict(
            instrument_id=snap["spec"]["symbol"],
            quantity="1" if opened else "2",
            mark_price=event["mark"],
            fill_price="0.03411" if opened else "0.03409",
            notional="0.3411" if opened else "0.6818",
            fee="0.00017055" if opened else "0.00034090",
            slippage_cost=".0001" if opened else ".0002",
            side="BUY" if opened else "SELL",
            event_time_unix=event["known"] + 0.1,
        )
        plan = dict(source_hashes=hashes, decision_id=kind)
        result.update(
            status="FIRST_FILL_BOOKED" if opened else "NET_REVERSAL_BOOKED",
            lane_id="LANE_5",
            authority="NONE",
            orders_sent=0,
            permits_created=0,
            fill=fill,
            accounting_output_digest=digest(fill),
        )
        if opened:
            put(x / "opening-plan.json", plan)
            put(x / "opening-fill.json", result)
        else:
            result.update(previous_episode_id="old", current_contracts="1", target_contracts="-1")
            put(x / "reversals" / "old.json", dict(result, plan=plan))
    if event["funding"]:
        pay = event["funding"]
        ms = round(pay["event"] * 1000)
        symbol = snap["spec"]["symbol"]
        amount = Decimal(10) * Decimal(pay["preceding_mark"]) * Decimal(pay["realized_rate"])
        put(
            x / "funding" / f"{ms}.json",
            dict(
                event_id=f"paper-funding:{symbol}:{ms}",
                amount_usdt=str(amount),
                accounting_digest=digest(pay),
                terms=dict(
                    instrument_id=symbol,
                    currency="USDT",
                    position_side="SHORT",
                    position_contracts="1",
                    contract_size="10",
                    event_time_unix=pay["event"],
                    observed_unix=pay["known"],
                    next_funding_unix=pay["next"],
                    realized_rate=pay["realized_rate"],
                    preceding_mark_close_usdt=pay["preceding_mark"],
                    source_hashes=hashes,
                ),
            ),
        )
    put(paper._path(x.parent, ref), result)


def paper_block(d, local, x, folder, market, parents, monkeypatch):
    now = [0]
    for mod in (ctl.study, ctl.study.lock, ctl.study.shadow, ctl.registration):
        monkeypatch.setattr(mod, "time_ns", lambda: now[0])
    due = d.ack["context"]["native"]["body"]["test_terms"]["funding_due"]
    assert due == market.funding_time_unix
    end = T5 + PAPER_SECONDS
    ref = originals.market.observe(x, folder.name, market, None)
    for step, kind, target, position in [
        (2, "OPEN", "1", "0"),
        (4, "EXIT", "-1", "1"),
        (38 if d.case == "late_book" else 37, "HOLD", None, "-1"),
        (570, "HOLD", None, "-1"),
        (2370, "HOLD", None, "-1"),
        (3599, "END", None, "-1"),
    ]:
        if step != 2:
            market, ref = next_poll(local, x, step, market, ref)
        snap = originals.sources.capture(x.parent, ref)
        known = market.observed_unix
        at = end if kind == "END" else known + 1
        now[0] = v.signal.ns(known)
        decision = f"HOLD-{step}" if kind == "HOLD" else kind
        guards = {
            role: dict(
                source=digest(role),
                decision=decision,
                position=position,
                target="0" if role == "candidate" and kind == "EXIT" else target or "-1",
                allowed=True,
                known=known,
                expires=at,
            )
            for role in v.lock.ROLES
        }
        model = dict(
            kind=kind,
            decision=decision,
            target=target,
            known=known,
            at=at,
            expires=at,
            guards=guards,
            source=digest([ref, snap["hashes"]]),
        )
        if kind == "EXIT":
            packet = dict(
                session=x.name,
                instrument=d.symbol,
                currency="USDT",
                decision=kind,
                observed=known,
                funding_deadline=due,
            )
            model.update(
                parents=parents,
                forecast=dict(
                    packet=v.lock.owner.digest(packet),
                    currency="USDT",
                    training_known_at=4,
                    frozen_at=known,
                    expected_net_quote="-1",
                    horizon_seconds=60,
                    candidate=digest("candidate"),
                ),
            )
        if d.case == "complete" and kind == "OPEN":
            with pytest.raises(ValueError, match="NO_INDEPENDENT_ORIGINAL"):
                d.tick(dict(kind="POINT", append=model, ref=ref))
            assert d.d.get("inbox", d.head, optional=True) is None
        d.produce(frame=dict(ref=ref, model=model))
        event = paper.point(snap, ref, kind, decision, target, model, due)
        if event["funding"]:
            due = event["funding"]["next"]
        if kind == "END":
            now[0] = (end + 1) * NS
            ctx = d.ack["context"]
            tape = sealed(
                dict(
                    session=x.name,
                    data=d.ack["task"]["window"]["data"],
                    load=parents["load"]["sha256"],
                    model=digest(d.model),
                    training_allowed=False,
                    completed_ns=now[0],
                    events=[*ctx["prefix"], event],
                )
            )
            data = dict(kind="END", tape=tape, archive=[*ctx["archive"], ref])
        elif kind == "EXIT":
            data = dict(kind="CAPTURE", parents=parents, append=event, ref=ref)
        else:
            data = dict(kind="POINT", append=event, ref=ref)
        if d.case == "complete" and kind == "OPEN":
            changed = dict(data, append=dict(event, target="2"))
            with pytest.raises(ValueError, match="NO_INDEPENDENT_ORIGINAL"):
                d.tick(changed)
            assert d.d.get("inbox", d.head, optional=True) is None
        assert d.tick(data)["step"] == ("REVIEW" if kind == "END" else "PAPER_EVENT"), (
            kind,
            d.ack["action"],
        )
        booking(x, ref, event, snap)
    report = d.ack["context"]["report"]["body"]
    assert report["primary"]["status"] == ("LATE" if d.case == "late_book" else "MEASURED")
    assert report["costs"]["currency"] == "USDT"
    assert report["primary"]["target_ns"] == 1_700_000_231_200_000_000
    if d.case != "late_book":
        assert report["primary"]["book_ns"] - report["primary"]["target_ns"] == 4_800_000_000
    assert paper.reconcile(x.parent, d.ack["context"])
    d.issue(
        "phases",
        d.head,
        dict(
            head=d.head,
            study=d.key,
            reviewer=d.p["reviewer"],
            rule=d.p["rule"],
            regime="early",
            window=d.ack["task"]["window"],
            at_ns=now[0],
            phase=digest("market"),
            dependence_basis=digest("groups"),
            stationarity_basis=digest("test"),
            stationarity="PASS",
            independent="PASS",
            risk="PASS",
        ),
    )
    d.exchange.review(d.head, d.ack["context"]["report"]["sha256"])
    if d.case == "late_book":
        assert d.tick()["step"] == "STOP" and d.ack["action"] == "STOP_NO_PAIRED_CHANGE"
        return
    # Exercise both storage paths regardless of the CI runner load.
    with monkeypatch.context() as idle:
        idle.setattr(ctl.store, "_load", lambda: [2.0 if d.case == "pressure" else 0.1] * 3)
        idle.setattr(ctl.store, "_memory_pressure", lambda: "NORMAL")
        assert d.tick()["step"] == "REGISTER", d.ack["action"]
    assert d.ack["receipt"]["body"]["result"]["body"]["blocks"] == 1


def rollover(d, q, session):
    """Neither a successor session nor a different position may inherit the exit."""
    file = q.root / session / "slot-gebunden.json"
    original = file.read_bytes()
    for fault in ("instrument", "session", "rotation"):
        profile = json.loads(original)
        if fault == "instrument":
            profile["native_instrument_id"] = "BTC-USDT-SWAP"
        elif fault == "session":
            profile["slot4_position_binding"]["session_id"] = "scheduled-125-s4"
        else:
            profile["slot4_position_binding"]["assignment"]["transition_id"] = digest("next")
        try:
            file.write_bytes(v.encode(profile))
            with pytest.raises(ValueError, match="START|SLOT4_PREPARED_POSITION_BINDING_MISMATCH"):
                d.produce()
            assert d.d.get("inbox", d.head, optional=True) is None
            assert originals.row_for(d.d, d.key, d.head, "shadow", d.p, optional=True) is None
        finally:
            file.write_bytes(original)


def cold_block(d, x, folder, writer, *, extra=0):
    with ctl.store.reader(d.root) as db:
        state = ctl.store.latest(db, d.key)
        rows = list(ctl.store.journal_rows(db, d.key))
        count = 14 if originals.frames.active(d.p) and d.case == "compact" else 13
        assert len(rows) == state["sequence"] == count + extra
        stored = db.execute("SELECT COUNT(*) FROM study_v1 WHERE study=?", (d.key,)).fetchone()[0]
        assert stored == (13 if d.case == "pressure" else 1)
        chain = state["original_chain"]
        assert originals.audit(db, d.p, d.d) == chain
    source.cold(d.root, d.d, d.p, chain)
    if d.case == "pressure" or originals.frames.active(d.p):
        return
    witness = sorted((d.d.owner / "witnesses").glob("*.json"))
    assert len(witness) == 6
    model = v.locator(
        d.p, dict(block=0, slot=4, window=d.p["calendar"][0]["shadow"]), "basis", None
    )
    losses = [
        folder / "book.json",
        writer.evidence_root.parent / "facts" / "book.json",
        d.d.owner / "measurements" / (model + ".json"),
        *witness,
        x / "reversals" / "old.json",
        *sorted((x / "funding").glob("*.json")),
    ]
    assert len(losses) == 12
    for path in losses:
        backup = path.rename(path.with_suffix(".offline"))
        try:
            source.cold(d.root, d.d, d.p, chain, missing=str(path))
        finally:
            backup.rename(path)
    source.cold(d.root, d.d, d.p, chain)


def fill_window(writer, session, t, *, measured=False):
    """Logical time only. Add a verified 190 s interruption to the 7,200 s window."""
    root = writer.evidence_root
    writer.append_event(
        "connectivity_events.jsonl",
        dict(
            event="scheduled_shadow_resume",
            session_id=session,
            lane_id="LANE_4",
            interrupted_mono=3600,
            resumed_mono=3790,
            session_end=t + 7393,
        ),
    )
    cycle = root / "bridge_cycle_ledger.jsonl"
    market = root / "market_data_sequence.jsonl"
    # One observation every five seconds after the selected exit. No second exit.
    count = 14 if measured else 1
    with cycle.open("ab") as c, market.open("ab") as m:
        for delta in range(90 if measured else 25, 7203, 5):
            count += 1
            at = t + delta + (190 if delta >= 3603 else 0)
            c.write(
                v.encode(
                    dict(
                        cycle_index=count,
                        session_id=session,
                        decision_outcome="hold",
                        decision_cycle_ts_unix=at,
                        terminal_outcome_class="HOLD_NO_ACTION",
                    )
                )
                + b"\n"
            )
            m.write(
                v.encode(
                    dict(
                        sequence=count,
                        mark_px=98.0,
                        event_ts_unix=at - 2,
                        receive_ts_unix=at - 1,
                        mark_receive_ts_unix=at - 1,
                    )
                )
                + b"\n"
            )
    assert count == 1437
    return count


@pytest.mark.parametrize(
    "phase,published",
    [
        ("before_file", False),
        ("after_file", False),
        ("before_rename", False),
        ("after_rename", True),
        ("before_dir", True),
        ("after_dir", True),
    ],
)
def test_delivery_interruption(tmp_path, phase, published):
    import subprocess

    receiver = tmp_path.resolve() / "receiver"
    receiver.mkdir()
    d, sign = source.authorities(receiver)
    p = source.strict()
    task = dict(block=0, slot=4, window=dict(data=digest("window")))
    key = v.locator(p, task, "basis", None)
    body = dict(known_ns=13, group=digest("group"))
    signed_value = dict(body, published_ns=14)
    packet = d.wrap("measurements", key, signed_value, sign("assessor"))
    folder = d.owner / "measurements"
    result = subprocess.run(
        workers.command("interrupt_publication()"),
        cwd=workers.ROOT,
        input=v.encode([str(folder), key, packet, phase]),
        timeout=45,
    )
    assert result.returncode == 39
    assert d.get("measurements", key, optional=True) == (signed_value if published else None)
    if not published:
        assert not list(folder.glob("*.json"))
    for _ in range(2):
        signed.peer.publish(folder, key, packet)
        assert v.fetch(d, p, task, "basis") == signed_value
    assert len(list(folder.glob("*.json"))) == 1
    other = d.wrap("measurements", key, dict(signed_value, known_ns=12), sign("assessor"))
    with pytest.raises(ValueError, match="CONFLICT"):
        signed.peer.publish(folder, key, other)
    assert v.fetch(d, p, task, "basis") == signed_value


@pytest.mark.parametrize("signal", ["github", "study_clock_v1"])
def test_calendar_respects_registered_paper_start(signal):
    mark = termine.UTC
    paper_mark = mark + termine.DAY
    ops = dict(signal=signal, delivery_s=300, preparation_s=60, max_age_s=3600)

    def window(at):
        return dict(start_ns=at, end_ns=at + 8100 * NS)

    economics = dict(duration_ns=6140 * NS)
    p = dict(
        request=dict(
            issued_ns=NS,
            expiry_ns=3 * termine.DAY,
            windows=[window(paper_mark)],
            embargo_ns=NS,
            economics=economics,
        ),
        calendar=[
            dict(
                shadow=window(mark),
                funding_due=paper_mark // NS + 1800,
                end=paper_mark // NS + 6500,
            )
        ],
        **source.strict(),
    )
    row = termine.calendar(p, ops)[1]
    # One extra nanosecond moves the pre-registered start inside the promised
    # delivery and preparation budget. The host can no longer guarantee it.
    economics["duration_ns"] += 1
    with pytest.raises(ValueError, match="STUDY_NO_DELIVERY"):
        termine.calendar(p, ops)
    assert row["prepare_by_ns"] == paper_mark + 300 * NS
    assert row["start_by_ns"] == paper_mark + 360 * NS


@pytest.mark.parametrize("cut", ["shadow", "paper", "registered"])
def test_followup_requires_reachable_start_and_finish(cut):
    from scripts.ops.autonomy_control_v1 import folge

    def window(start):
        return dict(start_ns=start * NS, end_ns=(start + 7201) * NS)

    shadow, w = window(20), window(12000)
    p = dict(
        request=dict(windows=[w], economics=dict(duration_ns=6500 * NS)),
        calendar=[dict(shadow=shadow, funding_due=13000, end=18500)],
        **source.strict(),
    )
    folge.feasible(p)
    if cut == "registered":
        p["request"]["economics"]["duration_ns"] += 1
    else:
        (shadow if cut == "shadow" else w)["end_ns"] -= 1
    with pytest.raises(ValueError, match="STUDY_WINDOW_SHORT|STUDY_FUNDING"):
        folge.feasible(p)


@pytest.mark.parametrize("planner", ["calendar", "followup"])
@pytest.mark.parametrize("conflict", ["finish", "funding"])
def test_binding_cannot_wait_past_last_dispatch(planner, conflict):
    from scripts.ops.autonomy_control_v1 import folge

    def window(start):
        return dict(start_ns=start * NS, end_ns=(start + 8100) * NS)

    # End minus measurement duration gives second 12,899. With one second
    # of finalization reserve this is the last possible 7,200 s dispatch.
    block = dict(shadow=window(20), funding_due=13000, end=18500)
    p = dict(
        request=dict(
            issued_ns=NS,
            expiry_ns=30000 * NS,
            embargo_ns=NS,
            windows=[window(12000)],
            economics=dict(duration_ns=5601 * NS),
        ),
        calendar=[block],
        **source.strict(),
    )
    ops = dict(signal="study_clock_v1", delivery_s=120, preparation_s=60, max_age_s=3600)

    def validate():
        return termine.calendar(p, ops) if planner == "calendar" else folge.feasible(p)

    validate()
    if conflict == "finish":
        p["originals"]["finish_ns"] += 1
    else:
        block["funding_due"] = 12899
    with pytest.raises(ValueError, match="STUDY_NO_DELIVERY|STUDY_FUNDING"):
        validate()


def test_paper_signal_must_survive_until_registered_start():
    mark = termine.UTC + termine.DAY
    ops = dict(signal="study_clock_v1", delivery_s=120, preparation_s=60, max_age_s=3600)

    def window(at):
        return dict(start_ns=at, end_ns=at + 12000 * NS)

    p = dict(
        request=dict(
            issued_ns=NS,
            expiry_ns=3 * termine.DAY,
            windows=[window(mark)],
            embargo_ns=NS,
            economics=dict(duration_ns=3000 * NS),
        ),
        calendar=[
            dict(shadow=window(termine.UTC), funding_due=mark // NS + 5000, end=mark // NS + 6600)
        ],
        **source.strict(),
    )
    assert termine.calendar(p, ops)[1]["first_ns"] == mark + NS
    with pytest.raises(ValueError, match="STUDY_NO_DELIVERY"):
        termine.calendar(p, dict(ops, signal="github"))
