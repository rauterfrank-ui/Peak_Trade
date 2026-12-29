"""Run one shared public question through four native histories and two prior-only controls."""

import json
import os
import subprocess
import sys
from copy import deepcopy
from dataclasses import replace
from pathlib import Path

import pytest

from src.learning import stunde_null_dual_a_v1 as dual
from tests.learning import test_stunde_null_meta_a_v1 as owner
from tests.learning import test_stunde_null_slot3_public_v1 as public
from tests.learning.test_stunde_null_slot3_public_v1 import (
    approved as approved,
)
from tests.learning.test_stunde_null_slot3_public_v1 import (
    case as case,
)
from tests.learning.test_stunde_null_slot3_public_v1 import (
    env as env,
)
from tests.learning.test_stunde_null_slot3_public_v1 import (
    five as five,
)
from tests.learning.test_stunde_null_slot3_public_v1 import (
    n1_path_reservation as n1_path_reservation,
)

run = owner.RUN
slots = (1, 4, 2, 5)
dg = dual.digest
ns = 10**9
prior = run.created * ns - 1


def question():
    data = owner.bundle()["body"]
    shared = data["shared"]["body"]
    shared["receipt"] = dg(
        dict(
            input=dict(question=shared["question"], known_ns=shared["known_ns"]),
            cutoff_ns=shared["cutoff_ns"],
        )
    )
    data["shared"] = dual.sealed(shared)
    data["views"] = [
        dual.sealed(dict(v["body"], case=data["shared"]["sha256"])) for v in data["views"]
    ]
    return dual.sealed(data)


@pytest.mark.usefixtures("n1_path_reservation")
@pytest.mark.parametrize("mode", ["TEST", "LEARNING"])
def test_from_public_owner(five, tmp_path, monkeypatch, mode):
    c = five
    p = public.freeze(c, public.plan(c, mode), mode)
    receipt = public.ready(c)
    bundle = public.public.study_roles(
        c.base,
        c.run,
        p,
        plan_pin=p["sha256"],
        mode=mode,
        cutoff_ns=c.clock.time_ns(),
        receipt_pin=receipt,
    )
    root = tmp_path.resolve() / "stunde-null-dual-a"
    root.mkdir()
    monkeypatch.setattr(dual, "time_ns", c.clock.time_ns)
    packet = dual.bind(
        root,
        c.run,
        bundle,
        bundle_pin=bundle["sha256"],
        plans={"1": None, "2": None},
        locks={str(s): None for s in slots},
        veto=False,
    )
    assert (
        packet["body"]["native"] == c.clock.native
        and packet["body"]["case"] == bundle["body"]["shared"]["sha256"]
    )


def exercise(path, mp, *, price=102, missing=(), no_lock=(), gap=False):
    root = path / "stunde-null-dual-a"
    root.mkdir(parents=True)
    source = path / "originals"
    bundle = question()
    clock = [prior]
    mp.setattr(dual, "time_ns", lambda: clock[0])
    rows = {s: owner.native.series(source, s, (103, 98)) for s in slots}
    pins = {}
    for s in (1, 2):
        pins[str(s)] = (
            None if s in missing else dual.freeze(root, run, s, rows[s], veto=False)["sha256"]
        )
    clock[0] = owner.BEFORE if not gap else owner.BEFORE + ns
    locks = {str(s): None if s in no_lock else owner.freeze(rows[s], bundle, mp) for s in slots}
    common = dual.bind(
        root, run, bundle, bundle_pin=bundle["sha256"], plans=pins, locks=locks, veto=False
    )
    clock[0] = owner.AFTER
    mp.setattr(dual.start, "time_ns", lambda: clock[0])
    for s in slots:
        tail = rows[s][-1][1]
        previous = dual.store.read_v1(tail / "core/forward.json")
        close = price[s] if isinstance(price, dict) else price
        entry, _ = owner.native._one(source, s, 2, close, (tail, dg(previous)))
        rows[s].append(entry)
    return root, bundle, common["sha256"], rows, clock


def take(data, slot):
    root, bundle, key, rows, _ = data
    return dual.regular(root, run, bundle, slot, rows[slot], trusted=key, veto=False)


def assess(data, slot, packet, prefix):
    root, bundle, key, rows, _ = data
    return dual.review(
        root,
        run,
        bundle,
        slot,
        rows[slot],
        prefix,
        trusted=key,
        receipt_pin=packet["sha256"],
        veto=False,
    )


