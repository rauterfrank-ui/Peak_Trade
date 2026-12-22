"""Portable provenance regressions. Real ranked originals, separate temporary roles."""

from hashlib import sha256
import json
from pathlib import Path
import subprocess
from types import SimpleNamespace

import pytest
from nacl.signing import SigningKey
from scripts.ops.autonomy_control_v1 import originale
from scripts.ops.scheduled_test_slots_v1 import journal
from src.ops.filegate_recovery_authority_v1 import _signed
from src.experiments import (
    double_play_study_provenance_v3 as v,
    double_play_study_trust_v1 as trust,
)
from src.experiments import double_play_study_control_v1 as ctl
from tests.ops import test_double_play_comparison_lock_v1 as comparison
from tests.ops import test_double_play_shadow_signal_v1 as shadow

from tests.ops.test_double_play_study_originals_v2 import (  # noqa: F401
    approved,
    env,
    job,
    local,
    matching_contract_grid,
    queued_job,
    poll,
    policy,
    owner,
)
from src.experiments import double_play_study_originals_v2 as originals
from src.experiments.double_play_comparison_lock_v1 import digest, sealed


@pytest.mark.usefixtures("n1_path_reservation", "matching_contract_grid")
def test_ranked_inclusive_ns(poll):  # noqa: F811
    x = poll[0]
    profile = owner.read(x / "paper-profile.json")
    cfg = profile["ranked_config"]
    initial, _ = originals.ranked.read_ranked_paper_slot_v1(cfg)
    entry = originals.ranked.read_paper_entry_admission_v1(cfg, initial)

    def lookup(at):
        return originals.assignment(cfg, x.name, 5, profile["repository_sha"], at)

    first, last = (
        originals.sources._utc(s) for s in (entry.selection.valid_from, entry.selection.valid_until)
    )
    assert lookup(first) == lookup(last) == digest([initial.reference(), entry.reference()])
    for t in (first - 1, last + 1, float(last), True):
        with pytest.raises(ValueError):
            lookup(t)


@pytest.mark.parametrize("at", [9, 10, 11])
def test_outer_timestamp_covers_completion(at):
    rule = sealed(dict(revision="1" * 40))
    p = dict(rule=rule["sha256"], producer=digest("producer"), **policy())
    task = dict(step="SHADOW_OUTCOME", slot=4, window={}, block=0, start_ns=1, end_ns=20)
    data = dict(outcome=sealed(dict(target_ns=10, known_ns=11, completed_ns=12)))
    row = dict(
        session="s",
        study=digest(p),
        kind="shadow",
        head=digest("head"),
        revision="1" * 40,
        scope=originals.scope(p, task, "trust"),
        data=data,
        known_ns=at,
    )
    directory = SimpleNamespace(
        identity="trust", get=lambda group, *a, **kw: rule if group == "rules" else row
    )
    body = dict(
        study=digest(p),
        parent=row["head"],
        producer=p["producer"],
        rule=p["rule"],
        data=data,
        known_ns=at,
    )
    with pytest.raises(ValueError, match="OUTCOME_TIME"):
        originals.verify(
            p,
            directory,
            task,
            dict(selection=sealed(dict(session="s")), original_selection=digest("sel")),
            body,
            15,
        )


def strict():
    return policy(schema=v.VERSION, shadow_bytes=10**7, finish_ns=1000000000)


def test_version_and_successor():
    originals.successor(policy(), strict())
    originals.successor(strict(), strict())
    with pytest.raises(ValueError, match="DOWNGRADE"):
        originals.successor(strict(), policy())
    for bad in (dict(schema="future"), dict(finish_ns=0), dict(shadow_bytes=True)):
        with pytest.raises(ValueError):
            originals.limits(strict() | {"originals": {**strict()["originals"], **bad}})


@pytest.mark.parametrize("reason", ["DATA_GAP", "TRANSPORT_FAILURE", "RECONNECT_BUDGET_EXCEEDED"])
def test_abort_reason_never_upgraded(tmp_path, reason):
    root = tmp_path.resolve()
    evidence = root / "sources" / "shadow" / root.name / "evidence"
    evidence.mkdir(parents=True)
    assert not v.finished(root, 1000, 99)
    (evidence / "terminal_verdict.json").write_bytes(
        v.encode(dict(verdict="ABORT", incomplete=True))
    )
    (evidence / "shutdown_reason.json").write_bytes(
        v.encode(dict(killstate=dict(last_trigger=reason)))
    )
    (evidence / "evidence_manifest.sha256").touch()
    with pytest.raises(ValueError, match=reason):
        v.finished(root, 1000, 99)


