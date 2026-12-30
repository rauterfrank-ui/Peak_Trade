"""Only private test journals, synthetic N5 and synthetic UTC events. No starts."""

from copy import deepcopy
from dataclasses import replace
import pandas as pd
from tests.learning import test_stunde_null_schedule_research_v1 as trial
from tests.learning.test_stunde_null_schedule_research_v1 import (
    study as study,
    custody as custody,
    auto as auto,
    measured as measured,
    ready as ready,
    prepared as prepared,
    possible as possible,
    policy as policy,
)
import json
import shutil
import pytest

from scripts.ops import offline_schedule_supply_v1 as subject
from tests.learning.test_stunde_null_schedule_signal_v1 import (
    five as five,
    approved as approved,
    case as case,
    env as env,
    day as day,
    n1_path_reservation as n1_path_reservation,
    series as series,
    inbox as inbox,
    source,
)

s, m = subject.s, subject.market
pytestmark = pytest.mark.usefixtures("n1_path_reservation")


@pytest.fixture
def provision(inbox, monkeypatch):
    t = inbox
    c = t.a.day.c
    t.folder = t.root.parent / "supply"
    t.key = str(t.a.opening)
    plan = deepcopy(t.a.plan)
    for k in ("native", "instrument"):
        del plan["days"][0][k]
    grid = dict(
        first_close="2030-01-01T00:01:00Z",
        search_at="2030-01-01T07:00:00Z",
        second_close="2030-01-01T08:01:00Z",
        extra_fast=7,
        tolerance=0.01,
    )
    t.proposal = s.sealed(dict(origins="NEW_PUBLIC_N5", series=plan, windows={t.key: grid}))
    t.chosen = dict(
        instrument=c.scope["instrument"], native=c.scope["native"], topology=c.scope["topology"]
    )
    read = m.read_first
    t.count = []

    def first(root, revision, at):
        if root.name == t.key:
            return dict(t.chosen)
        return read(root, revision, at)

    def capture(root, revision, guard):
        guard()
        t.count.append(root)
        if root.name == t.key:
            root.mkdir()
            return
        shutil.copytree(c.capture, root, ignore=shutil.ignore_patterns("topology"))
        number = json.loads((root / "market-capture.json").read_bytes())["final_cap21_round"]
        item = dict(
            instId=t.chosen["native"],
            instType="SWAP",
            ctType="linear",
            uly=t.chosen["native"].removesuffix("-SWAP"),
        )
        (root / f"universe-acquisition-{number}.json").write_text(
            json.dumps(dict(instruments_payload=dict(data=[item])))
        )

    publish = m._publish
    monkeypatch.setattr(m, "_capture", capture)
    monkeypatch.setattr(m, "_rank", lambda *a: None)
    monkeypatch.setattr(
        m, "_publish", lambda root, *args: publish(root, *args) if root.name != t.key else None
    )
    monkeypatch.setattr(m, "read_first", first)
    t.start = lambda: subject.prepare(
        t.folder, t.proposal, trusted=t.proposal["sha256"], veto=lambda: t.a.day.stop
    )
    t.advance = lambda: subject.advance(
        t.folder,
        trusted=t.trusted,
        veto=lambda: t.a.day.stop,
        approval=subject.watch.execution.host.LocalApproval("fixture", "synthetic"),
    )
    return t