def snapshot(root):
    return {
        p.relative_to(root): (p.stat().st_ino, p.read_bytes())
        for p in root.rglob("*")
        if p.is_file()
    }


def measure(data, slot, packet):
    root, bundle, key, rows, _ = data
    return dual.forecast(
        root, run, bundle, slot, rows[slot], trusted=key, receipt_pin=packet["sha256"], veto=False
    )


def resume(data, slot, packet, result=None):
    root, bundle, key, rows, _ = data
    prior = rows[dual.PAIRS[slot]][:-1] if result and result["body"]["plan"] else ()
    return dual.reopen(
        root,
        run,
        bundle,
        slot,
        rows[slot],
        trusted=key,
        receipt_pin=packet["sha256"],
        comparison_pin=result and result["sha256"],
        prefix=prior,
        veto=False,
    )


def test_dual(tmp_path, monkeypatch):
    outcomes = []
    for price, label, delta, fraction in [(102, 1, -0.25, "-1/4"), (98, 0, 0.75, "3/4")]:
        x = exercise(tmp_path.resolve() / str(price), monkeypatch, price=price)
        root, bundle, key, rows, _ = x
        original = snapshot(root.parent / "originals")
        shared = dual.read(dual.store.read_v1(root / "case.json"), key)
        assert len({r["session"] for r in shared["roles"]}) == 5
        assert {r["case"] for r in shared["roles"]} == {shared["case"]}
        assert shared["native"] == "ETH-USDT-SWAP"
        collected = {}
        for slot in (4, 5, 1, 2):
            packet = take(x, slot)
            collected[slot] = packet
            p = packet["body"]
            assert p["value"] == label and [r["n_after"] for r in p["lineage"]] == [1, 2, 3]
            assert p["scope"]["slot"] == slot and p["lineage"][-1]["session"] == run.session(slot)
            forecast = measure(x, slot, packet)
            f = forecast["body"]["measurement"]["body"]
            assert f["pair"]["reduction"] == delta and f["next_n"] == 3
            assert f["action"] == "HOLD" and f["learning"] == p["lineage"][-1]["learning_digest"]
            assert resume(x, slot, packet) == packet
            if slot in dual.PAIRS:
                ref = dual.PAIRS[slot]
                result = assess(x, slot, packet, rows[ref][:-1])
                y = result["body"]
                assert y["status"] == "SCORED" and y["regular"] == packet["sha256"]
                assert y["learning"] == f["learning"] and y["reduction"] == fraction
                assert y["plan"] == shared["plans"][str(ref)] and y["reference"] == ref
                assert all(y[k] == v for k, v in dual.LIMITS.items())
                assert resume(x, slot, packet, result) == result
                assert not (root / f"regular-{ref}.json").exists()
        assert len({p["body"]["lineage"][-1]["learning_digest"] for p in collected.values()}) == 4
        outcomes.append((key, collected))
        assert snapshot(root.parent / "originals") == original
    assert outcomes[0][0] == outcomes[1][0]
    for slot in slots:
        a, b = [o[slot]["body"]["lineage"] for _, o in outcomes]
        assert a[:2] == b[:2] and a[-1]["model_before"] == b[-1]["model_before"]
        assert a[-1]["model_after"] != b[-1]["model_after"]

    # Move only the paper control. Same pre-registration and byte-identical siblings.
    x = exercise(tmp_path.resolve() / "mixed", monkeypatch, price={1: 102, 2: 102, 4: 102, 5: 98})
    assert x[2] == outcomes[0][0]
    for slot in slots:
        current = take(x, slot)
        assert current == outcomes[int(slot == 5)][1][slot]
        if slot in dual.PAIRS:
            check = assess(x, slot, current, x[3][dual.PAIRS[slot]][:-1])
            assert check["body"]["reduction"] == ("3/4" if slot == 5 else "-1/4")