NS = 10**9


def authorities(root):
    keys = {r: SigningKey.generate() for r in set(trust.ROLE.values())}
    folder = root.parent / "approvals"
    inbox = root.parent / "mailbox"
    inbox.mkdir()
    folder.mkdir()
    for name in ("measurements", "rules", "originals", "events", "witnesses"):
        (folder / name).mkdir()
    directory = trust.VerifiedDirectory(
        folder,
        root,
        inbox,
        keys={r: bytes(k.verify_key).hex() for r, k in keys.items()},
        checkpoint=lambda _: None,
    )

    def sign(role):
        return lambda body: _signed(body, keys[role])

    return directory, sign


def order(slot, instrument, revision, t):
    pair, r = comparison.setup(slot)
    pair["compatibility"]["instrument"] = instrument
    pair["revision"] = revision
    r.update(
        pair=digest(pair),
        group=[instrument],
        cutoff_ns=t - 8 * NS,
        completed_ns=t - 7 * NS,
        registered_ns=t - 6 * NS,
        expires_ns=t + 10000 * NS,
    )
    return comparison.issue(pair, r)


def base_native(o):
    return dict(
        spec=dict(
            pair=o["body"]["pair"],
            contract=dict(selector=digest("normal"), rotation=digest("rotation")),
        )
    )


def registered(native, o, w):
    r = o["body"]["registration"]
    slot = r["slot"]
    anchor = r["cutoff_ns"] - 1
    enrollment = sealed(
        dict(issued_ns=anchor, request=dict(slot=slot, windows=dict(independent=w)))
    )
    previous = native.get("completed", {})
    study = ctl.study
    state = sealed(
        dict(
            native,
            orders={str(slot): enrollment["sha256"]},
            schema=study.VERSION,
            implementation=study.implementation(),
            issued_ns=anchor - 2,
            **study.LIMITS,
            independent={str(slot): w},
            next=slot,
            frozen_ns=anchor,
            completed={
                k: dict(entry, run="121", accepted_ns=anchor - 1) for k, entry in previous.items()
            },
        )
    )
    ctx = dict(native=state, orders={str(slot): enrollment})
    return ctx, comparison.issue(native["spec"]["pair"], dict(r, approval=state["sha256"]))


