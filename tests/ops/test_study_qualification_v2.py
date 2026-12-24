"""Offline admission, receipts and independent participant protocol."""

import json
import socket
import threading
import pytest

from scripts.ops.autonomy_control_v1 import eignung, rollen
from src.experiments.double_play_comparison_lock_v1 import digest, encode


def test_inventory(tmp_path):
    root = tmp_path.resolve()
    with pytest.raises(ValueError, match="INCOMPLETE"):
        eignung.inventory(root)
    for name in eignung.LEDGERS:
        (root / name).write_bytes(b"abc")
    first = eignung.inventory(root)
    assert first["bytes"] == 9 and first["largest"] == 3
    (root / eignung.LEDGERS[0]).write_bytes(b"def")
    assert eignung.inventory(root)["content"] != first["content"]
    (root / "link").symlink_to(root / eignung.LEDGERS[1])
    with pytest.raises(ValueError, match="ARCHIVE_PATH"):
        eignung.inventory(root)


@pytest.mark.parametrize(
    "case", ["duration", "commit", "host", "early", "late", "archive", "ledger", "missing", "small"]
)
def test_operational_load_rejects(case):
    host = digest("receiver")
    files = dict(
        content=digest("files"),
        largest=4,
        bytes=12,
        evidence_bytes=12,
        ledgers=dict.fromkeys(eignung.LEDGERS, 4),
    )
    end = 10 + eignung.DURATION * 10**9
    trace = dict(
        dispatch=dict(selection=1, started=10),
        shadow_commit=dict(started=10, witness=11),
        capture=dict(started=10, observed=12),
        shadow_finish=dict(scheduled_end=end, reviewed=end + 1),
    )
    row = dict(
        mode="concurrent",
        environment=host,
        archive=digest(files),
        bytes=12,
        minimum_bytes=10,
        trace={k: dict(points=v) for k, v in trace.items()},
        parallel=dict(start_ns=1, end_ns=end + 1),
    )
    limits = dict(shadow_bytes=12, minimum_bytes=10, session_extra_bytes=1)

    def verify():
        eignung.check_run("concurrent", row, host, files, limits)

    verify()
    if case == "duration":
        trace["shadow_finish"]["scheduled_end"] = 15
    elif case == "commit":
        trace["dispatch"]["started"] = 9
    elif case == "host":
        row["environment"] = digest("different")
    elif case == "early":
        row["parallel"]["end_ns"] = end
    elif case == "late":
        row["parallel"]["start_ns"] = end
    elif case == "archive":
        row["archive"] = digest("unbound")
    elif case == "ledger":
        limits["shadow_bytes"] = 3
    elif case == "missing":
        files["ledgers"].pop(eignung.LEDGERS[0])
        row["archive"] = digest(files)
    else:
        limits["minimum_bytes"] = row["minimum_bytes"] = 13
    with pytest.raises(ValueError, match="STUDY_"):
        verify()


@pytest.mark.parametrize("bad", [0, -1, None, True, 0.5, 1000001])
def test_precommitted_thresholds(bad):
    plan = dict(
        environment=digest(0),
        archives=dict.fromkeys(eignung.MODES, {}),
        minimum_bytes=1,
        horizon_seconds=60,
        session_extra_bytes=1,
        minimum_pairs=1,
        minimum_windows=2,
        minimum_decisions=1,
        reached_ppm=1000000,
        delivery_ppm=500000,
        yield_ppm=bad,
    )
    with pytest.raises(ValueError, match="STUDY_QUALIFICATION"):
        eignung.policy(dict(operations=dict(qualification=plan)))


def test_lost_opportunities():
    plan = dict(
        minimum_windows=2,
        minimum_decisions=1,
        reached_ppm=1000000,
        delivery_ppm=500000,
        yield_ppm=500000,
    )
    idle = dict(attempts=[])
    attempt = dict(attempts=[dict(state="RETURNED")])
    slots = [attempt, idle, attempt, idle]

    def evaluate(first, second):
        return eignung.evaluate(plan, [[{}] * first, [{}] * second], slots)

    empty = evaluate(1, 0)
    assert empty["result"] == "INSUFFICIENT" and empty["delivery_ppm"] is None
    assert empty["yield_ppm"] == 0 and empty["reached"] == 2
    partial = evaluate(2, 1)
    assert partial["result"] == "FAIL" and partial["decisions"] == 1
    assert evaluate(5, 2)["result"] == "PASS"
    assert evaluate(7, 0)["delivery_ppm"] == 1000000
    slots[2] = idle
    assert evaluate(7, 0)["result"] == "FAIL"
    plan["minimum_decisions"] = 2
    assert evaluate(7, 0)["result"] == "INSUFFICIENT"
    slots[0] = idle
    with pytest.raises(ValueError, match="WITHOUT_START"):
        evaluate(5, 0)
    with pytest.raises(ValueError, match="DENOMINATOR"):
        eignung.evaluate(plan, [], [])


