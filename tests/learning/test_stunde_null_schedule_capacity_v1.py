"""Capacity probes use private clocks and synthetic pages. No service or venue."""

from copy import deepcopy
from pathlib import Path

import pytest

from tests.learning import test_stunde_null_schedule_bootstrap_v1 as h
from tests.learning.test_stunde_null_schedule_bootstrap_v1 import (
    lab as lab,
    n1_path_reservation as n1_path_reservation,
)

boot, p, s = h.boot, h.p, h.s
cap, NS, MIN = boot.capacity, h.NS, h.MIN
pytestmark = pytest.mark.usefixtures("n1_path_reservation")


def design():
    policy = h.fixture.base.policy(p.clock())
    del policy["calibration"]
    policy["freshness"] = h.fixture.split_limits()
    return policy


def limits(stop):
    return dict(
        minimum=1, attempts=2, budget_ns=18 * NS, before_ns=stop, floor_ns=NS, step_ns=NS // 10
    )


def entries(lab):
    root, _, _, _ = lab
    result = []
    for i in range(2):
        date = p.clock() // s.DAY * s.DAY + (i + 2) * s.DAY
        key = str(date)
        start = date + 2 * s.DAY + MIN
        roster = sorted([h.ADA, h.ETH])
        options = {k: {} for k in roster}
        draft = dict(
            windows={key: dict(start=boot.ctx._iso(start), end=boot.ctx._iso(start + s.DAY - MIN))},
            preparation=design(),
            journal=dict(lead_ns=40 * NS, funding={key: dict.fromkeys(options)}),
            qualification=dict(days={key: options}),
        )
        result.append(
            dict(
                root=str(root.with_name(key)),
                universe=roster,
                draft=draft,
                constraints=limits(p.clock() + (i + 1) * s.DAY),
            )
        )
    return result


def profile(items):
    parent = Path(items[0]["root"]).parent / "offline"
    parent.mkdir(mode=0o700)

    def location(name):
        path = parent / name
        path.mkdir(mode=0o700, exist_ok=True)
        return str(path)

    days = {}
    for i, item in enumerate(items):
        day = next(iter(item["draft"]["windows"]))
        item["root"] = str(parent / f"archive{i}")
        days[day] = str(parent / f"work{i}")
        item["draft"].update(records=location(f"records{i}"), register=location(f"register{i}"))
    return dict(
        cycle=s.dg("cycle"),
        basis=s.dg("test ceilings"),
        days=days,
        bytes=dict.fromkeys(boot.storage.BOUNDS, 2**20),
        **{k: location(k) for k in ("budget", "office", "vault", "effects")},
    )