def test_book_resume_and_supply(provision, monkeypatch):
    t = provision
    t.trusted = t.start()
    original = s.read_v1(t.folder / "source/manifest.json")
    assert original["first"][t.key]["choice"] == t.chosen
    assert t.advance()["days"][0]["status"] == "WAIT_SIGNAL"
    assert t.advance()["days"][0]["status"] == "WAIT_SIGNAL"
    assert not t.reads
    cal = s.read_v1(t.folder / f"source/calendar/{t.key}.json")
    assert cal["booking"]["calendar"]["body"]["terms"][0]["manual_id"] is None
    t.clock.now = source.NOW + 1

    # Deliberately end at the handoff. No role executor is invoked.
    def handoff_only(supervisor, series, **kw):
        return supervisor.windows.handoff.poll(series, **kw)["days"][0]

    monkeypatch.setattr(subject.watch.ScheduleSupervisor, "poll", handoff_only)
    for offset in (1, 1.05, 4):
        t.clock.now = source.NOW + offset
        outcome = t.advance()
    assert outcome["status"] == "WAIT_ROLES", outcome
    assert len(t.count) == 2
    public = subject.signals._layout(t.folder / "copy")[2]
    selected = m.read_first(t.count[-1], t.run.sha, t.clock.now)
    assert selected["native"] == t.chosen["native"]
    assert t.advance()["status"] == "WAIT_ROLES" and len(t.count) == 2
    queue = s.journal.Journal(public / "receiver")
    assert queue.plan(t.run)["state"] in ("WAIT_START", "QUEUED")
    for slot in (1, 2, 4, 5):
        path = (
            subject.signals._layout(t.folder / "copy")[0]
            / f"receiver/s4-roles/{t.run.id}/prepare-{slot}.json"
        )
        assert s.read_v1(path)["config"]["native_instrument_id"] == selected["native"]


def test_no_planted_choice(provision):
    t = provision
    t.proposal["body"]["series"]["days"][0].update(t.chosen)
    t.proposal = s.sealed(t.proposal["body"])
    with pytest.raises(ValueError, match="SUPPLY_RULE"):
        t.start()
    assert not t.folder.exists()


def test_pause_stops_before_capture(provision):
    t = provision
    service = subject.signals.service
    stop = service._SERVICE / service._STOPS[0]
    stop.mkdir(parents=True)
    (stop / "PAUSE").touch()
    with pytest.raises(ValueError, match="SUPPLY_STOP"):
        t.start()
    assert not t.count and not t.folder.exists()


def test_manifest_pin_and_veto(provision):
    t = provision
    pin = t.start()
    t.trusted = s.dg("other")
    with pytest.raises(ValueError, match="SUPPLY_PIN"):
        t.advance()
    t.trusted = pin
    t.a.day.stop = True
    assert t.advance()["status"] == "VETO"


def test_held_even_if_ranked_elsewhere(inbox):
    c = inbox.a.day.c
    rank = m.owner.load_and_validate_ranking_snapshot_v1(
        c.capture / "ranking", expected_repository_sha=c.run.sha
    ).snapshot.to_dict()
    order = m._members(rank, None)
    keys = {
        row["canonical_instrument_id"]: row["venue_native_id"] for row in rank["ranked_candidates"]
    }
    held = dict(instrument=order[1], native=keys[order[1]])
    assert m._members(rank, held) == [order[0], order[2], order[1], *order[3:]]
    with pytest.raises(ValueError, match="INELIGIBLE"):
        m._members(rank, dict(held, native="OTHER-SWAP"))
    with pytest.raises(ValueError, match="INELIGIBLE"):
        m._members(rank, dict(held, instrument="other"))


def test_original_is_the_published_lane_not_a_rank(inbox):
    t = inbox
    c = t.a.day.c
    original = m.read_first(c.capture, t.run.sha, source.NOW + 1)
    assert original["native"] == c.scope["native"]
    assert original["selections"]["LANE_3"] == c.scope["selection"]
    with pytest.raises(ValueError, match="SUPPLY_LANE_3"):
        m.read_first(c.capture, t.run.sha, source.NOW + 86400)
    with pytest.raises(ValueError, match="SUPPLY_CAPTURE_SCOPE"):
        m.read_first(c.capture, t.run.sha, source.NOW - 1)


def test_pinned_origin_cannot_fallback(provision):
    t = provision
    body = t.proposal["body"]
    body["origins"] = {t.key: t.chosen["topology"]}
    t.proposal = s.sealed(body)
    with pytest.raises(ValueError, match="SUPPLY_RULE"):
        t.start()
    assert not t.count and not t.folder.exists()


