"""Private cycle fixtures. No production key, mount, keeper, or actual scheduler."""

from copy import deepcopy
from dataclasses import replace
import time
import os
from types import SimpleNamespace
import pytest
from scripts.ops import offline_schedule_cycle_archive_v1 as cold
from scripts.ops import offline_schedule_continuity_v1 as series
from scripts.ops import offline_schedule_custodian_v1 as custodian

store, s, b = cold.storage, cold.s, cold.bundle


@pytest.fixture
def lab(tmp_path, monkeypatch):
    def folder(name):
        p = tmp_path.resolve() / name
        p.mkdir(mode=0o700)
        return p

    disk = folder("medium")
    monkeypatch.setattr(cold, "MOUNT", disk)
    monkeypatch.setattr(cold, "_device", disk.stat)
    monkeypatch.setattr(custodian, "paused", lambda: False)
    monkeypatch.setattr(store.ledger.store, "_memory_pressure", lambda: "NORMAL")
    monkeypatch.setattr(store.ledger.store, "_load", lambda: [0.1] * 3)
    key = os.urandom(32)
    cat = folder("catalogue")
    target = folder("recovery")
    archive = cold.CycleArchive(cat, lambda _: key, lambda: False, time.time_ns() + 60_000_000_000)
    profile = dict(
        days={},
        cycle=s.dg("cycle"),
        basis=s.dg("observations"),
        bytes=dict.fromkeys(store.BOUNDS, 4096),
        custody=dict(
            primary=str(folder("primary")),
            witness=str(folder("witness")),
            primary_bytes=12345,
            witness_bytes=12345,
        ),
        **{k: str(folder(k)) for k in ("effects", "vault", "office", "budget")},
    )
    entries = []
    rows = []
    for i in range(5):
        day = str((21000 + i) * s.DAY)
        profile["days"][day] = str(folder("work" + day))
        entries.append(
            dict(
                root=str(folder("archive" + day)),
                universe=["ABC"],
                draft=dict(
                    records=str(folder("records" + day)), register=str(folder("register" + day))
                ),
            )
        )
        rows.append(dict(day=day, estimate=dict(packets=5)))
    ticket = store.project(entries, dict(days=rows, archive=store.layout.VERSION), profile)
    roots = cold._roots(ticket["body"])
    for label, root in roots.items():
        (root / "evidence").write_bytes(("private-" + label).encode())
    orig = roots["effects"] / "evidence"
    orig.write_bytes(b"private-evidence" + os.urandom(b.BLOCK + 7))
    (orig.parent / "empty").mkdir()
    (orig.parent / "zero").touch()
    plan = dict(
        days=[
            dict(
                proposal=dict(body=dict(study=dict(storage=ticket))),
                preview=dict(body=dict(open_ns=int(k))),
            )
            for k in profile["days"]
        ],
        office=[profile["office"]],
        vault=[profile["vault"]],
    )
    keeper = SimpleNamespace()
    host = series.Programme(roots["office"], roots["vault"], s.dg(plan), lambda: False, keeper)
    monkeypatch.setattr(series.Programme, "_plan", lambda self: plan)
    monkeypatch.setattr(series.Programme, "readback", lambda self, n: s.sealed(str(n)))
    effect = s.sealed(
        dict(
            ticket=ticket["sha256"],
            programme=host.trusted,
            authority="NONE",
            readbacks=[s.dg(day) for day in profile["days"]],
            evidence=s.dg("summary"),
        )
    )
    record = dict(effect["body"], status="DONE", quiescent=True, next_effect=effect["sha256"])

    def terminal(**changes):
        p = s.sealed(dict(record, **changes))
        keeper.lookup = (
            lambda address: p["sha256"]
            if address == store.VERSION + "/" + profile["cycle"] + "/terminal"
            else None
        )
        keeper.original = lambda pin: effect if pin == effect["sha256"] else p

    terminal()
    store._access(ticket, create=True)

    def close(a=archive):
        return a.close(ticket, keeper=keeper, programme=host)

    def restore(packet, a=archive):
        return a.restore(packet, trusted=packet["sha256"], destination=target)

    return SimpleNamespace(
        **locals(),
        file=disk / cold.FOLDER / (profile["cycle"] + ".s4"),
        dest=target / profile["cycle"],
    )


def test_close_restore_cold_and_repeat(lab):
    t = lab
    raw = t.orig.read_bytes()
    receipt = t.close()
    assert t.close() == receipt and t.orig.read_bytes() == raw
    assert receipt["body"]["inventory"]["files"] == 26
    assert len(list(t.cat.iterdir())) == 1
    assert b"private-evidence" not in t.file.read_bytes()
    with pytest.raises(ValueError, match="CYCLE_CLOSED"):
        store.monitor(t.ticket)
    # The original is unavailable. Neither a live keeper nor an original path is needed.
    t.orig.rename(t.orig.with_name("kept"))
    t.keeper.lookup = lambda address: pytest.fail("remote access")
    first = t.restore(receipt)
    assert first == t.restore(receipt) and first["body"]["authority"] == "NONE"
    assert (t.dest / "effects/evidence").read_bytes() == raw
    assert (t.dest / "effects/empty").is_dir() and (t.dest / "effects/zero").stat().st_size == 0
    assert not t.orig.exists()
    (t.dest / "effects/evidence").write_bytes(b"other")
    with pytest.raises(ValueError, match="COLD_CONTENT"):
        t.restore(receipt)
    assert (t.dest / "effects/evidence").read_bytes() == b"other"