def test_roles_and_revocation(monkeypatch):
    assert sum(map(len, rollen.FACTS.values())) == 19
    assert {v for group in rollen.FACTS.values() for v in group.values()} == rollen.ROLES - set(
        rollen.PROCESSES
    )
    monkeypatch.setattr(rollen.ctl, "paused", lambda: True)
    with pytest.raises((ValueError, RuntimeError), match="HOST_WATCH_DISABLED"):
        rollen.run(
            "a" * 40,
            digest(1),
            "design",
            permitted=lambda *_: True,
            exchange=lambda x: pytest.fail(),
            stop=threading.Event(),
        )


@pytest.mark.parametrize("action", ["FACT", "SIGN", "STALE", "DENY"])
def test_local_role_channel(action):
    rev, study = "a" * 40, digest("study")
    role = "reviewer" if action == "SIGN" else "forecast"
    local, peer = socket.socketpair()
    with local, peer:
        permit, exchange = rollen.channel(local, rev, study, role)
        assert not permit("design", study, rev)

        def reply():
            with peer.makefile("rb") as f:
                request = json.loads(f.read(int.from_bytes(f.read(4), "big")))
                packet = encode(
                    dict(
                        request=digest(request if action != "STALE" else "old"),
                        value=request["action"] == action,
                    )
                )
                peer.sendall(len(packet).to_bytes(4, "big") + packet)

        t = threading.Thread(target=reply)
        t.start()
        try:
            if action == "STALE":
                with pytest.raises(ValueError, match="CHANNEL_REPLY"):
                    exchange({})
            elif action == "DENY":
                assert not permit(role, study, rev)
            else:
                assert exchange({}) is True
        finally:
            t.join(timeout=5)
        assert not t.is_alive()


def test_closed_budget_for_unequal_archives(tmp_path):
    from src.experiments import double_play_study_provenance_v3 as origin

    for size in (99, 100, 101):
        folder = tmp_path.resolve() / str(size)
        folder.mkdir()
        for name in eignung.LEDGERS:
            (folder / name).write_bytes(b"t" * 30)
        (folder / "extra").write_bytes(b"s" * (size - 90))
        inventory = eignung.inventory(folder)
        assert inventory["bytes"] == size and inventory["largest"] == 30
        if size > 100:
            with pytest.raises(ValueError, match="SIZE"):
                origin._inventory(folder, 100)
        else:
            assert origin._inventory(folder, 100)


@pytest.mark.parametrize(
    "second,status", [("EXIT", "FAIL"), ("UNKNOWN", "INSUFFICIENT"), ("NO_EXIT", "PASS")]
)
def test_unconfirmed_denominator(second, status):
    from scripts.ops.autonomy_control_v1 import abnahme

    policy = dict(
        minimum_windows=2,
        minimum_decisions=1,
        minimum_pairs=1,
        reached_ppm=1000000,
        yield_ppm=500000,
        delivery_ppm=1000000,
    )
    rows = [
        dict(
            block=i,
            opportunity=dict(status=result),
            confirmed=not i,
            reviewed=not i,
            credited=not i,
            primary=None,
        )
        for i, result in enumerate(("EXIT", second))
    ]
    ledger = abnahme.summarize(rows, ["early"])
    slots = [dict(attempts=[dict(state="RETURNED")])] * 4
    outcome = eignung.evaluate(policy, [[{}] * 7, []], slots, balance=ledger)
    assert outcome["result"] == status
    assert outcome["confirmed_delivery_ppm"] == 1000000
    assert outcome["delivery_ppm"] == (500000 if second == "EXIT" else 1000000)
    rows[0]["reviewed"] = False
    assert (
        eignung.evaluate(policy, [[{}] * 5, []], slots, balance=abnahme.summarize(rows, ["early"]))[
            "result"
        ]
        != "PASS"
    )


