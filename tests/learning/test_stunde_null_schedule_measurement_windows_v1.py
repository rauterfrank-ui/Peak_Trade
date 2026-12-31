"""Private clocks and synthetic inputs. No registration, exchange or trading."""

from copy import deepcopy
import json
from pathlib import Path

import pytest

from tests.learning import test_stunde_null_schedule_capacity_v1 as cap
from tests.learning.test_stunde_null_schedule_bootstrap_v1 import (
    lab as lab,
    n1_path_reservation as n1_path_reservation,
)

pytestmark = pytest.mark.usefixtures("n1_path_reservation")
h = cap.h
b, p, s = h.boot, h.p, h.s
MIN, NS = h.MIN, h.NS


def complete(lab, head):
    return b.provision(
        lab[0], trusted=head, guard=lambda: None, wait_until=lab[3], checkpoint=lambda _: None
    )


def vary_books(lab, monkeypatch, shifts):
    original = p._page

    def read(request, sent, until):
        page = original(request, sent, until)
        delta = shifts.get(len(lab[2]), 0)
        if request[0] == "book" and delta:
            body = json.loads(page["body"])
            row = body["data"][0]
            if row["seqId"] == 2:
                row["ts"] = str(int(row["ts"]) - delta)
                page["body"] = json.dumps(body)
        return page

    monkeypatch.setattr(p, "_page", read)