@pytest.mark.usefixtures("n1_path_reservation", "matching_contract_grid")
def test_external_paper_selection(poll, tmp_path, monkeypatch):  # noqa: F811
    x, folder, _, m, _ = poll
    profile = owner.read(x / "paper-profile.json")
    cfg = profile["ranked_config"]
    rev = profile["repository_sha"]
    now = v.signal.ns(m.observed_unix)
    clock = [now - 5 * NS]
    monkeypatch.setattr(ctl.registration, "time_ns", lambda: clock[0])
    monkeypatch.setattr(v.lock, "time_ns", lambda: clock[0])
    monkeypatch.setattr(journal.time, "time", lambda: clock[0] / NS)
    # Keep every original pathname in the market receipts. The market fixture
    # has its own, unrelated queue. Replay admission in a fresh test queue.
    assert x.resolve().is_relative_to(tmp_path.resolve())
    old = x.parent.rename(tmp_path.resolve() / "fixture")
    q = journal.Journal(x.parent)
    q.initialize(3600)
    directory, sign = authorities(q.root)
    run = journal.Run(int(x.name.split("-")[1]), rev, now // NS - 2, 1)
    assert run.session(5) == x.name
    o = order(5, cfg["native_instrument_id"], rev, now)
    w = dict(
        start_ns=now - 4 * NS,
        end_ns=now + 8000 * NS,
        data=digest("fresh"),
        groups=[digest("group")],
    )
    task = dict(
        step="PAPER_BIND",
        block=0,
        slot=5,
        window=w,
        due=True,
        start_ns=w["start_ns"],
        end_ns=w["end_ns"],
    )
    rule = sealed(dict(revision=rev))
    code = rule["sha256"]
    (directory.owner / "rules" / (code + ".json")).write_bytes(
        v.encode(directory.wrap("rules", code, rule, sign("mandate")))
    )
    p = dict(
        request=dict(instrument=cfg["native_instrument_id"], economics=dict(duration_ns=100 * NS)),
        calendar=[dict(end=now / NS + 100)],
        rule=code,
        producer=digest("producer"),
        **strict(),
    )
    ctx, o = registered(base_native(o), o, w)
    key = digest(p)
    head = digest("previous")
    ack = dict(head=head, task=task, context=ctx)
    c = SimpleNamespace(
        directory=directory, p=p, key=key, cfg=dict(revision=rev), snapshot=lambda: ack
    )
    basis = dict(order=o, known_ns=clock[0], group=digest("group"), regime="early")
    assert v.registered(ctx, task, basis) == ctx["native"]["body"]
    with pytest.raises(ValueError):
        v.registered(dict(ctx, orders={"5": o}), task, basis)
    with pytest.raises(ValueError, match="REGISTERED_ORDER"):
        v.registered(
            dict(ctx, native=sealed(dict(ctx["native"]["body"], changed=True))), task, basis
        )
    basis = v.supply(directory, p, task, "basis", None, basis, sign("assessor"))
    clock[0] = now
    held = dict(
        study=key,
        block=0,
        slot=5,
        revision=rev,
        identity=run.identity(),
        window=digest(w),
        end_ns=w["end_ns"],
    )
    assert q.enqueue(run, requested=[5], study=held)
    q.change(run, 5, "QUEUED", "PREPARING", binding=dict(config=cfg))
    v.remember(q, run, task, cfg, key, basis, now)
    v.remember(q, run, task, cfg, key, basis, now + 1)
    req = dict(reservation=held, config=cfg, session=x.name, study=key)
    archive = originale.Archive(c, sign("producer"))
    with pytest.raises(ValueError, match="ORIGINAL_SELECTION"):
        archive("selection", head, dict(req, session="other"))
    assert not list((directory.owner / "originals").iterdir())
    row = archive("selection", head, req)
    assert row == originale.Archive(c)("selection", head, req)
    data = row["body"]["data"]
    s = data["selection"]["body"]
    assert s["created_ns"] == run.created * NS and s["selected_ns"] == now
    assert originals.verify(p, directory, task, ctx, row["body"], now)["session"] == x.name
    for field in ("created_ns", "selected_ns", "start_ns"):
        with pytest.raises(ValueError):
            originale.publish(
                c,
                head,
                "selection",
                x.name,
                dict(data, selection=sealed(dict(s, **{field: s[field] - 1}))),
                now,
                sign("producer"),
                assignment=cfg,
            )
    with pytest.raises(ValueError):
        v.remember(q, run, task, cfg, key, dict(basis, regime="changed"), now)
    q.change(run, 5, "PREPARING", "STARTING", binding=dict(config=cfg, dispatch_at=now / NS))
    home = q.root / x.name
    (old / x.name).rename(home)
    (old / (x.name + "-inputs")).rename(q.root / (x.name + "-inputs"))
    window = home / "window.json"
    actual = dict(started_at=now / NS, duration_seconds=7200)
    window.write_bytes(v.encode(actual))
    # Use the same assignment through dispatch and a full original market readback.
    ref = originals.market.observe(x, folder.name, m, None)
    snap = originals.sources.capture(q.root, ref)
    selected = data["selection"]
    ack.update(
        head=digest("open"),
        task=dict(task, step="PAPER_EVENT"),
        context=dict(
            selection=selected,
            original_selection=originals.assignment(cfg, x.name, 5, rev, now),
            native=sealed(dict(test_terms=dict(funding_due=m.funding_time_unix))),
        ),
    )
    model = dict(
        kind="OPEN",
        decision="D1",
        target="1",
        known=m.observed_unix,
        at=m.observed_unix + 1,
        expires=m.observed_unix + 2,
        guards=[],
        source=digest([ref, snap["hashes"]]),
    )
    originale.publish(
        c, ack["head"], "frame", x.name, dict(ref=ref, model=model), now, sign("producer")
    )
    event = originale.paper.point(snap, ref, "OPEN", "D1", "1", model, m.funding_time_unix)
    body = dict(
        study=key,
        parent=ack["head"],
        producer=p["producer"],
        rule=code,
        known_ns=now,
        data=dict(kind="POINT", append=event, ref=ref),
    )
    assert archive("producer", ack["head"], dict(value=sealed(body))) == sealed(body)
    receipt = originals.verify(p, directory, ack["task"], ack["context"], body, now)
    assert receipt["bodies"] == m.source_hashes and receipt["start"]
    assignment = originals.assignment(cfg, x.name, 5, rev, now)
    frame = dict(session=x.name, revision=rev, known_ns=now)
    assert v.paper_start(directory, p, task, frame, assignment)
    window.write_bytes(v.encode(dict(actual, started_at=now / NS + 1)))
    with pytest.raises(ValueError, match="PAPER_START"):
        v.paper_start(directory, p, task, frame, assignment)
    with pytest.raises(ValueError, match="PAPER_START"):
        originals.verify(p, directory, ack["task"], ack["context"], body, now)
    window.write_bytes(v.encode(actual))
    with q.transaction() as db:
        db.execute("UPDATE study_preparation_v3 SET selected=selected-1")
    with pytest.raises(ValueError):
        originals.verify(p, directory, task, ctx, row["body"], now)
    with q.transaction() as db:
        db.execute("UPDATE study_preparation_v3 SET selected=?", (now - NS,))
        db.execute(
            "UPDATE jobs SET binding=? WHERE run=? AND slot=5",
            (json.dumps(dict(config=cfg, dispatch_at=now / NS - 0.5)), run.id),
        )
    # Ordered relative to selection and window, but earlier than the registered start.
    with pytest.raises(ValueError, match="PAPER_START"):
        v.paper_start(directory, p, task, frame, assignment)


def cold(repo, d, program, expected, *, missing=False):
    """Only public role keys, durable bytes and the expected chain cross the process boundary."""
    root = Path(__file__).resolve().parents[2]
    script = """
import json,sys
from pathlib import Path
from src.experiments.double_play_study_trust_v1 import VerifiedDirectory
from src.experiments.double_play_study_store_v1 import reader
from src.experiments.double_play_study_originals_v2 import audit
folder,owner,receiver,inbox=map(Path,sys.argv[1:])
keys,p,expected,missing=json.load(sys.stdin)
d=VerifiedDirectory(owner,receiver,inbox,keys=keys,checkpoint=lambda _:None)
with reader(folder) as db:
    try:
        result=audit(db,p,d)
    except FileNotFoundError as exc:
        if missing is not True:
            # The fast Paper reader opens the body relative to a verified directory fd.
            assert missing and not Path(missing).exists()
            assert exc.filename in (missing, Path(missing).name), (exc.filename, missing)
    else:
        assert not missing and result==expected
"""
    subprocess.run(
        [str(root / "scripts/pt"), "-B", "-c", script, repo, d.owner, d.receiver, d.inbox],
        cwd=root,
        input=v.encode([d.keys, program, expected, missing]),
        check=True,
        timeout=45,
    )


def test_process_lost_after_measurement_publication(tmp_path):
    root = Path(__file__).resolve().parents[2]
    receiver = tmp_path.resolve() / "receiver"
    receiver.mkdir()
    directory, sign = authorities(receiver)
    p = strict()
    task = dict(block=0, slot=4, window=dict(data=digest("window")))
    key = v.locator(p, task, "basis", None)
    body = dict(known_ns=13, group=digest("group"))
    packet = directory.wrap("measurements", key, dict(body, published_ns=14), sign("assessor"))
    script = """
import os,sys,json
from pathlib import Path
from src.experiments.double_play_study_peer_v1 import publish
publish(Path(sys.argv[1]),sys.argv[2],json.load(sys.stdin))
os._exit(37)
"""
    proc = subprocess.run(
        [str(root / "scripts/pt"), "-B", "-c", script, directory.owner / "measurements", key],
        cwd=root,
        input=v.encode(packet),
        timeout=45,
    )
    assert proc.returncode == 37

    def unavailable(_):
        pytest.fail("No signature may be repeated after a lost acknowledgement")

    assert v.supply(directory, p, task, "basis", None, body, unavailable) == dict(
        body, published_ns=14
    )
    with pytest.raises(ValueError, match="CONFLICT"):
        v.supply(directory, p, task, "basis", None, dict(body, known_ns=12), unavailable)


def mark(ts, val="101", symbol="TEST"):
    text = json.dumps(dict(code="0", data=[dict(instId=symbol, ts=str(ts // 10**6), markPx=val)]))
    return dict(
        response=text,
        body_sha256=sha256(text.encode()).hexdigest(),
        final=True,
        endpoint="/api/v5/public/mark-price",
        method="GET",
        http_status=200,
        auth_header_sent=False,
        historical_reuse=False,
        query={"instId": symbol},
        known_ns=ts + 1,
        valid_until_ns=ts + 2,
    )


@pytest.mark.parametrize(
    "bad",
    [
        "near",
        "instrument",
        "checksum",
        "final",
        "endpoint",
        "late",
        "negative",
        "zero",
        "duplicate",
        "historical_reuse",
        "auth_header_sent",
        "http_status",
    ],
)
def test_marks_require_exact_raw_sources(bad):
    t = 382 * NS
    data = mark(t)
    assert v.price(data, "TEST", t) == "101"
    if bad == "near":
        t += 1
    elif bad in ("auth_header_sent", "historical_reuse", "http_status"):
        data[bad] = True
    elif bad == "instrument":
        data = mark(t, symbol="OTHER")
    elif bad == "checksum":
        data["response"] = mark(t, "103")["response"]
    elif bad == "final":
        data["final"] = False
    elif bad == "endpoint":
        data["endpoint"] = "/ticker"
    elif bad == "late":
        data["known_ns"] += 2
    elif bad == "duplicate":
        data["response"] = data["response"].replace('"code":', '"code":"0","code":')
        data["body_sha256"] = sha256(data["response"].encode()).hexdigest()
    else:
        data = mark(t, "-1" if bad == "negative" else "0")
    with pytest.raises(ValueError):
        v.price(data, "TEST", t)


def test_commitment_replays_point_model(monkeypatch):
    stamps = shadow.clock.__wrapped__(monkeypatch)
    rec, pred, x = shadow.example(stamps)
    dev = shadow.settle(rec, pred, x)
    model = dict(version=v.online.initial(v.signal.METRIC, digest("scope")), method="persistence")
    development = sealed(dict(dev["body"], model=digest(model)))
    stamps[0] = 110
    o = order(4, "TEST", "a" * 40, 110 * NS)
    b = v.precommit(o, development, model, 182 * NS, digest("group"))
    native = base_native(o)
    native["spec"].update(model=digest(model), trained_ns=90 * NS)
    native.update(completed={"1": dict(result=development["sha256"], manifest=x["manifest"])})
    assert v.point(b, native, 111 * NS)["expected"] == dev["body"]["step18"]["observed"]
    for change in (
        dict(model=dict(model, method="zero")),
        dict(known_ns=111 * NS),
        dict(prediction=sealed(dict(b["prediction"]["body"], expected="0.07"))),
    ):
        with pytest.raises(ValueError):
            v.point(dict(b, **change), native, 111 * NS)


def exit_observation(session, symbol, ref, origin, t, currency="USD"):
    packet = dict(
        session=session,
        decision=ref,
        instrument=symbol,
        currency=currency,
        observed=t + 20,
        funding_deadline=t + 100,
    )
    return sealed(
        dict(
            case=dict(packet=packet, status="COMMON_EXIT", divergence=None, fill_cutoff=t + 22),
            forecast=dict(
                packet=v.lock.owner.digest(packet),
                currency=currency,
                training_known_at=t - 40,
                frozen_at=t + 20,
                expected_net_quote="-0.4",
                horizon_seconds=60,
                candidate=digest("candidate"),
            ),
            market=dict(
                decision=ref,
                instrument=symbol,
                mark="98",
                source=origin,
                mark_ns=(t + 18) * NS,
                book_ns=(t + 19) * NS,
                known_ns=(t + 20) * NS,
                expires_ns=(t + 22) * NS,
                book=dict(
                    old="-1",
                    target="1",
                    asks=[["99", "3"]],
                    bids=[["97", "3"]],
                    unit="NATIVE_CONTRACTS",
                ),
            ),
            response=None,
        )
    )


def capture_exit(root, cfg, sec, ref_mark="98"):
    from tests.trading.master_v2 import test_double_play_entry_exit_policy_v0 as policy_fixture
    from tests.learning import test_ddo_double_play_producer_input_evidence_capture_v1 as a

    binding = a.DdoCaptureBindingV0(enabled=True, ledger_path=root / "ddo_ledger_v0.jsonl")
    a.bind_host_cycle_capture_context_v0(
        binding,
        event_ts_unix=sec,
        session_id=cfg["session_id"],
        cycle_index=1,
        repository_sha=cfg["n5_source"]["repository_sha"],
    )
    session = a.bind_capture_session_v0(binding)
    try:
        with pytest.MonkeyPatch.context() as case:
            case.setattr(policy_fixture, "_INSTRUMENT", cfg["canonical_instrument_id"])
            x = a._exit_input()
        a.evaluate_double_play_entry_exit_policy_v0(x, a.DoublePlayEntryExitPolicyV0())
    finally:
        a.reset_capture_session_v0(session)
    records = binding.captured_records
    (src,) = a._input_records(binding)
    timing = dict(
        canonical_decision_time_utc=src["event_time_utc"],
        market_sequence=1,
        mark_event_ts_unix=sec - 2,
        mark_receive_ts_unix=sec - 1,
        decision_input_available_ts_unix=sec,
    )
    capture = dict(
        cycle_id=src["cycle_id"],
        durable_ok=True,
        unpersisted_record_count=0,
        # The real host lists decision events only. Observation and input
        # siblings refer to the decision by decision_event_ref in the ledger.
        record_ids=[r["record_id"] for r in records if r["schema_name"] == "decision_event"],
    )
    cycle = dict(
        session_id=cfg["session_id"],
        ddo_capture=capture,
        shadow_decision_timing=timing,
        canonical_market_context_typed_estimate_present=True,
        instrument_id=cfg["canonical_instrument_id"],
    )
    quote = dict(
        sequence=1,
        event_ts_unix=sec - 2,
        mark_receive_ts_unix=sec - 1,
        canonical_instrument_id=cfg["canonical_instrument_id"],
        venue_instrument_id=cfg["native_instrument_id"],
        mark_px=float(ref_mark),
    )
    book = v.encode(
        dict(
            code="0",
            data=[
                dict(
                    ts=str((sec - 1) * 1000),
                    asks=[["99", "3", "0", "1"]],
                    bids=[["97", "3", "0", "1"]],
                )
            ],
        )
    )
    facts = root.parent / "facts"
    facts.mkdir()
    (facts / "book.json").write_bytes(book)
    receipt = dict(
        path="/api/v5/market/books",
        query=dict(instId=cfg["native_instrument_id"]),
        sha256=sha256(book).hexdigest(),
        received_at_unix=sec - 1,
    )
    (facts / "receipts.json").write_bytes(v.encode(dict(book=receipt)))
    quote.update(
        swap_public_facts=dict(
            relative_receipt="facts/receipts.json",
            decision_blocker=None,
            source_sha256=dict(book=receipt["sha256"]),
        ),
        price_basis_quote=dict(
            body_sha256=receipt["sha256"],
            endpoint=receipt["path"],
            event_ts_unix=sec - 1,
            acquired_at_unix=sec - 1,
            ask_px=99,
            bid_px=97,
        ),
    )
    for file, row in [("bridge_cycle_ledger.jsonl", cycle), ("market_data_sequence.jsonl", quote)]:
        (root / file).write_bytes(v.encode(row) + b"\n")
    return src["decision_event_ref"], src["producer_input_digest"]


@pytest.mark.usefixtures("n1_path_reservation")
def test_shadow_commit_from_ranked_host_and_ddo(env, approved, monkeypatch):  # noqa: F811
    from scripts.ops.scheduled_test_slots_v1 import host
    from src.experiments.double_play_study_store_v1 import locked, append, reader

    q = env.j
    d, sign = authorities(q.root)
    run = env.run
    revision = run.sha
    cfg = host.selection(run, 4, approved.sources(q))
    symbol = cfg["native_instrument_id"]
    session = run.session(4)
    t = run.created
    clock = [t - 5]
    for m in (v.signal, v.lock, ctl.registration):
        monkeypatch.setattr(m, "time_ns", lambda: clock[0] * NS)
    monkeypatch.setattr(ctl.study, "time_ns", lambda: clock[0] * NS)
    code = sealed(dict(revision=revision))
    (d.owner / "rules" / (code["sha256"] + ".json")).write_bytes(
        v.encode(d.wrap("rules", code["sha256"], code, sign("mandate")))
    )
    w = dict(
        start_ns=(t - 1) * NS,
        end_ns=(t + 7400) * NS,
        groups=[digest("group")],
        data=digest("fresh"),
    )
    p = dict(
        request=dict(instrument=symbol, windows=[{}]),
        calendar=[dict(shadow=w)],
        rule=code["sha256"],
        producer=digest("producer"),
        reviewer=digest("reviewer"),
        **strict(),
    )
    key = digest(p)
    o = order(4, symbol, revision, t * NS)
    _, identity = v.signal.scope(o, o["sha256"])
    model = dict(version=v.online.initial(v.signal.METRIC, digest("scope")), method="persistence")
    dev = sealed(
        dict(
            slot=1,
            role="DEVELOPMENT",
            status="MEASURED",
            authority="NONE",
            training_allowed=False,
            identity=identity,
            model=digest(model),
            data=digest("development"),
            session="scheduled-121-s1",
            decision="dev",
            manifest=digest("old"),
            decision_reason="NEGATIVE_NET",
            completed_ns=(t - 20) * NS,
            target_ns=(t - 25) * NS,
            step18=dict(delta="0.001", metric=v.signal.METRIC, unit=v.signal.UNIT, observed="0.01"),
        )
    )
    native = base_native(o)
    native["spec"].update(model=digest(model), trained_ns=(t - 30) * NS)
    native.update(completed={"1": dict(result=dev["sha256"], manifest=dev["body"]["manifest"])})
    ctx, o = registered(native, o, w)
    basis = v.precommit(o, dev, model, (t + 82) * NS, digest("group"))
    task = dict(
        step="SHADOW_BIND",
        block=0,
        slot=4,
        window=w,
        due=True,
        start_ns=w["start_ns"],
        end_ns=w["end_ns"],
    )
    basis = v.supply(d, p, task, "basis", None, basis, sign("assessor"))
    clock[0] = t + 1
    held = dict(
        study=key,
        block=0,
        slot=4,
        revision=revision,
        identity=run.identity(),
        window=digest(w),
        end_ns=w["end_ns"],
    )
    assert q.enqueue(run, requested=[4], study=held)
    q.change(run, 4, "QUEUED", "PREPARING", binding=dict(config=cfg))
    v.remember(q, run, task, cfg, key, basis, clock[0] * NS)
    state = dict(
        step="SHADOW_BIND",
        block=0,
        context=ctx,
        original_chain=digest([v.VERSION, key, d.identity]),
    )
    repo = q.root.parent / "study"
    repo.mkdir(mode=0o700)
    with locked(repo) as db:
        state = append(db, key, state, {}, clock[0] * NS)
        head = state["head"]
    ack = dict(head=head, task=task, context=ctx)
    c = SimpleNamespace(
        directory=d, p=p, key=key, cfg=dict(revision=revision), snapshot=lambda: ack
    )
    supply = originale.Archive(c, sign("producer"))

    def advance(message, next_step):
        nonlocal state
        proof = originals.verify(p, d, task, ctx, message["body"], clock[0] * NS)
        parent = ack["head"]
        receipt = dict(origin=proof, reviewer=p["reviewer"], digest=proof["entry"])
        (d.owner / "events" / (parent + ".json")).write_bytes(
            v.encode(d.wrap("events", parent, receipt, sign("reviewer")))
        )
        state.update(
            step=next_step, original_chain=digest([state["original_chain"], parent, proof])
        )
        with locked(repo) as db:
            state = append(db, key, state, dict(message, origin=proof), clock[0] * NS)
            ack["head"] = state["head"]
        task.update(step=next_step)
        with reader(repo) as db:
            assert originals.audit(db, p, d) == state["original_chain"]

    req = dict(reservation=held, config=cfg, session=session, study=key)
    message = supply("selection", head, req)
    s = message["body"]["data"]["selection"]
    ctl.study._check(
        ctx["native"],
        ctx["native"]["sha256"],
        4,
        o,
        s,
        dict(order=o["sha256"], selection=s["sha256"]),
    )
    ctx.update(
        selection=s,
        original_selection=originals.assignment(cfg, session, 4, revision, (t + 1) * NS),
    )
    advance(message, "SHADOW_COMMIT")
    q.change(run, 4, "PREPARING", "STARTING", binding=dict(config=cfg, dispatch_at=t + 2))
    home = q.root / session
    evidence = home / "sources" / "shadow" / session / "evidence"
    evidence.mkdir(parents=True)
    a = originals.ranked.read_ranked_run_slot_v1(cfg)
    adm = dict(
        occupancy=a.reference(),
        selection_digest=a.selection.integrity_digest,
        selection_root=str(a.selection_root),
        ranking_root=cfg["n5_source"]["ranking_root"],
        universe_root=cfg["n5_source"]["universe_root"],
    )
    profile = dict(
        cfg,
        slot4_position_binding=dict(session_id=session, assignment=a.reference()),
        shadow_entry_admission=adm,
    )
    (home / "slot-gebunden.json").write_bytes(v.encode(profile))
    (evidence / "repo_sha.txt").write_text(revision)
    (evidence / "session_manifest.json").write_bytes(
        v.encode(
            dict(
                session_id=session,
                lane_id="LANE_4",
                n5_assignment=a.reference(),
                venue_instrument_id=symbol,
                canonical_instrument_id=cfg["canonical_instrument_id"],
            )
        )
    )
    (evidence / "planned_actual_timestamps.json").write_bytes(
        v.encode(dict(started_wall=t + 3, planned_duration_seconds=7200))
    )
    clock[0] = t + 4
    query = dict(task=task, session=session, head=ack["head"])
    assert supply("shadow", ack["head"], query) is None
    ref, origin = capture_exit(evidence, cfg, t + 20)
    clock[0] = t + 21
    observation = exit_observation(session, symbol, ref, origin, t)
    source = dict(observation=observation, known_ns=(t + 21) * NS)
    v.supply(d, p, task, "decision", session, source, sign("assessor"))
    message = supply("shadow", ack["head"], query)
    assert message is not None
    assert message == originale.Archive(c)("shadow", ack["head"], query)
    data = message["body"]["data"]
    record = shadow.record(o, data["prediction"], s, data["observation"]["body"])
    assert record["body"]["decision"] == ref and record["body"]["target_ns"] == (t + 82) * NS
    ctx["commit"] = sealed(dict(record=record, prediction=basis["prediction"]))
    advance(message, "SHADOW_OUTCOME")
    assert supply("shadow", ack["head"], dict(query, head=ack["head"])) is None
    clock[0] = t + 23
    first = mark((t + 22) * NS, "100", symbol)
    with pytest.raises(ValueError, match="SIGNATURE|SIGNER|signature|KEY"):
        v.supply(d, p, task, "start", session, first, sign("producer"))
    saved = v.supply(d, p, task, "start", session, first, sign("assessor"))
    clock[0] = t + 83
    assert v.supply(d, p, task, "start", session, first, sign("assessor")) == saved
    with pytest.raises(ValueError, match="CONFLICT"):
        v.supply(d, p, task, "start", session, mark((t + 22) * NS, "97", symbol), sign("assessor"))
    v.supply(d, p, task, "target", session, mark((t + 82) * NS, "101", symbol), sign("assessor"))
    v.supply(
        d,
        p,
        task,
        "protection",
        session,
        dict(known_ns=(t + 20) * NS, decision=ref, reference=None),
        sign("assessor"),
    )
    clock[0] = t + 7204
    # Neither a proposed outcome nor two signed prices replace the missing final bundle.
    assert supply("shadow", ack["head"], dict(query, head=ack["head"])) is None
    book = evidence.parent / "facts" / "book.json"
    first_book = book.read_bytes()
    book.write_bytes(first_book.replace(b'"3"', b'"2"'))
    with reader(repo) as db, pytest.raises(ValueError, match="BOOK_SOURCE"):
        originals.audit(db, p, d)
    book.write_bytes(first_book)
    path = d.owner / "measurements" / (v.locator(p, task, "decision", session) + ".json")
    signed = path.read_bytes()
    path.unlink()
    cold(repo, d, p, state["original_chain"], missing=True)
    with reader(repo) as db, pytest.raises(FileNotFoundError):
        originals.audit(db, p, d)
    path.write_bytes(signed)
    cold(repo, d, p, state["original_chain"])
    target = evidence / "market_data_sequence.jsonl"
    initial = target.read_bytes()
    target.write_bytes(initial.replace(b"98.0", b"93.0"))
    with reader(repo) as db, pytest.raises(ValueError, match="DECISION"):
        originals.audit(db, p, d)
    target.write_bytes(initial)
    ledger = evidence / "ddo_ledger_v0.jsonl"
    saved_ledger = ledger.read_bytes()
    rows = [json.loads(line) for line in saved_ledger.splitlines()]
    obs = next(
        r for r in rows if r["payload"]["schema_name"] == "double_play_entry_exit_observation"
    )
    obs["payload"]["decision_event_ref"] = "ddo.dec:" + "0" * 24
    ledger.write_bytes(v.encode(obs) + b"\n" + saved_ledger)
    with reader(repo) as db, pytest.raises(ValueError, match="FIRST_EXIT"):
        originals.audit(db, p, d)
    ledger.write_bytes(saved_ledger)
    with reader(repo) as db:
        assert originals.audit(db, p, d) == state["original_chain"]