def test_precision_restart_and_loss(provision):
    t = provision
    t.clock.now += 0.1
    t.trusted = t.start()
    assert t.advance()["days"][0]["status"] == "WAIT_CALENDAR"
    t.clock.now += 1
    assert t.advance()["days"][0]["status"] == "WAIT_SIGNAL"
    (t.folder / f"source/calendar/{t.key}.json").unlink()
    state = t.advance()["days"][0]
    assert state["status"] == "FAULT" and len(t.count) == 1


def test_original_ranking_and_first_publication(inbox, monkeypatch):
    from tests.ops import test_single_selected_future_runtime_binding_v1 as fixture
    import gzip

    c = inbox.a.day.c
    inbox.clock.now = source.NOW + 1
    root = inbox.root.parent / "fresh-market"
    root.mkdir()
    shutil.copytree(c.capture / "cap21-2", root / "cap21-2")
    meta = json.loads((c.capture / "market-capture.json").read_bytes())
    original = m.owner.load_and_validate_universe_snapshot_v1(
        root / "cap21-2", expected_repository_sha=inbox.run.sha
    )
    ids = [i.venue_native_inst_id for i in original.snapshot.instruments]
    (root / "market-capture.json").write_text(json.dumps(dict(meta, final_cap21_native_ids=ids)))
    with gzip.open(root / "economic-md-bundles.json.gz", "wt") as stream:
        json.dump({n: dict(marks=[], ticker=None, failure_codes=[]) for n in ids}, stream)
    monkeypatch.setattr(
        m.market,
        "build_cap22_feature_production_snapshot_for_cap21_universe_only_v1",
        lambda *, universe_snapshot, **kw: fixture.synthesize_ready_feature_production_snapshot_v1(
            universe_snapshot
        ),
    )
    m._rank(root, inbox.run.sha, lambda: None)
    m._publish(root, inbox.run.sha, None, lambda: None)
    choice = m.read_first(root, inbox.run.sha, inbox.clock.now)
    assert choice["lane"] == "LANE_3" and len(choice["selections"]) == 5
    with pytest.raises(ValueError, match="SUPPLY_TOPOLOGY"):
        m._publish(root, inbox.run.sha, None, lambda: None)


def test_study_inputs(possible, monkeypatch):
    t = possible
    res = t.step()
    assert res["status"] == "WAIT_READBACK"
    t.clock.now = pd.Timestamp(res["wake"]).timestamp()
    assert t.step()["status"] == "WAIT_REVIEW"
    trial._supply_context(t, monkeypatch)
    provide = t.run_roles.context_source
    root = t.root.parent / "study-supply"
    receive = subject._context(root, lambda: False)

    def feed(key, stage, parent):
        packet = receive(key, stage, parent)
        if packet is not None:
            return packet
        incoming = provide(key, stage, parent)
        if incoming is None:
            return None
        folder = root / f"source/context/{key}/{stage}"
        address = s.dg(s.read_v1(folder / "request.json"))
        data = None
        if stage == "observation":
            bars = incoming[2].copy()
            for field in bars:
                if isinstance(bars[field].iloc[0], pd.Timestamp):
                    bars[field] = bars[field].map(lambda v: v.isoformat())
            data = dict(
                columns=list(bars), rows=bars.to_dict("records"), index_name=bars.index.name
            )
        response = dict(request=address, packet=incoming[0], bars=data)
        s.publish_v1(folder / "response.json", response)
        assert receive(key, stage, parent) is None
        s.publish_v1(
            root / f"witness/context/{key}/{stage}.json",
            dict(request=address, response=s.dg(response)),
        )
        return receive(key, stage, parent)

    t.run_roles = replace(t.run_roles, context_source=feed)
    assert t.step()["status"] == "WAIT_REVIEW"
    t.clock.now += 58000
    assert t.step()["status"] == "REVIEWED_CANDIDATE"
    proof = next(root.glob("witness/context/*/observation.json"))
    proof.unlink()
    with pytest.raises(ValueError, match="CONTEXT_LOST"):
        t.step()