def test_missing_is_local_and_no_rebinding(tmp_path, monkeypatch):
    x = exercise(tmp_path.resolve(), monkeypatch, missing=(2,), no_lock=(5,))
    root, bundle, key, rows, _ = x
    packet = take(x, 5)
    result = assess(x, 5, packet, ())
    assert result["body"]["status"] == "NO_FROZEN_PLAN" and "reduction" not in result["body"]
    assert resume(x, 5, packet, result) == result
    with pytest.raises(ValueError, match="NO_LOCK"):
        measure(x, 5, packet)
    with pytest.raises(ValueError, match="UNREGISTERED"):
        assess(x, 5, packet, rows[2][:-1])
    with pytest.raises(ValueError, match="CLOSED"):
        dual.freeze(root, run, 2, rows[2][:-1], veto=False)
    case = dual.read(dual.store.read_v1(root / "case.json"), key)
    with pytest.raises(ValueError, match="IMMUTABLE"):
        dual.bind(
            root,
            run,
            bundle,
            bundle_pin=bundle["sha256"],
            plans={"1": None, "2": None},
            locks=case["locks"],
            veto=False,
        )
    assert resume(x, 5, packet) == packet
    assert assess(x, 4, take(x, 4), rows[1][:-1])["body"]["status"] == "SCORED"


def test_reject_leaks_and_orphans(tmp_path, monkeypatch):
    x = exercise(tmp_path.resolve(), monkeypatch)
    root, bundle, key, rows, _ = x
    packet = take(x, 4)
    baseline = snapshot(root)
    prefix = rows[1][:-1]
    for wrong in (rows[4][:-1], rows[2][:-1], rows[1], prefix[:1], prefix[::-1], prefix * 2):
        with pytest.raises(ValueError):
            assess(x, 4, packet, wrong)
    with pytest.raises(ValueError, match="REGULAR"):
        assess(x, 4, dual.sealed(dict(packet["body"], value=0)), prefix)
    with pytest.raises(ValueError, match="LINEAGE"):
        dual.regular(root, run, bundle, 4, rows[1], trusted=key, veto=False)
    with pytest.raises(ValueError, match="CASE"):
        dual.regular(root, replace(run, attempt=2), bundle, 4, rows[4], trusted=key, veto=False)
    with pytest.raises(ValueError, match="SLOT"):
        dual.regular(root, run, bundle, 3, rows[4], trusted=key, veto=False)
    for s in (3, 4, 5, True):
        with pytest.raises(ValueError, match="REFERENCE"):
            dual.freeze(root, run, s, rows[4], veto=False)
    assert snapshot(root) == baseline
    result = assess(x, 4, packet, prefix)
    assert assess(x, 4, take(x, 4), prefix) == result
    assert resume(x, 4, packet, result) == result
    path = root / "plan-1.json"
    old = path.read_bytes()
    path.write_bytes(old + b" ")
    with pytest.raises(ValueError, match="BYTE_CONFLICT"):
        resume(x, 4, packet, result)
    path.unlink()
    with pytest.raises(FileNotFoundError):
        assess(x, 4, packet, prefix)
    assert resume(x, 4, packet) == packet
    assert not path.exists()
    (root / "regular-4.json").unlink()
    with pytest.raises(ValueError, match="MISSING_FILE"):
        resume(x, 4, packet)
    with pytest.raises(ValueError, match="ORPHAN"):
        take(x, 4)
    assert not (root / "regular-4.json").exists()


def test_no_forged_forward_state(tmp_path, monkeypatch):
    x = exercise(tmp_path.resolve(), monkeypatch)
    root, _, _, rows, _ = x
    packet = take(x, 5)
    prefix = rows[2][:-1]
    result = assess(x, 5, packet, prefix)
    path = prefix[-1][1] / "core/forward.json"
    forged = dual.store.read_v1(path)
    forged["model"] = dual.store.read_v1(rows[5][-1][1] / "core/forward.json")["model"]
    path.unlink()
    dual.store.publish_v1(path, forged)
    forged_entry = (*prefix[-1][:-1], dual.original.archive_pin(*prefix[-1][:2]))
    with pytest.raises(ValueError):
        assess(x, 5, packet, [prefix[0], forged_entry])
    with pytest.raises(ValueError):
        resume(x, 5, packet, result)
    assert resume(x, 5, packet) == packet
    assert dual.store.read_v1(root / "holdout-5.json") == result