def test_incomplete_original_stays_unknown(tmp_path):
    from scripts.ops.autonomy_control_v1 import abnahme

    session = "scheduled-123-s4"
    a = dict(
        session=session, state="RETURNED", reason="SHADOW_BUNDLE_VERIFIED", expired_unused=False
    )
    slot = dict(attempts=[a])
    base = tmp_path.resolve()
    evidence = base / session / "sources" / "shadow" / session / "evidence"
    evidence.mkdir(parents=True)

    def status():
        return abnahme.opportunity(base, slot, 5000)["status"]

    assert status() == "UNKNOWN"
    for file in eignung.LEDGERS:
        (evidence / file).write_bytes(b'{"payload":{}}\n')
    assert status() == "NO_EXIT"
    a["reason"] = "SHADOW4_ABORT_VERIFIED"
    assert status() == "UNKNOWN"
    a["reason"] = "SHADOW_BUNDLE_VERIFIED"
    (evidence / eignung.LEDGERS[0]).write_bytes(b'{"payload":{}}\n{')
    assert status() == "UNKNOWN"


@pytest.mark.parametrize("side,sign", [("LONG", "2"), ("SHORT", "-2")])
def test_primary_join_is_not_a_reversal_count(side, sign):
    from scripts.ops.autonomy_control_v1 import abnahme
    from src.experiments.double_play_comparison_lock_v1 import sealed

    events = [
        dict(kind="EXIT", decision=str(i), target=value)
        for i, value in enumerate(("2", sign, "-2"))
    ]
    report = sealed(
        dict(
            primary=dict(status="MEASURED", decision="1"),
            execution_coverage=dict(changed=True, filled=2, reached=2),
        )
    )
    ctx = dict(report=report, regime="late", tape=sealed(dict(events=events)))
    window = dict(report=report["sha256"], regime="late", side=side)
    event = abnahme.primary(ctx, window)
    assert event["side"] == side and event["index"] == 1
    row = dict(
        block=0,
        primary=event,
        regime="late",
        opportunity=dict(status="EXIT"),
        confirmed=True,
        reviewed=True,
        credited=True,
    )
    result = abnahme.summarize([row], ["early", "late"])
    assert len(result["missing"]) == 3
    assert sum(c["blocks"] for c in result["turn_targets"]) == 1
    row["credited"] = False
    assert len(abnahme.summarize([row], ["early", "late"])["missing"]) == 4
    with pytest.raises(ValueError, match="JOIN"):
        abnahme.primary(ctx, dict(window, regime="early"))


@pytest.mark.parametrize(
    "role,group",
    [("producer", "inbox"), ("reviewer", "reviews"), ("assessor", "phases"), ("supplier", None)],
)
def test_peer_restart_renewal_and_child(tmp_path, role, group):
    from concurrent.futures import ThreadPoolExecutor
    from nacl.signing import SigningKey
    from src.ops.filegate_recovery_authority_v1 import _signed
    from scripts.ops.autonomy_control_v1 import gegenstelle as peer

    key = SigningKey.generate()
    home = tmp_path.resolve() / role
    home.mkdir(mode=0o700)
    rev = "a" * 40
    binding = dict(
        study=digest("p"),
        revision=rev,
        role=role,
        trust=digest("trust"),
        public=bytes(key.verify_key).hex(),
        previous=None,
        expires_ns=100,
        authority="NONE",
    )
    tick = [1]

    def exercise(b, case):
        body = dict(trust=b["trust"], group=group, key=digest("key"), domain=peer.DOMAIN, value={})
        if role == "supplier":
            body = dict(
                trust=b["trust"], schema="study.delivery.v2", study=b["study"], authority="NONE"
            )

        def respond(scope, action, value):
            assert scope == b and action == "SIGN" and value == body
            if case == "expire":
                tick[0] = b["expires_ns"]
            return _signed(value, key)

        def run(remote):
            with remote:
                return peer.serve(
                    remote,
                    home,
                    b,
                    permitted=lambda scope: scope == b,
                    resolve=respond,
                    clock=lambda: tick[0],
                )

        local, remote = socket.socketpair()
        with ThreadPoolExecutor(max_workers=1) as pool:
            result = pool.submit(run, remote)
            with local:
                permit, exchange = rollen.channel(local, rev, b["study"], role)
                if case == "stale":
                    with pytest.raises(ValueError, match="STALE"):
                        result.result(timeout=3)
                    return
                assert permit(role, b["study"], rev)
                if case == "expire":
                    with pytest.raises((ValueError, OSError)):
                        exchange(body)
                    with pytest.raises(ValueError, match="PAUSED"):
                        result.result(timeout=3)
                    return
                assert exchange(body) == _signed(body, key)
            assert result.result(timeout=3) == "STOPPED"

    exercise(binding, "normal")
    exercise(binding, "restart")
    exercise(binding, "expire")
    renewed = dict(binding, previous=digest(binding), expires_ns=200)
    exercise(renewed, "renew")
    child = dict(renewed, study=digest("c"), previous=digest(renewed))
    exercise(child, "child")
    exercise(renewed, "stale")
    exercise(binding, "stale")


