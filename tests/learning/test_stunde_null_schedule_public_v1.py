"""Private copies, synthetic N5 and public HTTP/WS inputs, separate custody readback."""

from dataclasses import replace
import json
import shutil
import pytest

from scripts.ops import offline_schedule_public_v1 as handoff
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

s = handoff.s
pytestmark = pytest.mark.usefixtures("n1_path_reservation")


@pytest.fixture
def study(inbox):
    t = inbox
    t.book()
    t.clock.now = source.NOW + 1
    t.pins = {}
    t.provided = 0
    t.raw = t.a.day.c
    t.target = t.base / f"inputs/{t.run.id}"
    t.inputs = t.public / f"inputs/{t.run.id}"
    t.jobs = t.db.root / f"s4-roles/{t.run.id}"

    def provide(base, run, key):
        assert base == t.public and run == t.run
        t.provided += 1
        gen = json.loads((t.raw.capture.parent / "generation.json").read_bytes())
        dest = t.inputs / gen["folder"]
        shutil.copytree(t.raw.capture, dest)
        item = dict(
            instId=t.raw.scope["native"],
            instType="SWAP",
            ctType="linear",
            uly=t.raw.scope["native"].removesuffix("-SWAP"),
        )
        (dest / f"universe-acquisition-{gen['round']}.json").write_text(
            json.dumps(dict(instruments_payload=dict(data=[item])))
        )
        pub = handoff.owner.load_completed_selection_publication_v1(dest / "topology")
        gen["selections"] = {k: v for k, v in pub["selection_digests"].items() if k != "LANE_3"}
        return dict(request=key, attempt=run.attempt, generation=gen)

    t.handler = handoff.PublicHandoff(t.box, lambda key, stage: t.pins.get((key, stage)), provide)

    def poll():
        packet = t.packet()
        result = t.handler.poll(packet, trusted=packet["sha256"], copy_pin=t.pin)
        t.key = result["intake"]["signals"][0]["request"]
        t.outbox = t.public / "s4-public" / t.key
        return result["days"][0]

    def confirm(stage):
        item = s.read_v1(t.outbox / (stage + ".json"))
        t.pins[(t.key, stage)] = s.dg(item)
        return item

    t.arrive, t.confirm = poll, confirm
    return t


def mandate(t):
    assert t.arrive()["pending"] == ["mandate"]
    assert t.provided == 0 and not (t.public_db.root / "active-slots.json").exists()
    t.confirm("mandate")


def choose(t):
    mandate(t)
    assert t.arrive()["pending"] == ["plan"]
    assert not (t.public / "slot3-public-v1").exists()
    item = t.confirm("plan")
    t.clock.now = source.NOW + 1.05
    return item


def observe(t):
    choice = choose(t)
    assert t.arrive()["pending"] == ["observation"]
    t.clock.now = source.NOW + 4
    assert t.arrive()["pending"] == ["receipt"]
    assert not t.target.exists() and not t.jobs.exists()
    return choice


def test_chain(study):
    t = study
    choice = observe(t)
    evidence = t.confirm("receipt")
    result = t.arrive()
    assert result["status"] == "WAIT_ROLES" and sorted(result["pending"]) == [1, 2, 4, 5]
    assert t.provided == t.clock.closed == 1
    link = s.read_v1(t.folder / "public.json")
    assert link["receipt"] == evidence["receipt"] and link["request"] == t.key
    gen = choice["plan"]["body"]["generation"]
    assert gen == json.loads((t.target / "generation.json").read_bytes())
    assert gen["selections"]["LANE_3"] == link["selection"]
    assert t.db.plan(t.run)["state"] == "NOT_REQUESTED"
    assert t.public_db.plan(t.run)["requested"] == [1, 2, 3, 4, 5]
    assert not list(t.jobs.glob("observe-*.json"))
    for slot in (1, 2, 4, 5):
        row = s.read_v1(t.jobs / f"prepare-{slot}.json")
        assert row["config"]["native_instrument_id"] == t.raw.scope["native"]
        assert row["session"] == t.run.session(slot)
        assert t.db.job(t.run, slot)["state"] == "PREPARING"
    frozen = {p: p.read_bytes() for p in t.jobs.glob("*.json")}
    t.handler = replace(t.handler)
    t.clock.now += 1
    assert t.arrive() == result and all(p.read_bytes() == raw for p, raw in frozen.items())
    assert t.provided == t.clock.closed == 1


