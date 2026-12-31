"""Private archive fixtures only. No acquisition from a venue or live admission."""

from collections import Counter
import os

import pytest

from tests.learning import test_stunde_null_schedule_bootstrap_v1 as fixture
from tests.learning.test_stunde_null_schedule_bootstrap_v1 import (
    lab as lab,
    n1_path_reservation as n1_path_reservation,
)

pytestmark = pytest.mark.usefixtures("n1_path_reservation")
boot, s = fixture.boot, fixture.s


def run(lab, head, checkpoint=lambda _: None):
    root, _, _, wake = lab
    return boot.provision(
        root, trusted=head, guard=lambda: None, wait_until=wake, checkpoint=checkpoint
    )


def track(monkeypatch):
    counts = Counter()
    original = s.read_v1

    def read(path):
        counts[path.name] += 1
        return original(path)

    monkeypatch.setattr(s, "read_v1", read)
    return counts


@pytest.mark.parametrize("minimum", [1, 2, 3])
def test_one_freeze_and_linear_receipt_reads(lab, minimum, monkeypatch):
    root, start, history, _ = lab
    initial = start(minimum=minimum, attempts=minimum)
    calls = track(monkeypatch)
    pins = []
    result = run(lab, initial["head"], pins.append)
    n = 4 * minimum
    assert len(history) == len(pins) == n and result["status"] == "PROPOSAL_ONLY"
    assert calls["receipt.json"] == calls["claim.json"] == initial["capacity"]["rereads"] == 2 * n
    assert calls["plan.json"] == 2
    table = result["fit"]
    for i in range(n):
        item = s.read_v1(root / str(i) / "receipt.json")
        assert s.dg(item) == pins[i]
        assert item["fit"] == (table if i == n // 2 - 1 else None)
        assert item["fit_pin"] == (s.dg(table) if i >= n // 2 - 1 else None)
        assert "result" not in item
        assert item["result_pin"] == (s.dg(result["result"]) if i == n - 1 else None)
        assert (
            item["row"]["sample"]
            in result["result"]["calibration"]["samples"][history[i][0]][item["row"]["stage"]]
        )
    calls.clear()
    assert run(lab, pins[-1]) == result
    assert calls["receipt.json"] == n and len(history) == n


def test_restart_replays_prefix_and_reserves_final_sweep(lab, monkeypatch):
    root, start, history, _ = lab
    first = start(attempts=1)
    pins = []

    def pause(pin):
        pins.append(pin)
        if len(pins) == 2:
            raise RuntimeError("pause")

    with pytest.raises(RuntimeError, match="pause"):
        run(lab, first["head"], pause)
    state = boot.readback(root, trusted=pins[-1])
    assert state["capacity"]["rereads"] == 6
    calls = track(monkeypatch)
    result = run(lab, pins[-1], pins.append)
    assert result["status"] == "PROPOSAL_ONLY"
    assert calls["receipt.json"] == 2 + 2 + 4
    assert len(history) == len(pins) == 4


def test_unconfirmed_head_cannot_advance(lab):
    root, start, history, _ = lab
    initial = start()

    def failed(pin):
        raise RuntimeError("lost custody")

    with pytest.raises(RuntimeError, match="lost custody"):
        run(lab, initial["head"], failed)
    with pytest.raises(ValueError, match="BOOT_PIN"):
        run(lab, initial["head"])
    assert len(history) == 1 and not (root / "1").exists()


@pytest.mark.parametrize(
    "bad", ["rewrite", "replace", "lost", "added", "plan", "directory", "link"]
)
def test_prefix_change_between_confirmations(lab, bad):
    root, start, history, _ = lab
    initial = start()

    def change(pin):
        if len(history) != 2:
            return
        path = root / "0/receipt.json"
        if bad == "rewrite":
            st = path.stat()
            raw = path.read_bytes()
            path.write_bytes(raw.replace(b"train", b"TRAIN", 1))
            os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))
        elif bad == "replace":
            path.rename(root / "old")
            path.write_bytes((root / "old").read_bytes())
        elif bad == "lost":
            path.unlink()
        elif bad == "added":
            (root / "0/unknown").touch()
        elif bad == "plan":
            (root / "plan.json").touch()
        elif bad == "directory":
            (root / "0").rename(root / "moved")
        elif bad == "link":
            os.link(path, root.parent / "alias")

    with pytest.raises((ValueError, OSError)):
        run(lab, initial["head"], change)
    assert len(history) == 2 and not (root / "2").exists()


