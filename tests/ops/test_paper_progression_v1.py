"""Offline predecessor checks with disposable signed schedules and original packets."""

from copy import deepcopy
from pathlib import Path

import pytest

from scripts.ops.paper_evidence_v1 import progression as p
from tests.ops import test_paper_archive_v1 as a


def preview(tmp_path, index):
    root = tmp_path / f"preview-{index}"
    body = a.s.originals.study.read_v1(root / "preview.json")
    return root, a.digest(body)


def scenario(tmp_path, monkeypatch, count=1, **options):
    prior = []

    def assess(refs, folder, pin, trust, keys):
        if len(refs) == count:
            return
        kwargs = dict(anchors=trust["keys"], prior=prior, at=a.time.time())
        body = p.propose(refs, folder, pin, **kwargs)
        signatures = a.sign(keys, body)
        assert p.verify(refs, folder, pin, **kwargs, signatures=signatures)[
            "assessment"
        ] == a.digest(body)
        prior.append(dict(at=body["at"], signatures=signatures))

    template, keys, refs = a.build(
        tmp_path, monkeypatch, completed=count, on_preview=assess, **options
    )
    return (
        (refs, *preview(tmp_path, count)),
        dict(anchors=template["keys"], prior=prior, at=a.time.time()),
        keys,
    )


def snapshot(root):
    return {f: (f.read_bytes(), f.stat().st_mtime_ns) for f in root.rglob("*") if f.is_file()}


@pytest.mark.parametrize("count", [1, 2])
def test_review(tmp_path, monkeypatch, count):
    args, kw, keys = scenario(tmp_path, monkeypatch, count)
    refs, folder, pin = args
    initial = snapshot(tmp_path)
    note = p.propose(*args, **kw)
    assert note["predecessor"] == refs[-1]
    assert (note["parent"] is None) == (count == 1)
    target = a.checked(folder / "preview.json", pin)["trust"]
    assert note["batch"] == target["batch"]
    assert note["arm"] == "wait" and note["action"] == "OBSERVE"
    report = a.checked(tmp_path / f"series-{count - 1}" / "review.json", refs[-1]["review"])
    assert set(report["slots"]) == {"1", "2", "4", "5"}
    assert set(note["observations"]) == {"2", "5"}
    for lane, obs in note["observations"].items():
        learning = report["slots"][lane]["learning"]
        assert obs["row"] == learning["row"] and obs["export"] == learning["export"]
        assert obs["decision"] == learning["decision"]
        assert obs["next_session"] == f"scheduled-{target['batch']['run']}-s{lane}"
        assert not list(Path(obs["archive"]).glob("*.model"))
    signatures = a.sign(keys, note)
    result = p.verify(*args, **kw, signatures=signatures)
    assert result == dict(
        assessment=a.digest(note),
        preview=pin,
        status="REVIEWED_FOR_PLANNING",
        authority="NONE",
        automatic_followup=False,
    )
    assert snapshot(tmp_path) == initial
    # Make the checkout predicate true so the first-key restriction is tested.
    Path(target["checkout"]).mkdir()
    with monkeypatch.context() as patch, pytest.raises(ValueError, match="SCOPE"):
        patch.chdir(target["checkout"])
        a.handover.preflight(
            folder,
            pin,
            kw["anchors"],
            directory=None,
            confirmation=None,
            controller=None,
            journal_pin=None,
        )
    if count == 2:
        with pytest.raises(ValueError, match="HISTORY"):
            p.propose(*args, **dict(kw, prior=[]))
        bad = deepcopy(kw)
        bad["prior"][0]["signatures"] = signatures
        with pytest.raises(ValueError, match="SIGNATURE_SCOPE"):
            p.propose(*args, **bad)
        (tmp_path / "series-0" / (note["parent"] + ".revoked")).touch()
        with pytest.raises(ValueError, match="REVOKED"):
            p.verify(*args, **kw, signatures=signatures)


def test_wrong_decision_and_clock(tmp_path, monkeypatch):
    args, kw, keys = scenario(tmp_path, monkeypatch)
    body = p.propose(*args, **kw)
    for wrong, reason in (
        (None, "SIGNATURES"),
        (a.sign(keys, body, ("producer", "reviewer")), "ROLES"),
        (a.sign(keys, dict(body, action="ENTER")), "SIGNATURE_SCOPE"),
        (
            a.sign(keys, dict(body, observations={"2": body["observations"]["2"]})),
            "SIGNATURE_SCOPE",
        ),
    ):
        with pytest.raises(ValueError, match=reason):
            p.verify(*args, **kw, signatures=wrong)
    for delta, reason in ((-1, "SUCCESSION"), (1, "WINDOW")):
        with pytest.raises(ValueError, match=reason):
            p.propose(*args, **dict(kw, at=kw["at"] + delta))
    monkeypatch.setattr(a.time, "time", lambda: body["batch"]["opens"])
    with pytest.raises(ValueError, match="WINDOW"):
        p.verify(*args, **kw, signatures=a.sign(keys, body))


