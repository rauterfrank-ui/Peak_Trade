"""Offline proof of the real N5 -> prepare -> account -> Cap24 path for Paper 2."""

from dataclasses import replace
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts.ops import prepare_ranked_paper_entry_v1 as entry
from scripts.ops import slot2_paper_preparation_v1 as preparation
from scripts.ops import slot2_paper_v1 as solo
from scripts.ops.scheduled_test_slots_v1 import host
from src.ops.bounded_peaktrade_system_composition_v1.zkp_paper_market_v1 import RankedPaperSlotV1
from tests.ops import test_zkp_lane1_paper_opening_v1 as markets
from tests.ops.test_scheduled_test_slots_v1 import NOW, approved, env  # noqa: F401

pytestmark = pytest.mark.usefixtures("n1_path_reservation")


@pytest.fixture
def queued_job(env, approved, monkeypatch):
    env.j.enqueue(env.run)
    return preparation_inputs(env, approved, monkeypatch)


def preparation_inputs(env, approved, monkeypatch, *, independent=False):
    clock = env.clock
    monkeypatch.setattr(markets, "C1", NOW // 60 * 60)
    clock.now = markets.C1 + 62.2
    monkeypatch.setattr(entry, "time", clock.time)
    monkeypatch.setattr(preparation, "time", clock.time)
    monkeypatch.setattr(preparation, "monotonic", clock.time)
    monkeypatch.setattr(solo, "inspect_code_provenance_v1", lambda _: env.clean)
    monkeypatch.setenv("PT_SLOT2_FUNDING_EXCLUSIVE_RECEIVER", str(env.j.root))
    j, run = env.j, env.run
    roots = approved.sources(j)
    cfg = host.selection(run, 2, roots)
    _, slot = host.read_ranked_paper_slot_v1(cfg)
    root = j.root / run.session(2)
    if independent:
        root = j.root.parent / "solo-paper-2"
        cfg["session_id"] = root.name
        if "independent_slot5_session" in cfg:
            cfg["independent_slot5_session"] = root.name
    path = host.profile_path(root)

    def prepare(target=root):
        args = ["prepare", "--run-root", str(target)]
        if independent:
            monkeypatch.setenv("PT_INDEPENDENT_PAPER_FUNDING_WS_SESSION", target.name)
        for name, folder in roots.items():
            args.extend(["--" + name.replace("_", "-"), str(folder)])
        return solo.main(args)

    case = SimpleNamespace(
        slot=slot,
        prepare=prepare,
        profile=path,
        root=root,
        clock=clock,
        attempts=[],
        waits=[],
        mode="stale",
        j=j,
        run=run,
        cfg=cfg,
    )

    def wait(seconds):
        case.waits.append(seconds)
        clock.now += seconds
        if case.mode == "stop":
            root.mkdir()
            (root / "STOP").touch()
        elif case.mode == "changed":
            approved.topology_root.rename(env.folder / "replaced")
        elif case.mode == "expired":
            clock.now = run.created + 3600
        elif case.mode == "race":
            j.change(
                run,
                5,
                "QUEUED",
                "PREPARING",
                binding={"config": {"native_instrument_id": slot.native_id}},
            )

    class Transport:
        def __init__(self, *, timeout_seconds, max_request_count):
            assert (timeout_seconds, max_request_count) == (6, 13)
            self.calls = []
            self.step = len(case.attempts)
            case.attempts.append(self.calls)
            self.receipts, _, _ = markets._observations(
                self.step, slot=slot, funding_cut=markets.C1 + 1200
            )

        def get(self, *, endpoint, auth_required, pretrade_decision_id, get_cache_policy):
            name = pretrade_decision_id.rsplit(":", 1)[1]
            self.calls.append(name)
            receipt = self.receipts[name]
            assert not auth_required and endpoint == receipt.endpoint
            assert pretrade_decision_id.startswith(root.name + ":slot2-v1-opening-")
            if name == "funding":
                row = receipt.payload["data"][0]
                if case.mode not in ("fresh", "late", "broken-package") and (
                    self.step == 0 or case.mode == "twice"
                ):
                    row["ts"] = str(int((clock.now - 299.578038) * 1000))
                if case.mode == "late":
                    row["ts"] = str(int((clock.now - 179.99) * 1000))
                if case.mode == "bad-method":
                    row["method"] = "next_period"
                if case.mode == "foreign":
                    row["instId"] = "OTHER-USDT-SWAP"
                if case.mode == "transport":
                    receipt = replace(receipt, http_status=429)
                if case.mode == "empty-rate":
                    row["fundingRate"] = ""
                if case.mode == "bad-rate":
                    row["fundingRate"] = "0.1"
                if case.mode == "no-period":
                    del row["nextFundingTime"]
                if case.mode == "wrong-request":
                    pretrade_decision_id = "foreign:slot2-v1-opening-other:funding"
            if name == "mark" and case.mode == "late":
                clock.now += 0.02
            if name == "book" and case.mode == "broken-package":
                receipt = replace(receipt, http_status=503)
            raw = json.dumps(receipt.payload).encode()
            receipt = replace(
                receipt,
                pretrade_decision_id=pretrade_decision_id,
                body_sha256=sha256(raw).hexdigest(),
            )
            self.raw_response_sink_v1(result=receipt, body=raw)
            return receipt

    monkeypatch.setattr(preparation, "sleep", wait)
    monkeypatch.setattr(preparation, "FullCoreProductiveReadOnlyGetTransportV1", Transport)
    return case


@pytest.fixture
def job(queued_job, approved):
    j, run, cfg = queued_job.j, queued_job.run, queued_job.cfg
    j.change(
        run,
        2,
        "QUEUED",
        "PREPARING",
        binding=dict(
            config=cfg, scope=host.SCOPE, local_approval=host.approval_digest(approved, run, 2)
        ),
    )
    return queued_job


def test_two_stale_gets_block_only_paper2_before_dispatch(queued_job, approved, monkeypatch):
    case = queued_job
    case.mode = "twice"
    commands = []

    def child(slot, args, lock):
        commands.append((slot, args[0]))
        assert (slot, args[0]) == (2, "prepare")
        with pytest.raises(SystemExit) as exc:
            solo.main(list(map(str, args)))
        assert exc.value.code == 2
        raise RuntimeError("SLOT_2_EXIT_2")

    monkeypatch.setattr(host, "call_starter", child)
    assert host.drive(case.j, case.run, 2, approved) == "BLOCKED"
    assert case.j.job(case.run, 2)["reason"] == "SLOT_2_EXIT_2"
    assert commands == [(2, "prepare")] and case.attempts == [["funding"], ["funding"]]
    assert case.waits == [2] and not case.root.exists() and not case.profile.exists()
    assert all(case.j.job(case.run, lane)["state"] == "QUEUED" for lane in (1, 4, 5))


@pytest.mark.parametrize("mode", ["fresh", "stale"])
def test_one_complete_capture_and_one_account(job, mode):
    job.mode = mode
    assert job.prepare() == 0
    assert job.waits == ([] if mode == "fresh" else [2])
    if mode == "stale":
        assert job.attempts[0] == ["funding"]
    assert len(job.attempts) == 1 + len(job.waits)
    calls = job.attempts[-1]
    assert calls[0] == "funding" and len(set(calls)) == len(calls) == 13
    profile = json.loads(job.profile.read_bytes())
    host.verify_profile(job.profile, job.cfg)
    folder = job.profile.parent
    admitted = Path(profile["paper_account_opening"]["market_dir"])
    assert admitted.parent == folder
    assert set(json.loads((admitted / "receipts.json").read_bytes())) == set(calls)
    rejected = [d for d in folder.glob("opening-market-*") if d != admitted]
    assert len(rejected) == len(job.waits)
    for d in rejected:
        assert set(json.loads((d / "receipts.json").read_bytes())) == {"funding"}
        assert json.loads((d / "funding-rejected.json").read_bytes())["reason"].endswith("STALE")
    assert Path(profile["paper_cap24"]["root"]) == folder / "cap24/LANE_2"
    assert profile["native_instrument_id"] == job.slot.native_id
    assert not job.root.exists()
    assert job.prepare() == 0 and len(job.attempts) == 1 + len(job.waits)
    assert all(job.j.job(job.run, s)["state"] == "QUEUED" for s in (1, 4, 5))


@pytest.mark.parametrize(
    "mode, count, waited",
    [
        ("twice", 2, True),
        ("transport", 1, False),
        ("foreign", 1, False),
        ("bad-method", 1, False),
        ("bad-rate", 1, False),
        ("empty-rate", 1, False),
        ("no-period", 1, False),
        ("late", 13, False),
        ("broken-package", 13, False),
        ("wrong-request", 1, False),
        ("stop", 1, True),
        ("changed", 1, True),
        ("expired", 1, True),
        ("race", 1, True),
        ("unknown", 1, False),
        ("no-time", 1, False),
        ("not-preparing", 0, False),
    ],
)
def test_failure_never_publishes_or_restarts_a_partial_attempt(
    job, monkeypatch, mode, count, waited
):
    job.mode = mode
    if mode == "unknown":
        monkeypatch.delenv("PT_SLOT2_FUNDING_EXCLUSIVE_RECEIVER")
    if mode == "no-time":
        with job.j.transaction() as db:
            age = int(job.clock.now - job.run.created) + 2
            db.execute("UPDATE host SET max_age=?", (age,))
            db.execute("UPDATE runs SET deadline=?", (job.run.created + age,))
    if mode == "not-preparing":
        job.j.change(job.run, 2, "PREPARING", "BLOCKED")
    with pytest.raises(SystemExit) as exc:
        job.prepare()
    assert exc.value.code == 2
    assert job.waits == ([2] if waited else [])
    assert sum(map(len, job.attempts)) == count
    folder = job.profile.parent
    assert not any(
        (folder / name).exists()
        for name in (
            "slot-gebunden.json",
            "paper-opening.json",
            "paper-opening-source.json",
            "cap24",
        )
    )
    if count and mode not in ("changed", "stop"):
        with pytest.raises(SystemExit):
            job.prepare()
        assert sum(map(len, job.attempts)) == count


@pytest.mark.parametrize(
    "event_age, received_age, due, accepted",
    [
        (180000, 15000, 1, True),
        (180001, 15000, 1, False),
        (180000, 15001, 1, False),
        (20, 10, 0, False),
        (10, 11, 1, False),
        (10, -1, 1, False),
    ],
)
def test_independent_millisecond_boundaries(event_age, received_age, due, accepted):
    slot = RankedPaperSlotV1(
        "LANE_2",
        "AKE-USDT-SWAP",
        "okx_eea:linear_perpetual:AKE:USDT:USDT:ake-usdt-swap",
        "AKE",
        "USDT",
        "SWAP",
    )
    receipts, _, now = markets._observations(slot=slot)
    label = "case:slot2-v1-opening-1"
    result = receipts["funding"]
    result.payload["data"][0].update(
        ts=str(int(now * 1000) - event_age), fundingTime=str(int(now * 1000) + due)
    )
    body = json.dumps(result.payload).encode()
    got = preparation.FundingGet(
        replace(
            result,
            pretrade_decision_id=label + ":funding",
            acquired_at_utc=datetime.fromtimestamp(
                now - received_age / 1000, timezone.utc
            ).isoformat(),
            body_sha256=sha256(body).hexdigest(),
        ),
        body,
    )
    if accepted:
        preparation.check_funding(got, slot, label, now)
    else:
        with pytest.raises(ValueError):
            preparation.check_funding(got, slot, label, now)


def test_archive_tamper_after_market_bind_blocks_account(job, monkeypatch):
    job.mode = "fresh"
    capture = preparation.capture_slot2

    def changed(*args, **kwargs):
        market = capture(*args, **kwargs)
        (kwargs["output"] / "funding.json").write_bytes(b"{}")
        return market

    monkeypatch.setattr(preparation, "capture_slot2", changed)
    with pytest.raises(SystemExit):
        job.prepare()
    assert not job.profile.exists() and not (job.profile.parent / "paper-opening.json").exists()


@pytest.mark.parametrize(
    "lane, delivery",
    [
        ("LANE_1", False),
        ("LANE_3", False),
        ("LANE_4", False),
        ("LANE_5", False),
        ("LANE_2", True),
    ],
)
def test_no_foreign_slot_or_delivery_get(lane, delivery, tmp_path):
    slot = RankedPaperSlotV1(
        lane,
        "A-USDT-280101" if delivery else "A-USDT-SWAP",
        "unused",
        "A",
        "USDT",
        "FUTURES" if delivery else "SWAP",
    )
    before = set(tmp_path.iterdir())
    with pytest.raises(ValueError, match="SLOT2_OPENING_SCOPE"):
        preparation.capture_slot2(None, label="s:slot2-v1-opening-1", output=tmp_path, slot=slot)
    assert set(tmp_path.iterdir()) == before


@pytest.mark.parametrize("cut", ["account", "cap24"])
def test_elapsed_funding_lifetime_blocks_handoff(job, monkeypatch, cut):
    job.mode = "fresh"
    publish = entry.immutable_json_v1
    persist = entry.persist_binding_evidence_atomic_v1

    def write(path, data):
        publish(path, data)
        if path.name == "paper-opening.json" and cut == "account":
            job.clock.now += 16

    def save(**kwargs):
        persist(**kwargs)
        if cut == "cap24":
            job.clock.now += 16

    monkeypatch.setattr(entry, "immutable_json_v1", write)
    monkeypatch.setattr(entry, "persist_binding_evidence_atomic_v1", save)
    with pytest.raises(SystemExit):
        job.prepare()
    assert not job.profile.exists() and not job.waits
    assert (job.profile.parent / "paper-opening.json").exists()
    assert (job.profile.parent / "cap24/LANE_2").exists() == (cut == "cap24")


def test_conflicting_active_receiver_blocks_extra_get(job):
    job.j.change(
        job.run,
        5,
        "QUEUED",
        "PREPARING",
        binding={"config": {"native_instrument_id": job.slot.native_id}},
    )
    before = job.j.db.read_bytes()
    with pytest.raises(SystemExit):
        job.prepare()
    assert job.attempts == [["funding"]] and not job.waits
    assert job.j.db.read_bytes() == before


def test_manual_preparation_has_no_extra_budget(tmp_path):
    with pytest.raises(ValueError, match="NO_REQUEST_BUDGET"):
        preparation.slot2_prepare_deadline(tmp_path / "manual", {}, NOW, extra=True)


@pytest.mark.parametrize("lane", [1, 3, 4, 5])
def test_foreign_scheduled_name_cannot_be_a_manual_paper2_root(job, lane):
    target = job.root.with_name(job.run.session(lane))
    with pytest.raises(SystemExit):
        job.prepare(target)
    assert not job.attempts and not target.exists()
    assert not host.profile_path(target).parent.parent.exists()


def test_independent_expired_ws_and_stale_get_never_borrow_receiver_budget(
    env, approved, monkeypatch, capsys
):
    from src.ops import opening_funding_ws_v1 as stream

    case = preparation_inputs(env, approved, monkeypatch, independent=True)
    case.mode = "stale"
    monkeypatch.setattr(stream, "snapshot", lambda *args: (None, "NO_VALID_PUSH"))
    with pytest.raises(SystemExit) as exc:
        case.prepare()
    assert exc.value.code == 2 and "OPENING_NO_REQUEST_BUDGET" in capsys.readouterr().err
    assert not case.profile.exists() and not case.root.exists()
    assert case.attempts == [["funding"]] and not case.waits