@pytest.mark.parametrize("stage", ["mandate", "plan", "receipt"])
def test_foreign_pins(study, stage):
    t = study
    if stage == "mandate":
        t.arrive()
    elif stage == "plan":
        choose(t)
    else:
        observe(t)
    t.pins[t.key, stage] = s.dg("another case")
    with pytest.raises(ValueError, match="PUBLIC_PIN"):
        t.arrive()
    assert not t.jobs.exists() and not t.target.exists()


def test_no_generation_no_observation(study):
    t = study
    mandate(t)
    t.handler = replace(t.handler, provide=lambda *_: None)
    assert t.arrive()["pending"] == ["generation"]
    assert t.public_db.plan(t.run)["state"] == "QUEUED"
    assert not t.target.exists() and not t.jobs.exists() and t.clock.closed == 0


def test_actual_publication_required(study):
    t = study
    mandate(t)
    supply = t.handler.provide

    def wrong(base, run, key):
        entry = supply(base, run, key)
        gen = entry["generation"]
        gen["selections"]["LANE_3"] = gen["selections"]["LANE_1"]
        return entry

    t.handler = replace(t.handler, provide=wrong)
    with pytest.raises(ValueError, match="PUBLIC_SELECTIONS"):
        t.arrive()
    assert not t.target.exists() and t.clock.closed == 0


def test_rank_rotation_preserves_first_choice(study):
    t = study
    choice = observe(t)
    t.confirm("receipt")
    gen = choice["plan"]["body"]["generation"]
    pointer = t.inputs / "generation.json"
    changed = dict(gen, folder="capture-" + "a" * 32, ranking=s.dg("other ranking"))
    pointer.write_text(json.dumps(changed))
    assert t.arrive()["status"] == "WAIT_ROLES"
    assert json.loads((t.target / "generation.json").read_bytes()) == gen
    assert json.loads(pointer.read_bytes()) == changed
    assert t.clock.closed == t.provided == 1


def test_rotation_before_observation_cannot_redirect(study):
    t = study
    choice = choose(t)
    gen = choice["plan"]["body"]["generation"]
    (t.inputs / "generation.json").write_text(json.dumps(dict(gen, ranking=s.dg("other"))))
    with pytest.raises(ValueError, match="PUBLIC_ROTATION"):
        t.arrive()
    assert t.clock.closed == 0 and t.provided == 1


@pytest.mark.parametrize(
    "reason", ["source", "target", "receipt", "slot", "pause", "lost", "clock", "kill"]
)
def test_stops_before_transfer(study, reason, monkeypatch):
    t = study
    choice = observe(t)
    t.confirm("receipt")
    gen = choice["plan"]["body"]["generation"]
    if reason == "source":
        (t.inputs / gen["folder"] / "features.json").write_bytes(b"changed")
    elif reason == "target":
        path = t.target / gen["folder"]
        path.mkdir(parents=True)
        (path / "features.json").write_bytes(b"foreign")
    elif reason == "receipt":
        question = handoff.public._paths(t.public, t.run)[2]
        question.write_bytes(b"{}")
    elif reason == "slot":
        (t.public_db.root / "active-slots.json").write_text("{}")
    elif reason == "pause":
        (t.other / "PAUSE").touch()
    elif reason == "lost":
        del t.pins[t.key, "plan"]
    elif reason == "clock":
        t.clock.now = t.run.created + s.journal.RECEIVER_MAX_AGE_S
    else:
        monkeypatch.setattr(handoff.intake.host, "kill_switch_should_block_trading", lambda: True)
    with pytest.raises(
        ValueError,
        match="PUBLIC_CHOICE|PUBLIC_COPY_BYTES|PUBLIC_BINDING|PUBLIC_MANDATE|VETO|PUBLIC_PIN_LOST|PUBLIC_EXPIRED",
    ):
        t.arrive()
    assert not t.jobs.exists() and not (t.target / "generation.json").exists()


