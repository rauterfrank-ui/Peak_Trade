"""Fresh pressure observations and signed-program checks on the Paper witness path."""

import ctypes
import json
from types import SimpleNamespace

import pytest

from src.experiments import double_play_study_peer_v1 as peer
from src.experiments import double_play_study_review_v1 as review
from src.experiments import double_play_study_store_v1 as store
from src.experiments import double_play_study_trust_v1 as trust
from src.experiments.double_play_comparison_lock_v1 import digest, sealed
from tests.ops import test_double_play_study_paper_v1 as fixture


def test_native_pressure_is_live_on_every_publish(monkeypatch, tmp_path):
    levels = iter((1, 4, 2, 0))

    def query(name, value, size, new, length):
        assert name == b"kern.memorystatus_vm_pressure_level"
        assert ctypes.cast(size, ctypes.POINTER(ctypes.c_size_t))[0] == ctypes.sizeof(ctypes.c_int)
        assert new is None and length == 0
        ctypes.cast(value, ctypes.POINTER(ctypes.c_int))[0] = next(levels)
        return 0

    monkeypatch.setattr(store, "sys", SimpleNamespace(platform="darwin"))
    monkeypatch.setattr(store, "_pressure_query", lambda: query)
    root = tmp_path.resolve()
    peer.publish(root, digest("first"), {"ok": True})
    with pytest.raises(ValueError, match="STUDY_CAPACITY_STOP"):
        peer.publish(root, digest("second"), {"ok": False})
    assert not (root / (digest("second") + ".json")).exists()
    assert store._memory_pressure() == "WARN"
    assert store._memory_pressure() == "UNKNOWN"


@pytest.mark.parametrize("error", ["return", "size", "missing", "os"])
def test_failed_native_probe_never_reports_normal(monkeypatch, error):
    def query(name, value, size, new, length):
        ctypes.cast(value, ctypes.POINTER(ctypes.c_int))[0] = 1
        if error == "os":
            raise OSError
        if error == "missing":
            raise AttributeError
        if error == "size":
            ctypes.cast(size, ctypes.POINTER(ctypes.c_size_t))[0] -= 1
        return -1 if error == "return" else 0

    monkeypatch.setattr(store, "sys", SimpleNamespace(platform="darwin"))
    monkeypatch.setattr(store, "_pressure_query", lambda: query)
    assert store._memory_pressure() == "UNKNOWN"


@pytest.fixture
def series(tmp_path, monkeypatch):
    s = fixture.SignedSeries(tmp_path, monkeypatch)
    run = fixture.study.prior.Run(monkeypatch, fixture.study.native.proof.__wrapped__())
    run.shadow()
    run.account()
    s.start(run)
    run.clock[0] = 301
    review.rule(s.p, s.d, 301 * fixture.NS)
    return s


def test_recheck_reads_original_and_every_mutable_authority(series, monkeypatch):
    s = series
    verified = []
    opened = []
    verify, raw = trust._verify, trust.raw

    def counted(packet, key):
        verified.append(packet["body"]["group"])
        return verify(packet, key)

    def traced(path):
        opened.append(path)
        return raw(path)

    monkeypatch.setattr(trust, "_verify", counted)
    monkeypatch.setattr(trust, "raw", traced)
    path = s.d.owner / "programs" / (s.key + ".json")
    original = path.read_bytes()
    for _ in range(2):
        review.rule(s.p, s.d, 301 * fixture.NS)
    assert opened.count(path) == 2 and opened.count(s.document) == 2
    assert "programs" not in verified
    for group in ("orders", "rules", "guarantees", "coverage", "status"):
        assert verified.count(group) == 2
    path.write_bytes(original + b"\n")
    review.rule(s.p, s.d, 301 * fixture.NS)
    assert verified.count("programs") == 1
    with pytest.raises(ValueError, match="REVOCATION"):
        review.rule(s.p, s.d, s.status["expires_ns"])