def test_no_repair_or_reuse(tmp_path, monkeypatch):
    args, kw, keys = scenario(tmp_path, monkeypatch)
    refs, folder, pin = args
    body = p.propose(*args, **kw)
    for path in (
        tmp_path / "series-1" / "old",
        tmp_path / "supervisor-1" / "old",
        a.manual.BASE / "receiver" / body["observations"]["5"]["next_session"],
    ):
        path.touch()
        with pytest.raises(ValueError, match="OCCUPIED|SESSION_EXISTS"):
            p.propose(*args, **kw)
        path.unlink()
    with pytest.raises(ValueError, match="PHASE"):
        p.propose(refs, *preview(tmp_path, 0), **kw)
    with pytest.raises(ValueError, match="ANCHOR"):
        p.propose([dict(refs[0], review="0" * 64)], folder, pin, **kw)
    source = tmp_path / "series-0" / "slot-4" / "source.json"
    old = source.read_bytes()
    source.unlink()
    with pytest.raises((ValueError, FileNotFoundError)):
        p.propose(*args, **kw)
    assert not source.exists()
    source.write_bytes(old)
    obs = body["observations"]["5"]
    path = Path(obs["archive"]) / (obs["session"] + ".observation")
    path.unlink()
    with pytest.raises(FileNotFoundError):
        p.verify(*args, **kw, signatures=a.sign(keys, body))
    assert not path.exists()


def test_unmeasured(tmp_path, monkeypatch):
    args, kw, _ = scenario(tmp_path, monkeypatch, lag=0)
    with pytest.raises(ValueError, match="MEASUREMENT"):
        p.propose(*args, **kw)


def test_changed_plan(tmp_path, monkeypatch):
    args, kw, keys = scenario(tmp_path, monkeypatch)
    refs, folder, pin = args
    original = a.checked(folder / "preview.json", pin)["trust"]
    changed = dict(original)
    changed.pop("signatures")
    changed["preview"] = str(tmp_path / "alternate")
    Path(changed["preview"]).mkdir(mode=0o700)
    entry = changed["candidates"]["5"][0]
    plan = a.checked(Path(entry["archive"]) / "plan.json", entry["plan"])
    source = tmp_path / "other"
    source.mkdir(mode=0o700)
    entry["archive"] = str(source)
    entry["plan"] = a.retain(
        source / "plan.json", dict(plan, target=dict(plan["target"], side="SELL"))
    )
    trust = dict(changed, signatures=a.sign(keys, changed))
    other = Path(changed["preview"])
    key = a.calendar.stage(other, trust, trust["package"], anchors=kw["anchors"])
    with pytest.raises(ValueError, match="CONTINUITY"):
        p.propose(refs, other, key, **kw)


def test_withdrawn_during_read(tmp_path, monkeypatch):
    args, kw, keys = scenario(tmp_path, monkeypatch)
    note = p.propose(*args, **kw)
    original = p._unused
    calls = []

    def revoke(trust):
        original(trust)
        calls.append(True)
        if len(calls) == 2:
            (tmp_path / "series-0" / (a.digest(note) + ".revoked")).touch()

    monkeypatch.setattr(p, "_unused", revoke)
    with pytest.raises(ValueError, match="REVOKED"):
        p.verify(*args, **kw, signatures=a.sign(keys, note))
    assert len(calls) == 2


def test_stale_selection_and_existing_request(tmp_path, monkeypatch):
    args, kw, keys = scenario(tmp_path, monkeypatch)
    body = p.propose(*args, **kw)
    batch = body["batch"]
    journal = a.manual.Journal(a.manual.BASE / "receiver")
    session = journal.root / body["observations"]["2"]["next_session"]
    stale = a.manual.host.profile_path(session).parents[1]
    stale.mkdir()
    with pytest.raises(ValueError, match="SESSION_EXISTS"):
        p.propose(*args, **kw)
    stale.rmdir()
    with journal.transaction() as db:
        a.manual._request(db, journal, batch["key"], batch["revision"], True)
    initial = snapshot(tmp_path)
    with pytest.raises(ValueError, match="REUSED"):
        p.verify(*args, **kw, signatures=a.sign(keys, body))
    assert snapshot(tmp_path) == initial


def test_read_must_finish_before_opening(tmp_path, monkeypatch):
    args, kw, keys = scenario(tmp_path, monkeypatch)
    body = p.propose(*args, **kw)
    real = p.archive._check_stopped

    def advance(revoked):
        real(revoked)
        monkeypatch.setattr(a.time, "time", lambda: body["batch"]["opens"])

    monkeypatch.setattr(p.archive, "_check_stopped", advance)
    with pytest.raises(ValueError, match="WINDOW"):
        p.verify(*args, **kw, signatures=a.sign(keys, body))
