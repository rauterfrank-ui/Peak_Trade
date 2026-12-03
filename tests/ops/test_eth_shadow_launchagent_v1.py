"""Restart the actual service loop against a retained offline plan and a virtual exchange."""

import json
import multiprocessing
import plistlib

import pandas as pd
import pytest

from scripts.ops import eth_shadow_launchagent_v1 as agent
from src.experiments import eth_swap_shadow_research_v1 as eth
from src.experiments.canonical_research_prepared_execution_v1 import digest_v1, publish_v1, read_v1

FIRST = pd.Timestamp("2026-12-03T18:06:00Z")


def archived_fixture(tmp_path):
    run, root = tmp_path / "original", tmp_path / "research"
    run.mkdir()
    profile = dict(
        first="2026-12-01T10:00:00Z", last="2026-12-01T10:01:00Z", count=2, initial=10000
    )
    plan = dict(
        start=FIRST.isoformat(),
        registered=(FIRST - 2 * eth.MINUTE).isoformat(),
        profiles={"candidate": profile, "reference": profile},
        tolerance=0.001,
        instrument="ETH-USDT-SWAP",
        metric=eth.METRIC,
        revision="fixture",
        parent="fixture",
    )
    loc = eth.ShadowResearchArchiveV1(run, root, digest_v1(plan))
    publish_v1(root / "plan.json", plan)
    archive = eth._owner(run, root)
    publish_v1(
        archive.safe_path_v1("registration.json"),
        dict(registered=plan["registered"], plan=loc.plan_digest, original=str(run)),
    )
    return loc, archive


def offline_sources(loc, patch):
    plan = read_v1(loc.root / "plan.json")
    patch.setattr(eth, "_revision", lambda: "fixture")
    patch.setattr(eth, "_original", lambda run: (plan["profiles"], {}, plan["parent"]))
    patch.setattr(eth, "register_v1", lambda *a: pytest.fail("unexpected registration"))


def service_process(loc, minute, events):
    # A fresh OS process has only the fixture paths and the original plan digest.
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(eth, "OWNER_ROOT", loc.root.parent / "owner")
        offline_sources(loc, patch)
        now = FIRST + minute * eth.MINUTE + pd.Timedelta(seconds=3)
        patch.setattr(eth, "_now", lambda: now.isoformat())

        def wait(target):
            if target > now:
                events.send(("waiting", target.isoformat()))
                events.recv()

        patch.setattr(agent, "_wait_until", wait)

        def fetch(endpoint, query, limiter):
            stamp = int(query["after"]) - 60000
            row = (
                {"instId": "ETH-USDT-SWAP", "fundingTime": str(stamp)}
                if "funding" in endpoint
                else [str(stamp), "10", "10", "10", "10", "1"]
            )
            events.send(("get", query["after"]))
            return json.dumps({"code": "0", "data": [row]}).encode(), [row]

        patch.setattr(eth.scheduled.source, "read_page", fetch)
        events.send(("result", agent.run_registered(loc)))


def phase(loc, minute, expected_count, expected_end):
    ctx = multiprocessing.get_context("spawn")
    parent, child = ctx.Pipe()
    proc = ctx.Process(target=service_process, args=(loc, minute, child))
    proc.start()
    child.close()
    try:
        for _ in range(expected_count):
            assert parent.poll(25)
            assert parent.recv() == ("get", str((FIRST + minute * eth.MINUTE).value // 1_000_000))
        assert parent.poll(25)
        event, value = parent.recv()
        assert event == expected_end
        if event == "result":
            proc.join(10)
            assert proc.exitcode == 0
        return value
    finally:
        if proc.is_alive():
            proc.kill()
        proc.join(10)
        parent.close()


@pytest.mark.parametrize("restart_minute", [1, 2])
def test_process_restart_uses_persisted_originals(tmp_path, monkeypatch, restart_minute):
    monkeypatch.setattr(eth, "OWNER_ROOT", tmp_path / "owner")
    loc, archive = archived_fixture(tmp_path)
    anchor = archive.safe_path_v1("registration.json")
    before = anchor.read_bytes()
    assert phase(loc, 0, 4, "waiting") == (FIRST + eth.MINUTE).isoformat()
    obs = archive.safe_path_v1("observations")
    (original,) = obs.glob("*.json")
    stamp = original.stat().st_mtime_ns
    if restart_minute == 1:
        assert (
            phase(loc, 1, 4, "waiting")
            == (FIRST.normalize() + pd.Timedelta(days=1, minutes=2)).isoformat()
        )
        assert len(list(obs.glob("*.json"))) == 2
    else:
        expected = dict(
            status="INCOMPLETE",
            plan=loc.plan_digest,
            first_missing=(FIRST + eth.MINUTE).isoformat(),
        )
        assert phase(loc, 2, 0, "result") == expected
        assert read_v1(loc.root / "agent" / "incomplete.json") == expected
        assert list(obs.glob("*.json")) == [original]
        assert (
            not (loc.root / "receipt.json").exists() and not (loc.root / "agent/meta.json").exists()
        )
    assert original.stat().st_mtime_ns == stamp
    assert (
        anchor.read_bytes() == before
        and digest_v1(read_v1(loc.root / "plan.json")) == loc.plan_digest
    )


def test_parked_plist_and_revision_binding(tmp_path, monkeypatch):
    monkeypatch.setattr(eth, "OWNER_ROOT", tmp_path / "owner")
    loc, _ = archived_fixture(tmp_path)
    offline_sources(loc, monkeypatch)
    config = plistlib.loads(plistlib.dumps(agent.launchagent(loc)))
    args = config["ProgramArguments"]
    assert args[:4] == ["/usr/bin/caffeinate", "-i", str(eth.scheduled.ROOT / "scripts/pt"), "-B"]
    assert args[-7:] == [
        "run",
        "--original-run",
        str(loc.original_run),
        "--root",
        str(loc.root),
        "--plan-digest",
        loc.plan_digest,
    ]
    assert config["KeepAlive"] == {"SuccessfulExit": False}
    monkeypatch.setattr(eth, "_revision", lambda: "foreign")
    with pytest.raises(ValueError, match="PLAN_BINDING_MISMATCH"):
        agent.launchagent(loc)


def test_clock_crossing_cannot_write_a_later_minute(tmp_path, monkeypatch):
    monkeypatch.setattr(eth, "OWNER_ROOT", tmp_path / "owner")
    loc, archive = archived_fixture(tmp_path)
    offline_sources(loc, monkeypatch)
    monkeypatch.setattr(eth, "_now", lambda: (FIRST + eth.MINUTE).isoformat())
    monkeypatch.setattr(
        eth.scheduled.source, "read_page", lambda *args: pytest.fail("unexpected GET")
    )
    with pytest.raises(ValueError, match="MINUTE_CHANGED"):
        eth.observe_minute_v1(loc, expected_close=FIRST)
    assert not archive.safe_path_v1("observations").exists()