@pytest.mark.parametrize("peak", [1, 3])
def test_maximum_from_either_window_used_only_by_matching_reader(lab, monkeypatch, peak):
    root, start, history, wake = lab
    # Second ADA book is older. Third book is fresh, so event gap grows
    # without changing the reader cadence. Control needs the larger bound too.
    vary_books(lab, monkeypatch, {peak: 351, 5: 375, 7: 375})
    st = start(minimum=2, attempts=3)
    for i in range(4):
        wake(st["wake_ns"])
        st = h.advance(root, st)
        assert (st["fit"] is None) == (i < 3)
    fit = deepcopy(st["fit"])
    assert fit["windows"]["count"] == 2
    assert fit["by_native"][h.ADA]["book"] == 2400 * p.MS
    assert fit["by_native"][h.ETH]["book"] == 2000 * p.MS
    for role in ("index", "mark"):
        assert fit["by_native"][h.ADA][role] == fit["by_native"][h.ETH][role]
    result = complete(lab, st["head"])
    assert result == b.readback(root, trusted=result["head"])
    assert result["status"] == "PROPOSAL_ONLY" and fit == result["fit"]
    assert [n for n, _ in history] == [h.ADA, h.ETH] * 4
    report = result["result"]["calibration"]
    metrics = {
        name: [p.window_metrics(x["raw"]) for x in group["train"]]
        for name, group in report["samples"].items()
    }
    assert fit["windows"]["evidence"] == s.dg(metrics)
    chosen = metrics[h.ADA][peak // 2]["peaks"]["book"]
    assert chosen["reader_gap_ns"] == 2 * NS
    assert (
        chosen["reader_gap_ns"] + chosen["previous_age_ns"] - chosen["age_ns"]
        == chosen["event_gap_ns"]
        == 2351 * p.MS
    )
    for group in report["samples"].values():
        train, control = group["train"], group["control"]
        assert len(train) == len(control) == 2
        for first, second in (train, control):
            assert second["raw"]["start"] // MIN * MIN - 100 * MIN > first["known_ns"]
        assert control[0]["raw"]["start"] // MIN * MIN - 100 * MIN > fit["frozen_ns"]


@pytest.mark.parametrize(
    "bad",
    [
        "missing",
        "repeat",
        "reversed",
        "control",
        "overlap",
        "evidence",
        "count",
        "method",
        "lost_control",
        "extra_control",
        "downgrade",
        "report_method",
    ],
)
def test_failed_window_cannot_be_resealed(lab, bad):
    result = complete(lab, lab[1]([h.ADA], minimum=2)["head"])["result"]
    report = result["calibration"]
    group = report["samples"][h.ADA]
    train = group["train"]
    fit = report["gap_fit"]
    if bad == "missing":
        train.pop()
    elif bad == "repeat":
        train[1] = train[0]
    elif bad == "reversed":
        train.reverse()
    elif bad == "control":
        train[1] = group["control"][0]
    elif bad == "overlap":
        train[1]["raw"]["start"] = train[0]["known_ns"] + 1
    elif bad == "evidence":
        fit["windows"]["evidence"] = s.dg("different")
    elif bad == "count":
        fit["windows"]["count"] = 1
    elif bad == "method":
        fit["windows"]["method"] = "different"
    elif bad == "lost_control":
        group["control"].pop()
    elif bad == "extra_control":
        group["control"].append(group["control"][-1])
    elif bad == "report_method":
        report["method"] = b.VERSION
    elif bad == "downgrade":
        del fit["windows"]
    result["preparation"]["freshness"]["gap_fit"] = deepcopy(fit)
    result["preparation"]["calibration"]["source"] = s.dg(report)
    with pytest.raises(ValueError, match="FIT_OVERLAP" if bad == "overlap" else "SCHEDULE"):
        b.q._calibration(result, report, result["options"], p.clock())


def test_last_control_is_final_and_cannot_widen_table(lab, monkeypatch):
    vary_books(lab, monkeypatch, {4: 300})
    state = complete(lab, lab[1]([h.ADA], minimum=2, attempts=4)["head"])
    assert state["fit"]["by_native"][h.ADA]["book"] == 2 * NS
    assert state["status"] == "BLOCKED" and state["result"] is None
    assert state["failures"][-1]["failure"] == "S4_SCHEDULE_FRESH_GAP"
    assert h.advance(lab[0], state) == state and len(lab[2]) == 4


@pytest.mark.parametrize("count,attempts,expected", [(1, 2, 2), (1, 3, 2), (3, 4, 3)])
def test_budget_uses_all_windows_and_preserves_attempt_cap(lab, count, attempts, expected):
    items = cap.entries(lab)
    for entry in items:
        entry["constraints"].update(minimum=count, attempts=attempts)
    profile = cap.profile(items)
    original = deepcopy(items)
    body = cap.plan(items, storage_profile=profile)["body"]
    assert body["window_method"] == p.fresh.WINDOWS and items == original
    for row, ticket in zip(body["days"], body["storage"]["body"]["days"], strict=True):
        assert row["windows_per_group"] == expected and row["retry_reserve"] == attempts - expected
        packets = 2 * (attempts + expected)
        assert row["estimate"]["packets"] == packets
        assert row["estimate"]["rereads"] == 2 * packets
        assert ticket["archive_bytes"] == (packets + 3) * 2**20
    assert not lab[2]


@pytest.mark.parametrize("bad", ["attempts", "time", "zero", "bool"])
def test_new_study_never_falls_back_to_one(lab, bad):
    items = cap.entries(lab)
    limits = items[-1]["constraints"]
    if bad == "attempts":
        limits["attempts"] = 1
    if bad == "time":
        limits["before_ns"] = p.clock() + 240 * MIN
    if bad == "zero":
        limits["minimum"] = 0
    if bad == "bool":
        limits["minimum"] = True
    with pytest.raises(ValueError, match="BOOT_"):
        cap.plan(items)
    assert not lab[2] and all(not Path(item["root"]).exists() for item in items)


def test_old_compact_programme_preserves_original_cost_and_proof(lab, monkeypatch):
    items = cap.entries(lab)
    profile = cap.profile(items)
    store = b.storage.ledger.store
    monkeypatch.setattr(store, "_load", lambda: [0.1] * 3)
    monkeypatch.setattr(store, "_memory_pressure", lambda: "NORMAL")
    packet = cap.plan(items, storage_profile=profile, _compact_v2=True)
    assert "window_method" not in packet["body"]
    assert packet["sha256"] != cap.plan(items, storage_profile=profile)["sha256"]
    heads = dict.fromkeys(profile["days"])

    def run():
        return b.provision_studies(
            items,
            packet,
            trusted=packet["sha256"],
            heads=heads,
            guard=lambda: None,
            wait_until=lab[3],
            checkpoint=heads.__setitem__,
        )

    result = run()
    assert result["status"] == "PROPOSAL_ONLY" and run() == result
    assert len(lab[2]) == 8
    for item in items:
        old = s.read_v1(Path(item["root"]) / "plan.json")
        assert "window_method" not in old and old["minimum"] == 1


def test_one_missing_training_packet_does_not_count_as_window(lab, monkeypatch):
    root, start, history, wake = lab
    collect = b._capture
    calls = []

    def first_timeout(*args):
        calls.append(p.clock())
        if len(calls) == 1:
            raise TimeoutError
        return collect(*args)

    monkeypatch.setattr(b, "_capture", first_timeout)
    initial = start([h.ETH], minimum=2, attempts=3)
    failed = h.advance(root, initial)
    assert failed["fit"] is None and failed["status"] == "train"
    assert failed["wake_ns"] > calls[0] and failed["capacity"]["packets"] == 4
    wake(failed["wake_ns"])
    first = h.advance(root, failed)
    assert first["fit"] is None and first["status"] == "train"
    final = complete(lab, first["head"])
    assert final["status"] == "PROPOSAL_ONLY" and len(history) == 4 and len(calls) == 5
    assert len(final["result"]["calibration"]["training_failures"]) == 1
    assert final["fit"]["windows"]["count"] == 2


def test_rejected_page_does_not_reset_event_baseline():
    def page(ms, seen):
        return dict(
            role="book",
            received=seen * p.MS,
            body=json.dumps(dict(code="0", data=[dict(ts=str(ms))])),
        )

    raw = dict(
        start=NS,
        pages=[page(1200, 1250), page(2300, 2333)],
        rejected=[dict(position=1, page=page(1100, 2000))],
    )
    peak = p.window_metrics(raw)["peaks"]["book"]
    assert peak["event_gap_ns"] == 1100 * p.MS and peak["reader_gap_ns"] == 1083 * p.MS