@pytest.mark.parametrize(
    "changes",
    [
        dict(status="STOP"),
        dict(status="INCOMPLETE"),
        dict(quiescent=False),
        dict(readbacks=[s.dg(i) for i in range(5)]),
        dict(ticket=s.dg(1)),
    ],
)
def test_bad_closure(lab, changes):
    lab.terminal(**changes)
    with pytest.raises(ValueError):
        lab.close()
    assert not lab.file.exists() and store.monitor(lab.ticket) == "OK"


@pytest.mark.parametrize(
    "fault",
    [
        "veto",
        "pause",
        "absent",
        "symlink",
        "hardlink",
        "short_key",
        "catalogue_overlap",
        "conflict",
        "capacity",
        "changed",
        "interrupt",
    ],
)
def test_fail_before_release(lab, monkeypatch, fault):
    t = lab
    a = t.archive
    if fault == "pause":
        monkeypatch.setattr(custodian, "paused", lambda: True)
    if fault == "veto":
        a = replace(a, veto=lambda: None)
    if fault == "absent":
        t.disk.rmdir()
    if fault == "short_key":
        a = replace(a, key_for=lambda _: b"short")
    if fault == "catalogue_overlap":
        a = replace(a, catalogue=t.orig.parent)
    if fault == "symlink":
        (t.orig.parent / "bad").symlink_to(t.orig)
    if fault == "hardlink":
        os.link(t.orig, t.orig.parent / "bad")
    if fault == "capacity":
        monkeypatch.setattr(cold, "_capacity", lambda *args: (_ for _ in ()).throw(ValueError()))
    if fault == "conflict":
        t.file.parent.mkdir()
        t.file.write_bytes(b"previous")
    if fault in ("changed", "interrupt"):
        write = b.write

        def stop(*args):
            if fault == "interrupt":
                raise OSError("interrupted")
            write(*args)
            (t.orig.parent / "new").touch()

        monkeypatch.setattr(b, "write", stop)
    with pytest.raises((ValueError, OSError)):
        t.close(a)
    assert store.monitor(t.ticket) == "OK" and not list(t.cat.iterdir())
    if fault == "conflict":
        assert t.file.read_bytes() == b"previous"
    assert t.orig.is_file() and not list(t.file.parent.glob(".pending-*"))


@pytest.mark.parametrize(
    "fault",
    [
        "short",
        "append",
        "flip",
        "wrong_key",
        "receipt",
        "full",
        "pause",
        "wrong_anchor",
        "stale_target",
        "interrupted",
    ],
)
def test_no_publish_on_restore_failure(lab, monkeypatch, fault):
    t = lab
    r = t.close()
    a = t.archive
    if fault == "short":
        t.file.write_bytes(t.file.read_bytes()[:-1])
    if fault == "append":
        with t.file.open("ab") as out:
            out.write(b"more")
    if fault == "flip":
        data = bytearray(t.file.read_bytes())
        data[-3] ^= 1
        t.file.write_bytes(data)
    if fault == "wrong_key":
        a = replace(a, key_for=lambda _: os.urandom(32))
    if fault == "receipt":
        r = deepcopy(r)
        r["body"]["inventory"]["bytes"] += 1
    if fault == "wrong_anchor":
        r = dict(r, sha256=s.dg("foreign"))
    if fault == "full":
        monkeypatch.setattr(cold, "_capacity", lambda *args: (_ for _ in ()).throw(ValueError()))
    if fault == "pause":
        monkeypatch.setattr(custodian, "paused", lambda: True)
    if fault == "stale_target":
        t.dest.mkdir()
    if fault == "interrupted":

        def fail(*args):
            raise OSError()

        monkeypatch.setattr(cold, "_rename", fail)
    with pytest.raises((ValueError, OSError)):
        t.restore(r, a)
    assert t.orig.is_file() and t.dest.exists() == (fault == "stale_target")
    assert not list(t.target.glob(".recovery-*"))


def test_resume_after_ledger_interruption(lab, monkeypatch):
    t = lab
    with monkeypatch.context() as m:

        def fail(*args):
            raise OSError()

        m.setattr(store.ledger, "_save", fail)
        with pytest.raises(OSError):
            t.close()
    original = t.file.read_bytes()
    receipt = t.close()
    assert receipt == t.close() and t.file.read_bytes() == original