def test_cutoffs(tmp_path, monkeypatch):
    x = exercise(tmp_path.resolve(), monkeypatch, gap=True)
    root, bundle, key, rows, clock = x
    with pytest.raises(ValueError, match="DECISION_TIME"):
        take(x, 4)
    other = root.parent / "other" / root.name
    other.mkdir(parents=True)
    clock[0] = run.created * ns
    with pytest.raises(ValueError, match="LATE_PLAN"):
        dual.freeze(other, run, 1, rows[1][:-1], veto=False)
    assert not (other / "plan-1.json").exists()
    clock[0] = owner.BEFORE - 2
    with pytest.raises(ValueError, match="ROLES"):
        dual.bind(
            other,
            run,
            bundle,
            bundle_pin=bundle["sha256"],
            plans={"1": None, "2": None},
            locks={str(s): None for s in slots},
            veto=False,
        )


@pytest.mark.parametrize(
    "attack",
    [
        "live",
        "role",
        "duplicate",
        "apply",
        "slot",
        "lock",
        "time",
        "extra",
        "runtime",
        "study",
        "receipt",
    ],
)
def test_foreign_request_even_resealed(attack, tmp_path, monkeypatch):
    root = tmp_path.resolve() / "stunde-null-dual-a"
    root.mkdir()
    monkeypatch.setattr(dual, "time_ns", lambda: owner.BEFORE)
    b = (owner.bundle() if attack == "receipt" else question())["body"]
    view = b["views"][1]["body"]
    locks = {str(s): None for s in slots}
    request = run
    if attack == "live":
        b["mode"] = "LIVE"
    elif attack == "role":
        view["role"] = "OTHER"
    elif attack == "duplicate":
        view["session"] = run.session(5)
    elif attack == "slot":
        view["slot"] = True
    elif attack == "apply":
        b["productive_apply_authorized"] = True
    elif attack == "extra":
        view["training_allowed"] = True
    elif attack == "runtime":
        b["runtime_verified"] = True
    elif attack == "study":
        request = replace(run, id=dual.start.journal.RESEARCH_BASE)
    b["views"][1] = dual.sealed(view)
    bundle = dual.sealed(b)
    if attack in ("lock", "time"):
        locks["2"] = dual.sealed(
            dict(
                session=run.session(2),
                scope=dict(slot=5 if attack == "lock" else 2),
                bundle=bundle["sha256"],
                issued_ns=owner.BEFORE + int(attack == "time"),
            )
        )
    with pytest.raises(ValueError):
        dual.bind(
            root,
            request,
            bundle,
            bundle_pin=bundle["sha256"],
            plans={"1": None, "2": None},
            locks=locks,
            veto=False,
        )
    assert not (root / "case.json").exists()


@pytest.mark.parametrize("veto", [None, True, 0, "ACTIVE"])
def test_veto_before_io(veto):
    with pytest.raises(ValueError, match="VETO"):
        dual.freeze(None, None, 1, (), veto=veto)
    with pytest.raises(ValueError, match="VETO"):
        dual.reopen(None, None, None, 1, (), trusted=None, receipt_pin=None, veto=veto)


def test_separation_and_exclusion(tmp_path, monkeypatch):
    root = tmp_path.resolve() / "stunde-null-dual-a"
    root.mkdir()
    with (
        dual.original.gate.offline_test_intake_v1("SHADOW"),
        pytest.raises(ValueError, match="OFFLINE"),
    ):
        dual.freeze(root, run, 1, (), veto=False)
    with dual.recovery.exclusive_v1(root / ".lock"), pytest.raises(ValueError, match="WRITER_BUSY"):
        dual.freeze(root, run, 1, (), veto=False)
    redirected = root / "case.json"
    redirected.symlink_to(root.parent / "outside")
    with pytest.raises(ValueError):
        dual.freeze(root, run, 1, (), veto=False)
    redirected.unlink()
    monkeypatch.setenv("PEAK_KILL_SWITCH_STATE_PATH", str(root / "state"))
    with pytest.raises(ValueError, match="Reserved kill-switch"):
        dual.freeze(root, run, 1, (), veto=False)
    assert not (root / "state").exists()


def cold():
    data = json.load(sys.stdin)
    root, bundle, key, rows, packet, result = data
    rows = {int(k): [(Path(a), Path(b), q, p) for a, b, q, p in seq] for k, seq in rows.items()}
    x = Path(root), bundle, key, rows, None
    if result is None:
        confirm = dual.recovery._confirm

        def crash(path, body):
            confirm(path, body)
            if path.name == "holdout-4.json":
                os._exit(73)

        dual.recovery._confirm = crash
        assess(x, 4, packet, rows[1][:-1])
        raise AssertionError("write never reached")
    assert resume(x, 4, packet, result) == result
    assert measure(x, 4, packet)["body"]["measurement"]["body"]["status"] == "MEASURED"