def test_separate_benchmark_and_evidence_limits(tmp_path):
    root = tmp_path.resolve()
    evidence = root / "evidence"
    evidence.mkdir()
    raw = root / "swap-public-facts"
    raw.mkdir()
    for name in eignung.LEDGERS:
        (evidence / name).write_bytes(b"a" * 4)
    (raw / "mark.json").write_bytes(b"b" * 4)
    (root / "irrelevant").write_bytes(b"z" * 100)
    files = eignung.inventory(root, workload=True)
    assert files["bytes"] == 16 and files["evidence_bytes"] == 12
    assert files["evidence_bytes"] == eignung.inventory(evidence)["bytes"]
    (raw / "mark.json").write_bytes(b"c" * 4)
    assert eignung.inventory(root, workload=True)["content"] != files["content"]
    (evidence / "extra").write_bytes(b"z" * 3)
    assert eignung.inventory(root, workload=True)["evidence_bytes"] == 15
    (raw / "link").symlink_to(evidence)
    with pytest.raises(ValueError, match="ARCHIVE_PATH"):
        eignung.inventory(root, workload=True)


@pytest.mark.parametrize("change", ["late", "misaligned", "early", "different", "valid"])
def test_fixed_measurement_cutoffs(change):
    from types import SimpleNamespace
    from scripts.ops.autonomy_control_v1 import abnahme

    q = dict(
        environment=digest(0),
        archives=dict.fromkeys(eignung.MODES, {}),
        minimum_bytes=1,
        session_extra_bytes=1,
        minimum_pairs=1,
        minimum_windows=1,
        minimum_decisions=1,
        horizon_seconds=60,
        reached_ppm=1,
        delivery_ppm=1,
        yield_ppm=1,
    )
    ns = 10**9
    c = SimpleNamespace(
        cfg=dict(operations=dict(qualification=q)),
        p=dict(
            originals=dict(timing=dict(shadow_commit=2 * ns), measurement=dict(uncertainty_ns=100))
        ),
    )
    at = {"late": 100 * ns, "early": 63 * ns, "misaligned": 70 * ns + 1}.get(change, 70 * ns)
    record = dict(
        order=dict(
            body=dict(
                pair=dict(compatibility=dict(horizon_seconds=61 if change == "different" else 60))
            )
        ),
        prediction=dict(body=dict(target_ns=at)),
    )
    task = dict(start_ns=ns, end_ns=100 * ns)
    if change == "valid":
        assert abnahme.basis(c, task, record) == (10 * ns, 70 * ns)
    else:
        with pytest.raises(ValueError, match="TICKS"):
            abnahme.basis(c, task, record)


def test_inert_demo_and_power():
    import plistlib
    from scripts.ops.autonomy_control_v1 import messauftrag as ma, steuerung, rollenplan

    assert plistlib.loads(steuerung.disabled_demo()) == {
        "Label": steuerung.labels[3],
        "ProgramArguments": ["/usr/bin/false"],
        "Disabled": True,
        "RunAtLoad": False,
    }
    assert ma.horizon() == 60
    design = dict(alpha=".05", alternative=".8", power=".8", variants=1, budget=1, capacity=512)
    grid = ma.power(design, 1, [24, 28, 29, 30, 31])
    assert [r["blocks"] for r in grid["results"] if r["power_sufficient"]] == [28, 31]
    assert not ma.power(design, 3, [31])["results"][0]["power_sufficient"]
    assert grid["authority"] == "NONE"
    with pytest.raises(ValueError):
        ma.power(design, 2, [513])
    duties = rollenplan.responsibilities()
    assert len(duties) == 13 and sum(len(r["parts"]) for r in duties.values()) == 19
    assert sum(r["process"] for r in duties.values()) == 10


def test_inventory_is_not_a_development_pair(tmp_path):
    from scripts.ops.autonomy_control_v1 import messauftrag
    from src.experiments.double_play_comparison_lock_v1 import sealed

    tmp_path = tmp_path.resolve()
    for slot in (1, 2):
        session = f"scheduled-19-s{slot}"
        folder = tmp_path / session
        folder.mkdir()
        f = folder / "economics-study-v1.json"
        batch = dict(slot=slot, session=session, native="X", instrument="X", revision="a" * 40)
        f.write_bytes(encode(sealed(dict(action="HOLD", batch=batch))))
    rows = messauftrag.inventory(tmp_path)
    assert [r["action"] for r in rows] == ["HOLD", "HOLD"]
    f.write_bytes(f.read_bytes().replace(b"HOLD", b"PAIRED"))
    with pytest.raises(ValueError):
        messauftrag.inventory(tmp_path)