@pytest.mark.parametrize("field", ["fit_pin", "fit", "result_pin", "result", "claim"])
def test_resealed_last_row_does_not_replace_derived_facts(lab, field):
    root, start, _, _ = lab
    first = start([fixture.ADA])
    result = run(lab, first["head"])
    path = root / "1/receipt.json"
    item = s.read_v1(path)
    item[field] = s.dg("other")
    path.unlink()
    s.publish_v1(path, item)
    with pytest.raises(ValueError, match="BOOT_REPLAY|BOOT_CHAIN"):
        boot.readback(root, trusted=s.dg(item))
    assert result["authority"] == "NONE"


def test_revalidate_at_exit_even_if_memory_is_valid(lab, monkeypatch):
    root, start, history, _ = lab
    state = start([fixture.ADA])
    original = s.read_v1

    def checkpoint(pin):
        if len(history) == 2:

            def read(path):
                data = original(path)
                if path == root / "0/receipt.json":
                    data["fit_pin"] = s.dg("swapped")
                return data

            monkeypatch.setattr(s, "read_v1", read)

    with pytest.raises(ValueError, match="BOOT_REPLAY"):
        run(lab, state["head"], checkpoint)
    assert len(history) == 2


def test_legacy_full_archive_roundtrip(lab):
    root, start, history, _ = lab
    start(attempts=1)
    path = root / "plan.json"
    old = s.read_v1(path)
    del old["archive"]
    path.unlink()
    s.publish_v1(path, old)
    assert boot.readback(root, trusted=s.dg(old))["capacity"]["rereads"] == 16
    result = run(lab, s.dg(old))
    for i in (1, 2, 3):
        item = s.read_v1(root / str(i) / "receipt.json")
        assert item["fit"] == result["fit"] and "fit_pin" not in item
    assert item["result"] == result["result"]
    assert boot.readback(root, trusted=result["head"]) == result and len(history) == 4


def test_unrecognized_layout_is_not_legacy(lab):
    root, start, history, _ = lab
    start()
    path = root / "plan.json"
    bad = dict(s.read_v1(path), archive="unknown")
    path.unlink()
    s.publish_v1(path, bad)
    with pytest.raises(ValueError, match="BOOT_ARCHIVE"):
        run(lab, s.dg(bad))
    assert not history


@pytest.mark.parametrize("single", [False, True])
def test_completion_read_cannot_overrun_deadline(lab, monkeypatch, single):
    root, start, history, wake = lab
    initial = start([fixture.ADA])
    before = s.read_v1(root / "plan.json")["before_ns"]
    original = boot.readback

    def slow(*args, **kwargs):
        result = original(*args, **kwargs)
        if result["result"]:
            wake(before)
        return result

    monkeypatch.setattr(boot, "readback", slow)
    with pytest.raises(ValueError, match="BOOT_LATE"):
        if single:
            row = fixture.advance(root, initial)
            wake(row["wake_ns"])
            fixture.advance(root, row)
        else:
            run(lab, initial["head"])
    assert len(history) == 2


def test_bad_publication_never_reaches_checkpoint(lab, monkeypatch):
    _, start, history, _ = lab
    initial = start()
    original = s.publish_v1

    def swap(path, body):
        if path.name == "receipt.json":
            body = dict(body, fit_pin=s.dg("other"))
        original(path, body)

    monkeypatch.setattr(s, "publish_v1", swap)
    pins = []
    with pytest.raises(ValueError, match="BOOT_REPLAY"):
        run(lab, initial["head"], pins.append)
    assert not pins and len(history) == 1


def test_previous_two_day_contract_keeps_storage_and_format(lab, monkeypatch):
    from tests.learning import test_stunde_null_schedule_capacity_v1 as capacity

    store = boot.storage.ledger.store
    monkeypatch.setattr(store, "_load", lambda: [0.1] * 3)
    monkeypatch.setattr(store, "_memory_pressure", lambda: "NORMAL")
    items = capacity.entries(lab)
    profile = capacity.profile(items)
    packet = capacity.plan(items, storage_profile=profile, _legacy=True)
    body = packet["body"]
    assert "archive" not in body
    assert [r["estimate"]["rereads"] for r in body["days"]] == [36, 36]
    assert [r["archive_bytes"] for r in body["storage"]["body"]["days"]] == [17 * 2**20] * 2
    heads = dict.fromkeys(profile["days"])

    def execute():
        return boot.provision_studies(
            items,
            packet,
            trusted=packet["sha256"],
            heads=heads,
            guard=lambda: None,
            wait_until=lab[3],
            checkpoint=heads.__setitem__,
        )

    result = execute()
    assert result["status"] == "PROPOSAL_ONLY" and execute() == result
    for entry in items:
        assert "archive" not in s.read_v1(boot.Path(entry["root"]) / "plan.json")