@pytest.mark.parametrize("fault", ["signature", "changed", "missing", "callback", "trust"])
def test_warm_program_cannot_hide_changes(series, fault):
    s = series
    file = s.d.owner / "programs" / (s.key + ".json")
    if fault == "signature":
        packet = json.loads(file.read_bytes())
        packet["signature"] = "00" * 64
        fixture.study.put(file, packet)
        reason = "SIGNATURE"
    elif fault == "changed":
        s.issue("programs", s.key, sealed(dict(s.p, purpose="CHANGED")))
        reason = "SEAL"
    elif fault == "missing":
        file.unlink()
        with pytest.raises(FileNotFoundError):
            review.rule(s.p, s.d, 301 * fixture.NS)
        return
    elif fault == "callback":

        def mutate(key):
            s.p["purpose"] = "CHANGED"
            return s.latest

        s.d.checkpoint = mutate
        reason = "PROGRAM"
    else:
        s.d.keys["mandate"] = digest("other")
        reason = "ADDRESS"
    with pytest.raises(ValueError, match=reason):
        review.rule(s.p, s.d, 301 * fixture.NS)


def test_unrelated_notification_cannot_acknowledge_a_request(tmp_path):
    root = tmp_path.resolve()
    folder = root / "witnesses"
    folder.mkdir()
    head = digest("expected")
    checks = []

    def get(group, key, *, optional):
        assert group == "witnesses" and key == head and optional
        checks.append(key)
        if len(checks) == 1:
            (folder / (digest("wrong") + ".json")).write_bytes(b"{}")
        return None

    exchange = peer.Exchange(SimpleNamespace(owner=root, get=get), None, lambda *_: None, 0.15)
    with pytest.raises(ValueError, match="PEER_TIMEOUT"):
        exchange.review(head)
    assert checks
    with pytest.raises(ValueError, match="PEER_TIMEOUT"):
        exchange.review(head)


def test_mailbox_falls_back_when_watch_is_unavailable(tmp_path, monkeypatch):
    waits = []

    def unavailable():
        raise OSError("no queue")

    monkeypatch.setattr(peer, "select", SimpleNamespace(kqueue=unavailable))
    with peer.mailbox_wait(tmp_path, fallback=waits.append) as wait:
        wait(0.01)
    monkeypatch.setattr(peer, "select", SimpleNamespace())
    with peer.mailbox_wait(tmp_path, fallback=waits.append) as wait:
        wait(0.02)
    assert waits == [0.01, 0.02]


@pytest.mark.skipif(not hasattr(peer.select, "kqueue"), reason="native directory notifications")
def test_mailbox_arms_before_first_read_and_closes(tmp_path):
    from time import monotonic

    root = tmp_path.resolve()
    with peer.mailbox_wait(root, fallback=lambda _: pytest.fail("no watch")) as wait:
        (root / "notification").write_bytes(b"")
        start = monotonic()
        wait(2)
        assert monotonic() - start < 1
        with pytest.raises(OSError):
            with peer.mailbox_wait(root):
                raise OSError("read failure")


def test_first_visible_mailbox_entry_is_single_link_and_readable(tmp_path, monkeypatch):
    """Stop the previous publisher between link and unlink, with no scheduler race."""
    import os
    import stat

    root = tmp_path.resolve()
    key = digest("frame")
    target = root / (key + ".json")
    link, fsync = os.link, os.fsync
    seen = []

    def observe():
        count = target.stat().st_nlink
        try:
            seen.append((count, json.loads(peer.raw(target))))
        except ValueError as exc:
            seen.append((count, str(exc)))

    def after_link(*args, **kwargs):
        link(*args, **kwargs)
        observe()

    def before_dir_sync(fd):
        if stat.S_ISDIR(os.fstat(fd).st_mode):
            observe()
        fsync(fd)

    monkeypatch.setattr(peer.os, "link", after_link)
    monkeypatch.setattr(peer.os, "fsync", before_dir_sync)
    peer.publish(root, key, {"frame": 1})
    assert seen == [(1, {"frame": 1})]


def test_simultaneous_writers_never_replace_a_different_response(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    root = tmp_path.resolve()
    key = digest("frame")
    start = Barrier(2)

    def publish(i):
        start.wait(timeout=3)
        try:
            peer.publish(root, key, {"frame": i})
        except ValueError as exc:
            assert str(exc) == "PEER_CONFLICT"
            return None
        return i

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(publish, [1, 2]))
    (winner,) = [v for v in outcomes if v is not None]
    (path,) = list(root.iterdir())
    assert path.name == key + ".json" and json.loads(peer.raw(path)) == {"frame": winner}