@pytest.mark.parametrize("role", sorted(rollen.ROLES | {"benchmark", "mandate", "issuer"}))
def test_independent_rehearsal(tmp_path, role):
    from nacl.signing import SigningKey
    from src.ops.filegate_recovery_authority_v1 import _signed
    from scripts.ops.autonomy_control_v1 import rollenplan as rp, vorbereitung as v, steuerung
    from tests.ops.test_double_play_study_provenance_v3 import authorities

    root = tmp_path.resolve()
    (root / "receiver").mkdir()
    directory, sign = authorities(root / "receiver")
    keys = {r: SigningKey.generate() for r in rp.NAMES - directory.keys.keys()}
    public = {r: bytes(k.verify_key).hex() for r, k in keys.items()}
    spec = dict(
        schema=rollen.VERSION,
        source_key=public.pop("supplier"),
        uncertainty_ns=1,
        partners=public,
        methods={
            k: digest(k) for k in ("finality", "phase", "dependence_basis", "stationarity_basis")
        },
    )
    roster = {
        r: {k: digest([r, k]) for k in ("operator", "principal", "service", "home", "revocation")}
        for r in rp.NAMES
    }
    scope = digest(["synthetic", role])
    req = rp.requests(directory, spec, scope, roster)
    bad = dict(roster, producer=dict(roster["producer"], principal=roster["reviewer"]["principal"]))
    with pytest.raises(ValueError, match="SEPARATION"):
        rp.requests(directory, spec, scope, bad)
    with pytest.raises(ValueError):
        rp.assignments(directory, dict(spec, source_key=directory.keys["issuer"]))
    for r, challenge in req.items():
        folder = root / "roles" / r
        folder.mkdir(parents=True)
        checks = {}
        for i, name in enumerate(rp.CHECKS, 1):
            evidence = encode([r, name])
            (folder / (name + ".evidence")).write_bytes(evidence)
            event = dict(
                request=digest(challenge),
                check=name,
                at_ns=i,
                result="PASS",
                source=steuerung.sha(evidence),
            )
            checks[name] = digest(event)
            (folder / (name + ".json")).write_bytes(encode(event))
        body = dict(
            request=digest(challenge), checks=checks, authority="NONE", at_ns=10, expires_ns=30
        )
        packet = _signed(body, keys[r]) if r in keys else sign(r)(body)
        (folder / "receipt.json").write_bytes(encode(packet))
    prepared = dict(roles=req, plan={}, reasons=[])
    request = dict(limits=dict(from_ns=20))
    assert len(v.review(request, prepared, root / "roles", 12)["roles"]) == 13
    with pytest.raises(ValueError):
        v.review(request, prepared, root / "roles", 20)
    with pytest.raises(ValueError):
        rp.verify(req, root / "roles", 30)
    with pytest.raises(ValueError):
        rp.verify(rp.requests(directory, spec, digest("another"), roster), root / "roles", 12)
    path = root / "roles" / role / "withdraw.evidence"
    original = path.read_bytes()
    path.write_bytes(b"changed")
    with pytest.raises(ValueError, match="SOURCE"):
        rp.verify(req, root / "roles", 12)
    path.write_bytes(original)
    (path.parent / "receipt.json").unlink()
    with pytest.raises(FileNotFoundError):
        rp.verify(req, root / "roles", 12)


def test_forecast_does_not_reserve(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from scripts.ops.autonomy_control_v1 import ressourcen

    root = tmp_path.resolve()
    root.chmod(0o700)
    c = SimpleNamespace(key=digest("plan"), p={"request": {"windows": [1, 2]}})
    claim = dict(binding=digest("scope"), bytes={"1": 100, "2": 50})
    monkeypatch.setattr(ressourcen, "proposal", lambda _: (root, {"1": root, "2": root}, claim))
    amounts = []

    def capacity(folder, *, planned):
        amounts.append(planned)
        return dict(
            status="STOP" if planned > 200 else "OK",
            memory_pressure="NORMAL",
            load_per_cpu=0,
            cpu_busy=False,
        )

    monkeypatch.setattr(ressourcen.store, "capacity", capacity)
    assert ressourcen.inspect(c) == "OK"
    assert ressourcen.inspect(c, projected_blocks=3) == "STORAGE_STOP"
    assert amounts == [100, 50, 250, 125]
    with pytest.raises(ValueError, match="PROJECTION_ONLY"):
        ressourcen.inspect(c, commit=True, projected_blocks=3)
    assert not list(root.iterdir())