def test_preexisting_observation_is_not_approval(study):
    t = study
    choose(t)
    t.raw.clock.now = source.NOW + 1.05
    handoff.public_observation.collect(t.public, t.run)
    with pytest.raises(ValueError, match="ALREADY_STARTED"):
        t.arrive()


def test_interrupted_transfer_recovers_same_bytes(study, monkeypatch):
    t = study
    observe(t)
    t.confirm("receipt")

    def crash(folder):
        raise RuntimeError("interrupted")

    with monkeypatch.context() as m:
        m.setattr(handoff, "fsync_tree_v1", crash)
        with pytest.raises(RuntimeError, match="interrupted"):
            t.arrive()
    assert not (t.target / "generation.json").exists() and not t.jobs.exists()
    assert t.arrive()["status"] == "WAIT_ROLES"
    assert t.clock.closed == t.provided == 1


def test_stops_during_independent_confirmation(study):
    t = study
    observe(t)
    t.confirm("receipt")

    def stop(key, stage):
        if stage == "receipt":
            t.a.day.stop = True
        return t.pins[key, stage]

    t.handler = replace(t.handler, read_pin=stop)
    with pytest.raises(ValueError, match="VETO"):
        t.arrive()
    assert not t.target.exists()


@pytest.mark.parametrize("reason", ["request", "attempt", "boolean"])
def test_foreign_publication(study, reason):
    t = study
    mandate(t)
    record = t.handler.provide(t.public, t.run, t.key)
    if reason == "request":
        record["request"] = s.dg("other")
    else:
        record["attempt"] = True if reason == "boolean" else t.run.attempt + 1
    s.publish_v1(t.outbox / "publication.json", record)
    t.handler = handoff.PublicHandoff(t.box, t.handler.read_pin)
    with pytest.raises(ValueError, match="PUBLIC_INPUT"):
        t.arrive()
    assert not t.target.exists() and t.clock.closed == 0


def test_external_generation_and_automatic_wake(study):
    t = study
    mandate(t)
    supply = t.handler.provide
    t.handler = handoff.PublicHandoff(t.box, t.handler.read_pin)
    steps = iter(["generation", "plan", "observation", "receipt"])

    class Event:
        def clear(self):
            pass

        def wait(self, seconds):
            assert 0 < seconds <= 60
            with handoff.intake.exclusive_v1(t.base / "s4-worker.lock"):
                step = next(steps)
                if step == "generation":
                    s.publish_v1(t.outbox / "publication.json", supply(t.public, t.run, t.key))
                elif step == "observation":
                    t.clock.now = source.NOW + 4
                else:
                    t.confirm(step)
                t.clock.now += 0.01
            return True

    packet = t.packet()
    state = t.handler.drive(packet, trusted=packet["sha256"], copy_pin=t.pin, event=Event())
    assert state["days"][0]["status"] == "WAIT_ROLES" and t.clock.closed == 1
    assert next(steps, None) is None


def test_no_ack_consumed_by_public_stage(study):
    t = study
    observe(t)
    t.confirm("receipt")
    t.arrive()
    (t.jobs / "confirmed-prepare-1.json").write_text("{}")
    with pytest.raises(ValueError, match="PUBLIC_ALREADY_ADVANCED"):
        t.arrive()
    assert not list(t.jobs.glob("observe-*.json"))


def test_blocked_mode(study, monkeypatch):
    t = study
    monkeypatch.setenv("PEAK_TRADE_PAPER_ONLY", "1")
    with pytest.raises(ValueError, match="PUBLIC_DISABLED"):
        t.arrive()
    assert not t.jobs.exists() and t.provided == 0
