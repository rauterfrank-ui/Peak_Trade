"""Synthetic fixtures only. No account, workflow or scheduler access."""

from hashlib import sha256
import pytest
from src.learning import stunde_null_v1 as s
from tests.ops.test_double_play_criteria_v1 import mandate, NS

REV = "1" * 40
H = s.digest("fixture")


def snapshot(root):
    groups = {}
    for group in s.GROUPS:
        files = {}
        for i in range(2 if group in ("pause", "absent") else 1):
            name = f"{group}-{i}"
            if group == "absent":
                files[name] = None
            else:
                (root / name).write_bytes(name.encode())
                files[name] = sha256(name.encode()).hexdigest()
        groups[group] = files
    return dict(
        revision=REV,
        loaded="2" * 40,
        as_of=20,
        until=8000,
        groups=groups,
        roles=s.journal.assignments([1, 2, 4, 5]),
        open_items=["simulated remainder"],
    )


def check(b, root):
    return s.inventory(
        s.sealed(b), trusted=s.digest(b), root=root, revision=REV, loaded="2" * 40, as_of=8000
    )


def test_closed_snapshot(tmp_path):
    b = snapshot(tmp_path)
    r = check(b, tmp_path)
    assert r == check(b, tmp_path)
    assert r["body"]["status"] == "PAUSED" and r["body"]["expired"]
    assert r["body"]["open_items"] == b["open_items"]
    assert r["body"]["authority"] == "NONE"


@pytest.mark.parametrize(
    "drift",
    ["source", "pause", "absent", "redirect", "roles", "revision", "missing", "path", "duplicate"],
)
def test_inventory_rejects(tmp_path, drift):
    b = snapshot(tmp_path)
    if drift in ("source", "pause", "absent"):
        (tmp_path / (drift + "-0")).write_text("different")
    elif drift == "redirect":
        file = tmp_path / "pause-0"
        file.rename(tmp_path / "actual")
        file.symlink_to(tmp_path / "actual")
    elif drift == "roles":
        b["roles"][2]["enabled"] = True
    elif drift == "revision":
        b["revision"] = "3" * 40
    elif drift == "missing":
        del b["groups"]["exposure"]
    elif drift == "path":
        b["groups"]["source"] = {"../other": H}
    else:
        b["groups"]["exposure"] = b["groups"]["roles"]
    with pytest.raises(ValueError, match="STUNDE_NULL"):
        check(b, tmp_path)


def test_no_design_no_defaults():
    for q in s.criteria.registration.QUESTIONS:
        p = s.precommit(q, baseline=H)
        body = s.verify_precommit(p, trusted=p["sha256"], baseline=H)
        assert body["status"] == "MISSING_INDEPENDENT_DESIGN"
        assert len(body["criteria"]) == 12 and set(body["criteria"].values()) == {None}
        assert not body["independent_test_allowed"]
    with pytest.raises(ValueError, match="REGISTER"):
        s.routes(b"partial")


def test_bound_design(monkeypatch):
    m = mandate()

    def now():
        return m["issued_ns"] + NS

    monkeypatch.setattr(s, "time_ns", now)
    monkeypatch.setattr(s.criteria.registration, "time_ns", now)
    with pytest.raises(ValueError, match="WINDOW"):
        s.precommit(
            "REOPEN", baseline=H, design=s.sealed(m), trusted=s.digest(m), development_ns=now()
        )
    p = s.precommit(
        "REOPEN", baseline=H, design=s.sealed(m), trusted=s.digest(m), development_ns=now() + NS
    )
    body = s.verify_precommit(p, trusted=p["sha256"], baseline=H)
    assert body["status"] == "PROPOSAL_ONLY" and body["authority"] == "NONE"
    assert body["criteria"] == s.criteria._build(m)["body"]["criteria"]
    assert len(body["criteria"]) == 12 and not body["independent_test_allowed"]
    with pytest.raises(ValueError, match="BASELINE"):
        s.verify_precommit(p, trusted=p["sha256"], baseline=s.digest("other"))
    with pytest.raises(ValueError, match="QUESTION"):
        s.precommit("PROFIT_PROTECTION", baseline=H, design=s.sealed(m), trusted=s.digest(m))
    with pytest.raises(ValueError, match="SEAL"):
        s.precommit("REOPEN", baseline=H, design=s.sealed(m), trusted=H)
    p["body"]["criteria"]["minimum_coverage"]["value"] = "0"
    with pytest.raises(ValueError):
        s.verify_precommit(p, trusted=p["sha256"], baseline=H)
    monkeypatch.setattr(s.criteria.registration, "time_ns", lambda: m["windows"][0]["start_ns"])
    with pytest.raises(ValueError, match="LATE"):
        s.precommit("REOPEN", baseline=H, design=s.sealed(m), trusted=s.digest(m))


def sample():
    term = dict(id=H, due=100, revision=REV, mode="schedule", manual_id=None, duty="REQUIRED")
    plan = dict(baseline=H, mandate=H, issued=90, until=5000, slots=[1, 2, 4, 5], terms=[term])
    r = s.journal.Run(5, REV, 110, 2)
    src = dict(term=H, run=5, revision=REV, created=110, attempt=2)
    receipt = dict(
        run=5,
        slot=2,
        identity=r.identity(),
        attempt=1,
        session=r.session(2),
        role=s.journal.ROLES[2],
        known_ns=119 * NS,
        last_ns=120 * NS,
        state="PREPARING",
        evidence=H,
    )
    return plan, dict(as_of=3710, sources=[src], receipts=[receipt])