@pytest.mark.parametrize("name", ["/bad", "a/../b", "./x", "a//b", "a\\b", "a\0b"])
def test_unsafe_path(name):
    with pytest.raises(ValueError, match="BUNDLE_PATH"):
        b._path(name)


def test_automatic_recovery(lab):
    t = lab
    receipt = t.close()

    def event():
        return t.archive.reconcile(
            t.profile["cycle"], trusted=receipt["sha256"], destination=t.target
        )["body"]["status"]

    assert event() == "INTACT_OFFLINE" and not t.dest.exists()
    data = t.orig.read_bytes()
    t.orig.write_bytes(b"damaged")
    assert event() == "RESTORED_OFFLINE"
    assert (t.dest / "effects/evidence").read_bytes() == data and t.orig.read_bytes() == b"damaged"
    t.orig.unlink()
    assert event() == "RESTORED_OFFLINE" and not t.orig.exists()


def test_expired(lab):
    with pytest.raises(ValueError, match="COLD_DEADLINE"):
        lab.close(replace(lab.archive, deadline_ns=1))
    assert not lab.file.exists()


def test_attestation_event(lab, monkeypatch):
    from contextlib import contextmanager
    from scripts.ops import offline_schedule_programme_custody_v1 as custody

    t = lab

    @contextmanager
    def lock(self, write):
        assert write and not busy
        busy.append(True)
        yield {}
        busy.pop()

    busy = []
    owner = custody.Archive(
        t.roots["primary"],
        t.roots["witness"],
        t.profile["cycle"],
        s.dg("origin"),
        lambda: None,
        None,
    )
    host = replace(t.host, keeper=custody.Journal(owner, t.host.trusted))
    monkeypatch.setattr(custody.Archive, "_lock", lock)
    monkeypatch.setattr(custody.Archive, "_bind", lambda self, *args: None)
    monkeypatch.setattr(custody.Archive, "original", lambda self, pin: t.keeper.original(pin))
    monkeypatch.setattr(custody.Archive, "_load", lambda self, address: s.sealed(t.plan))

    def lookup(self, address):
        assert not busy
        return t.keeper.lookup(address)

    monkeypatch.setattr(custody.Archive, "lookup", lookup)
    name = store.VERSION + "/" + owner.cycle + "/terminal"
    with pytest.raises(ValueError, match="COLD_PROGRAMME"):
        owner.attest(name, t.keeper.lookup(name), archive=t.archive, programme=t.host)
    receipt = owner.attest(name, t.keeper.lookup(name), archive=t.archive, programme=host)
    assert receipt["body"]["cycle"] == owner.cycle and t.file.exists()
    assert t.restore(receipt)["body"]["status"] == "RESTORED_OFFLINE"


def test_real_ledger_veto_and_no_overwrite(lab, monkeypatch):
    t = lab
    receipt = t.close()
    with monkeypatch.context() as m:
        m.setattr(store.ledger, "_inspect", lambda *a, **kw: "RESERVE_WARN")
        with pytest.raises(ValueError, match="COLD_BUDGET"):
            t.restore(receipt)
    assert not t.dest.exists()
    t.dest.mkdir()
    with pytest.raises(FileExistsError):
        cold._rename(t.cat, t.dest)
    assert list(t.cat.iterdir()) and not list(t.dest.iterdir())


def test_no_local_receipt_after_changed_volume(lab, monkeypatch):
    t = lab
    reads = []

    def device():
        reads.append(True)
        return t.disk.stat() if len(reads) == 1 else t.target.stat()

    monkeypatch.setattr(cold, "_device", device)
    with pytest.raises(ValueError, match="COLD_MOUNT"):
        t.close()
    assert store.monitor(t.ticket) == "OK" and not list(t.cat.iterdir())
    before = t.file.read_bytes()
    monkeypatch.setattr(cold, "_device", t.disk.stat)
    assert t.close() and t.file.read_bytes() == before


@pytest.mark.parametrize(
    "kind", ["Internal", "VolumeUUID", "DiskUUID", "MountPoint", "WritableVolume", "FilesystemType"]
)
def test_name_alone_does_not_identify_device(kind, monkeypatch, tmp_path):
    import plistlib
    from types import SimpleNamespace

    data = dict(
        VolumeUUID=cold.VOLUME,
        DiskUUID=cold.PARTITION,
        MountPoint=str(tmp_path),
        Internal=False,
        FilesystemType="hfs",
        BusProtocol="USB",
        WritableVolume=True,
    )
    data[kind] = "unknown"
    monkeypatch.setattr(cold, "MOUNT", tmp_path)
    monkeypatch.setattr(cold, "sys", SimpleNamespace(platform="darwin"))
    monkeypatch.setattr(type(tmp_path), "is_mount", lambda _: True)
    monkeypatch.setattr(
        cold.subprocess, "check_output", lambda *args, **kwargs: plistlib.dumps(data)
    )
    with pytest.raises(ValueError, match="COLD_DEVICE"):
        cold._device()