def test_reboot_after_durable_write(tmp_path, monkeypatch):
    x = exercise(tmp_path.resolve(), monkeypatch)
    root, bundle, key, rows, _ = x
    packet = take(x, 4)
    for result, code in [(None, 73), ("cold", 0)]:
        if result:
            result = dual.store.read_v1(root / "holdout-4.json")
            before = snapshot(root)
        child = subprocess.run(
            [
                "./scripts/pt",
                "-B",
                "-c",
                "from tests.learning.test_stunde_null_dual_a_v1 import cold; cold()",
            ],
            input=json.dumps([root, bundle, key, rows, packet, result], default=str),
            text=True,
            timeout=60,
        )
        assert child.returncode == code
    assert snapshot(root) == before
    assert assess(x, 4, packet, rows[1][:-1]) == result
    assert snapshot(root) == before


@pytest.mark.parametrize(
    "attack",
    [
        "session",
        "archive",
        "experiment",
        "decision",
        "learning_digest",
        "known_at",
        "revision",
        "currency",
        "strategy",
        "truth",
        "context",
        "unobserved",
        "unpaired",
        "excluded",
    ],
)
def test_split_boundaries(attack):
    row = {k: dg(k) for k in ("session", "archive", "experiment", "decision", "learning_digest")}
    previous = {k: dg(v) for k, v in row.items()}
    previous.update(included=True, known_at="2025-09-09T15:00:00Z")
    scope = dict(slot=5, revision=run.sha, currency="USDT", strategy="v1")
    plan = dict(
        reference=2,
        scope=dict(scope, slot=2),
        issued_ns=prior,
        lineage=[previous],
        context=dg("context"),
        without=dict(probability=1),
        restored=dict(probability=0.5),
    )
    value = 1
    context = plan["context"]
    if attack in row:
        row[attack] = previous[attack]
    elif attack == "known_at":
        previous["known_at"] = "2025-09-10T15:00:00Z"
    elif attack in scope:
        scope[attack] = "other"
    elif attack == "truth":
        value = True
    elif attack == "unobserved":
        value = None
    elif attack == "context":
        context = dg("other")
    elif attack == "unpaired":
        plan["restored"]["probability"] = None
    elif attack == "excluded":
        previous["included"] = False
    expected = {
        "context": "OTHER_CONTEXT",
        "unobserved": "NO_TARGET",
        "unpaired": "NO_PAIRED_FORECAST",
        "excluded": "NO_PAIRED_FORECAST",
    }.get(attack)
    if expected:
        assert dual._compare(2, plan, row, scope, context, value, run.created * ns) == dict(
            status=expected
        )
    else:
        with pytest.raises(ValueError):
            dual._compare(2, plan, row, scope, context, value, run.created * ns)


def test_purpose_pins(monkeypatch):
    routes = {k: dict(first_case="earlier") for group in dual.ROUTES.values() for k in group}
    assert len(routes) == 17
    routes["elsewhere"] = dict(first_case="11b")
    evidence = {k: dg(k) for k in dual.ROUTES}
    data = dict(
        schema=dual.VERSION, register=dual.start.REGISTER, authority="NONE", evidence=evidence
    )

    def project(body):
        report = dual.sealed(body)
        return dual.project(b"unknown", report, report_pin=report["sha256"])

    with pytest.raises(ValueError, match="REGISTER"):
        project(data)
    monkeypatch.setattr(dual.start, "routes", lambda _: routes)
    result = project(data)
    assert result["elsewhere"] == dict(first_case="11b", purpose=None, check=None)
    for purpose, group in dual.ROUTES.items():
        assert all(
            result[k] == dict(first_case="earlier", purpose=purpose, check=dg(purpose))
            for k in group
        )
        changed = deepcopy(data)
        del changed["evidence"][purpose]
        with pytest.raises(ValueError, match="REPORT"):
            project(changed)
    for changed in (
        dict(data, authority="LIVE"),
        dict(data, evidence=dict(evidence, PLAN=dg("HOLDOUT"))),
    ):
        with pytest.raises(ValueError, match="REPORT"):
            project(changed)