def view(plan, data):
    data = dict(data, calendar=s.digest(plan))
    return s.reconcile(
        s.sealed(plan),
        s.sealed(data),
        trusted_calendar=s.digest(plan),
        trusted_observations=s.digest(data),
        baseline=H,
    )["body"]


def test_receipt_boundary_and_duplicates():
    p, d = sample()
    original = view(p, d)
    assert [r["status"] for r in original["rows"]] == [
        "MISSING_RECEIPT",
        "OBSERVED",
        "TOPOLOGY_ONLY",
        "MISSING_RECEIPT",
        "MISSING_RECEIPT",
    ]
    assert len({r["obligation"] for r in original["rows"]}) == 5
    d["receipts"] *= 2
    d["sources"] *= 2
    assert view(p, d)["rows"] == original["rows"]
    d["as_of"] -= 1
    assert view(p, d)["rows"][0]["status"] == "PENDING"
    d["as_of"] += 1
    d["receipts"][0].update(known_ns=3710 * NS, last_ns=3710 * NS)
    assert view(p, d)["rows"][1]["status"] == "LATE_FIRST_OBSERVATION"


@pytest.mark.parametrize(
    "duty,expected",
    [
        ("REQUIRED", "NO_SOURCE_OBSERVED"),
        ("UNKNOWN", "UNKNOWN"),
        ("BEFORE_ACTIVATION", "BEFORE_ACTIVATION"),
        ("PAUSED", "PAUSED"),
    ],
)
def test_absent_sources_and_reverse_direction(duty, expected):
    p, d = sample()
    p["terms"][0]["duty"] = duty
    d["sources"] = []
    b = view(p, d)
    assert b["rows"][1]["status"] == expected and len(b["unmatched_receipts"]) == 1
    if duty == "REQUIRED":
        d.update(as_of=99, receipts=[])
        assert view(p, d)["rows"][1]["status"] == "NOT_DUE"


def test_manual_is_separate():
    p, d = sample()
    mid = s.journal.MANUAL_BASE + 1
    manual = dict(p["terms"][0], id=s.digest("manual"), manual_id=mid, mode="manual")
    p["terms"].append(manual)
    d.update(sources=[dict(d["sources"][0], run=mid, term=manual["id"], attempt=1)], receipts=[])
    b = view(p, d)
    assert {r["status"] for r in b["rows"] if r["slot"] == 1} == {
        "NO_SOURCE_OBSERVED",
        "MISSING_RECEIPT",
    }
    p["terms"].pop()
    assert len(view(p, d)["unmatched_sources"]) == 1
    d["sources"][0]["term"] = H
    with pytest.raises(ValueError, match="SOURCE_BINDING"):
        view(p, d)


@pytest.mark.parametrize(
    "key,value",
    [
        ("attempt", 3),
        ("session", "wrong"),
        ("role", "wrong"),
        ("identity", "changed"),
        ("known_ns", 99 * NS),
        ("last_ns", 3711 * NS),
        ("slot", True),
    ],
)
def test_wrong_receipt(key, value):
    p, d = sample()
    d["receipts"][0][key] = value
    with pytest.raises(ValueError):
        view(p, d)


def test_conflict_and_no_slot_three():
    p, d = sample()
    d["receipts"].append(dict(d["receipts"][0], state="changed"))
    with pytest.raises(ValueError, match="CONFLICT"):
        view(p, d)
    p["slots"].append(3)
    with pytest.raises(ValueError, match="NONLIVE_ONLY"):
        view(p, d)


def test_source_unknown_and_paused():
    p, d = sample()
    p["terms"][0]["duty"] = "PAUSED"
    assert view(p, d)["rows"][1]["status"] == "CONFLICT_WITH_MANDATE"
    d["sources"][0]["revision"] = "2" * 40
    d["receipts"] = []
    with pytest.raises(ValueError, match="SOURCE_BINDING"):
        view(p, d)


def test_retrospective_cannot_create_a_duty():
    p, d = sample()
    p["mandate"] = s.digest("RETROSPECTIVE_ONLY")
    with pytest.raises(ValueError, match="TERM"):
        view(p, d)
    p["terms"][0]["duty"] = "UNKNOWN"
    assert view(p, d)["historical"]


def test_audit_does_not_promote_other_routes(tmp_path, monkeypatch):
    # The exact private register is verified separately against its sealed hash.
    monkeypatch.setattr(
        s, "routes", lambda raw: {"one": {"first_case": "00a"}, "two": {"first_case": "12c"}}
    )
    b = snapshot(tmp_path)
    base = s.inventory(
        s.sealed(b), trusted=s.digest(b), root=tmp_path, revision=REV, loaded="2" * 40, as_of=30
    )
    p, d = sample()
    q = s.precommit("REOPEN", baseline=base["sha256"])

    def join():
        p["baseline"] = base["sha256"]
        d["calendar"] = s.digest(p)
        return s.audit(
            b"",
            base["sha256"],
            q["sha256"],
            s.digest(p),
            s.digest(d),
            inventory_record=base,
            criteria_record=q,
            calendar=s.sealed(p),
            observations=s.sealed(d),
        )

    result = join()
    assert result["body"]["paths"]["one"]["projection"] == base["sha256"]
    assert result["body"]["paths"]["two"]["projection"] is None
    p["issued"] = 25
    with pytest.raises(ValueError, match="LATE_BASELINE"):
        join()