def plan(items, **changed):
    args = dict(start_ns=p.clock(), occupied=[], overhead_ns=NS, replay_ns=NS // 100)
    args.update(changed)
    return boot.plan_studies(items, **args)


def test_prior_counterexample_and_reserve(lab):
    root, start, history, _ = lab
    names = [f"S{i}-USDT-SWAP" for i in range(829)]
    for stop in (cap.after_history(p.clock()) + 18 * NS, p.clock() + 240 * MIN):
        with pytest.raises(ValueError, match="BOOT_CAPACITY"):
            start(names, **limits(stop))
    assert not root.exists() and not history
    state = start(names, **limits(p.clock() + 2 * s.DAY))
    est = state["capacity"]
    assert est["instruments"] == 829 and est["packets"] == 2487
    assert est["logical_pages"] == 2487 * 24 and est["rereads"] == 2 * 2487
    assert est["control_ns"] - est["freeze_ns"] > 100 * MIN
    assert not history and state["authority"] == "NONE"


def test_last_feasible_nanosecond_and_headroom(lab):
    items = entries(lab)
    first, second = plan(items)["body"]["days"]
    assert first["estimate"]["finish_ns"] == second["start_ns"]
    assert first["before_ns"] <= second["latest_start_ns"]
    at = first["latest_start_ns"]
    assert at > p.clock()
    plan(items, start_ns=at)
    with pytest.raises(ValueError, match="BOOT_CAPACITY"):
        plan(items, start_ns=at + 1)
    more = plan(items, replay_ns=2 * NS)["body"]
    assert more["finish_ns"] > second["estimate"]["finish_ns"]


def test_full_budget_at_minute_boundary_and_external_load(lab):
    t = p.clock() // MIN * MIN
    assert cap._slot(t + 43 * NS - 1, 18 * NS, [], 0, 5 * NS)[0] == t + 43 * NS - 1
    assert cap._slot(t + 43 * NS, 18 * NS, [], 0, 5 * NS)[0] == t + MIN
    assert cap._slot(t + NS - 1, 6 * NS, [], 0, 5 * NS + 1)[0] == t + NS
    block = cap.resources([[t + MIN, t + 2 * MIN], [t, t + MIN]], 1, 1)
    assert block["blocked"] == [[t - cap.INTERVAL, t + 2 * MIN + cap.INTERVAL]]
    assert cap._slot(t, 18 * NS, block["blocked"], 0, 5 * NS)[0] == t + 2 * MIN + cap.INTERVAL


@pytest.mark.parametrize(
    "bad", ["missing", "mismatch", "root", "window", "date", "budget", "load", "trial", "delay"]
)
def test_all_days_checked_before_first_request(lab, bad):
    items = entries(lab)
    second = items[1]
    (day,) = second["draft"]["windows"]
    cfg = {}
    if bad == "missing":
        second["universe"].pop()
    if bad == "mismatch":
        del second["draft"]["journal"]["funding"][day][h.ETH]
    if bad == "root":
        second["root"] = items[0]["root"]
    if bad == "window":
        second["draft"]["windows"][day]["start"] = boot.ctx._iso(int(day) + s.DAY + MIN)
    if bad == "date":
        items.reverse()
    if bad == "budget":
        second["constraints"]["budget_ns"] = 5 * NS
    if bad == "load":
        cfg["occupied"] = [[p.clock(), p.clock() + 2 * s.DAY]]
    if bad == "trial":
        second["draft"]["qualification"]["days"][day][h.ADA]["members"] = {
            "a": dict(blocks=[[second["constraints"]["before_ns"] // NS + 5999]])
        }
    if bad == "delay":
        cfg["replay_ns"] = True
    with pytest.raises(ValueError):
        plan(items, **cfg)
    assert not lab[2] and all(not Path(e["root"]).exists() for e in items)


def test_joint_exhaustion_even_when_days_fit_alone(lab):
    items = entries(lab)
    for item in items:
        item["constraints"]["before_ns"] = p.clock() + 350 * MIN
        boot._validate(
            boot._plan(
                item["universe"],
                design(),
                p.clock(),
                cap.resources([], NS, NS),
                lead_ns=40 * NS,
                windowed=True,
                **item["constraints"],
            )
        )
    with pytest.raises(ValueError, match="BOOT_CAPACITY"):
        plan(items)
    assert not lab[2]


def test_two_days_bound_at_live_consumer_and_reopen(lab):
    _, _, history, wake = lab
    start = p.clock()
    items = entries(lab)
    storage_profile = profile(items)
    original = deepcopy(items)
    packet = plan(items, storage_profile=storage_profile, occupied=[[start, start + MIN]])
    heads = {r["day"]: None for r in packet["body"]["days"]}

    def run():
        return boot.provision_studies(
            items,
            packet,
            trusted=packet["sha256"],
            heads=heads,
            guard=lambda: None,
            wait_until=wake,
            checkpoint=heads.__setitem__,
        )

    items[1]["constraints"]["step_ns"] += 1
    with pytest.raises(ValueError, match="BOOT_PROGRAMME"):
        run()
    assert not history
    items = deepcopy(original)
    result = run()
    assert (
        items == original and result["status"] == "PROPOSAL_ONLY" and result["authority"] == "NONE"
    )
    assert len(result["days"]) == 2 and all(heads.values())
    assert history[0][1] >= start + MIN + cap.INTERVAL
    assert [n for n, _ in history] == [h.ADA, h.ETH] * 8
    assert run() == result and len(history) == 16
    heads[next(iter(heads))] = None
    with pytest.raises(ValueError, match="BOOT_ROOT"):
        run()
    assert len(history) == 16


def test_remaining_capacity_checked_before_claim(lab):
    root, start, history, wake = lab
    original = p.clock()
    first = start(before_ns=original + 105 * MIN)
    wake(original + 10 * MIN)
    assert h.advance(root, first)["status"] == "EXPIRED"
    assert not history and not (root / "0").exists()


def test_training_retries_do_not_replace_required_successes(lab, monkeypatch):
    root, start, _, _ = lab
    first = start(minimum=2, attempts=2)

    def timeout(*args):
        raise TimeoutError

    monkeypatch.setattr(boot, "_capture", timeout)
    stopped = h.advance(root, first)
    assert stopped["status"] == "BLOCKED" and not stopped["result"]


def test_seed_and_packet_share_limiter(lab, monkeypatch):
    root, start, _, _ = lab
    old = p.trace.public._Limiter
    calls = []

    class Recorded(old):
        def wait(self):
            calls.append(self)
            return super().wait()

    monkeypatch.setattr(p.trace.public, "_Limiter", Recorded)
    state = h.advance(root, start())
    assert not state["failures"] and len(calls) == 24 and len(set(calls)) == 1


def test_multi_rejects_stale_or_incomplete_second_before_start(lab):
    _, _, history, wake = lab
    items = entries(lab)
    storage_profile = profile(items)
    packet = plan(items, storage_profile=storage_profile)

    def run():
        return boot.provision_studies(
            items,
            packet,
            trusted=packet["sha256"],
            heads=heads,
            guard=lambda: None,
            wait_until=wake,
            checkpoint=heads.__setitem__,
        )

    heads = {r["day"]: None for r in packet["body"]["days"]}
    old = packet["body"]["days"][0]["latest_start_ns"]
    packet["body"]["days"][0]["latest_start_ns"] += 1
    with pytest.raises(ValueError):
        run()
    packet["body"]["days"][0]["latest_start_ns"] = old
    wake(old + 1)
    with pytest.raises(ValueError, match="BOOT_CAPACITY"):
        run()
    assert not history and not any(Path(e["root"]).exists() for e in items)
    assert not list(Path(storage_profile["budget"]).iterdir())


def test_disjoint_groups_and_attempt_limits(lab):
    _, start, _, _ = lab
    state = start(minimum=2, attempts=4)
    est = state["capacity"]
    assert est["packets"] == 12 and est["rereads"] == 24
    assert est["lead_ns"] > 300 * MIN and est["control_ns"] > est["freeze_ns"] + 100 * MIN


def test_new_listing_exhausts_joint_budget_before_replacement(lab, monkeypatch):
    root, start, history, _ = lab
    first = start([h.ETH], before_ns=p.clock() + 160 * MIN)
    original = p._page

    def young(req, sent, until):
        import json

        page = original(req, sent, until)
        if req[0] == "venue":
            body = json.loads(page["body"])
            body["data"][0]["listTime"] = str((sent - NS) // p.MS)
            page["body"] = json.dumps(body)
        return page

    monkeypatch.setattr(p, "_page", young)
    state = h.advance(root, first)
    assert state["status"] == "EXPIRED" and state["result"] is None
    assert len(history) == 1 and not (root / "1").exists()


def test_legacy_is_readable_but_never_refilled(lab):
    root, start, history, _ = lab
    start()
    path = root / "plan.json"
    old = s.read_v1(path)
    del old["resources"]
    path.unlink()
    s.publish_v1(path, old)
    assert boot.readback(root, trusted=s.dg(old))["status"] == "train"
    with pytest.raises(ValueError, match="BOOT_LEGACY_READ_ONLY"):
        boot.advance(root, trusted=s.dg(old), guard=lambda: None)
    assert not history


def test_time_lost_during_guard_cannot_cross_a_reserved_window(lab):
    root, start, history, wake = lab
    now = p.clock()
    state = start(_resources=cap.resources([[now + MIN, now + 2 * MIN]], 1, 1))
    calls = []

    def guard():
        calls.append(True)
        if len(calls) == 2:
            wake(now + MIN)

    with pytest.raises(ValueError, match="BOOT_CAPACITY"):
        boot.advance(root, trusted=state["head"], guard=guard)
    assert not history


def test_negative_replay_cannot_create_capacity(lab):
    root, start, history, _ = lab
    with pytest.raises(ValueError, match="BOOT_RESOURCES"):
        start(_resources=dict(blocked=[], overhead_ns=0, replay_ns=-NS))
    assert not history and not root.exists()


def test_shared_cadence_on_first_page_of_next_packet(lab):
    root, start, history, wake = lab
    first = h.advance(root, start())
    done = s.read_v1(root / "0" / "receipt.json")["row"]["finished_ns"]
    assert first["wake_ns"] >= done + cap.INTERVAL
    wake(done + cap.INTERVAL - 1)
    assert h.advance(root, first)["head"] == first["head"] and len(history) == 1
    wake(first["wake_ns"])
    h.advance(root, first)
    assert len(history) == 2


def test_resume_after_checkpoint_before_following_day(lab):
    _, _, history, wake = lab
    items = entries(lab)
    storage_profile = profile(items)
    packet = plan(items, storage_profile=storage_profile)
    heads = {r["day"]: None for r in packet["body"]["days"]}

    def interrupt(day, pin):
        heads[day] = pin
        if len(history) == 2:
            raise RuntimeError("pause")

    def run(checkpoint):
        return boot.provision_studies(
            items,
            packet,
            trusted=packet["sha256"],
            heads=heads,
            guard=lambda: None,
            wait_until=wake,
            checkpoint=checkpoint,
        )

    with pytest.raises(RuntimeError, match="pause"):
        run(interrupt)
    assert len(history) == 2 and not Path(items[1]["root"]).exists()
    assert run(heads.__setitem__)["status"] == "PROPOSAL_ONLY"
    assert [n for n, _ in history] == [h.ADA, h.ETH] * 8