def test_original_before_development(inbox, monkeypatch):
    t = inbox
    c = t.a.day.c
    t.clock.now = source.NOW + 1
    root = t.root.parent / "preselected"
    plan = deepcopy(t.a.plan)
    plan["first_open_ns"] += 4 * s.DAY
    key = str(plan["first_open_ns"])
    for k in ("native", "instrument"):
        del plan["days"][0][k]
    grid = dict(
        first_close="2030-01-01T00:01:00Z",
        search_at="2030-01-01T07:00:00Z",
        second_close="2030-01-01T08:01:00Z",
        extra_fast=7,
        tolerance=0.01,
    )

    def forbidden(*a):
        pytest.fail("No new acquisition for an original")

    monkeypatch.setattr(m, "_capture", forbidden)

    def enroll(directory, digest):
        proposal = s.sealed(dict(origins={key: digest}, series=plan, windows={key: grid}))
        return subject.prepare(
            directory,
            proposal,
            trusted=proposal["sha256"],
            originals={key: c.capture},
            veto=lambda: False,
        )

    with pytest.raises(ValueError, match="SUPPLY_ORIGIN"):
        enroll(root.parent / "wrong", s.dg("different topology"))
    pin = enroll(root, c.scope["topology"])
    manifest = s.read_v1(root / "source/manifest.json")
    assert s.dg(manifest) == pin
    assert manifest["series"]["body"]["days"][0]["native"] == c.scope["native"]
    assert manifest["first"][key]["choice"]["selections"]["LANE_3"] == c.scope["selection"]
    with pytest.raises(ValueError, match="SUPPLY_START"):
        enroll(root, c.scope["topology"])


def test_late_material_cannot_replace_first(provision):
    t = provision
    t.trusted = t.start()
    assert t.advance()["days"][0]["status"] == "WAIT_SIGNAL"
    root = t.folder / "source"
    manifest = s.read_v1(root / "manifest.json")
    (root / "manifest.json").unlink()
    manifest["first"][t.key]["choice"]["native"] = "OTHER-SWAP"
    s.publish_v1(root / "manifest.json", manifest)
    with pytest.raises(ValueError, match="SUPPLY_PIN"):
        t.advance()
    assert len(t.count) == 1


def test_supervised_supply_and_partial_capture(provision, monkeypatch):
    t = provision
    t.trusted = t.start()
    assert t.advance()["days"][0]["status"] == "WAIT_SIGNAL"
    t.clock.now = source.NOW + 1

    def forbidden(*args):
        pytest.fail("No starts")

    monkeypatch.setattr(subject.watch.execution, "_spawn", forbidden)

    def interrupted(root, revision, guard):
        guard()
        t.count.append(root)
        root.mkdir(parents=True)
        raise ValueError("INTERRUPTED_ACQUISITION")

    monkeypatch.setattr(m, "_capture", interrupted)
    first = t.advance()["days"][0]
    assert first["status"] == "FAULT" and len(t.count) == 2, first
    next_day = t.advance()["days"][0]
    assert next_day["status"] == "FAULT" and len(t.count) == 2, next_day


def test_collector_kill(tmp_path, monkeypatch):
    class Child:
        killed = False

        def __enter__(self):
            return self

        def __exit__(self, *args):
            assert self.killed

        def poll(self):
            return None

        def kill(self):
            self.killed = True

        def wait(self):
            assert self.killed

    calls = []

    def guard():
        if calls:
            raise ValueError("STOP_CAPTURE")

    def start(args, **kw):
        calls.append(args)
        return Child()

    monkeypatch.setattr(m.subprocess, "Popen", start)
    with pytest.raises(ValueError, match="STOP_CAPTURE"):
        m._capture(tmp_path.resolve() / "private", "b" * 40, guard)
    assert len(calls) == 1 and "--slot3-demo" not in calls[0]
