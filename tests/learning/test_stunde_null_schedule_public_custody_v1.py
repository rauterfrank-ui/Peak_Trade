"""Automatic decisions from independent originals, with no per-stage approval fixture."""

from dataclasses import replace
import pytest

from scripts.ops.offline_schedule_public_custody_v1 import PublicCustody, handoff, signals, s
from tests.learning.test_stunde_null_schedule_public_v1 import (
    five as five,
    approved as approved,
    case as case,
    env as env,
    day as day,
    n1_path_reservation as n1_path_reservation,
    series as series,
    inbox as inbox,
    study as study,
    source,
)

pytestmark = pytest.mark.usefixtures("n1_path_reservation")


@pytest.fixture
def custody(inbox, monkeypatch):
    initialize = signals.SignalIntake.initialize

    def provision(box, packet, *, trusted):
        pin = initialize(box, packet, trusted=trusted)
        inbox.vault = inbox.root.parent / "witness"
        inbox.witness = PublicCustody.initialize(
            box, inbox.vault, packet, trusted=trusted, copy_pin=pin, slots=[1, 2, 3, 4, 5]
        )
        return pin

    monkeypatch.setattr(signals.SignalIntake, "initialize", provision)


@pytest.fixture
def auto(custody, study):
    t = study
    t.handler = replace(t.handler, read_pin=t.witness)
    return t


def test_autonomous_drive(auto):
    t = auto
    steps = iter([1.05, 4])

    class Time:
        def clear(self):
            pass

        def wait(self, seconds):
            assert 0 < seconds <= 60
            t.clock.now = source.NOW + next(steps)
            return True

    packet = t.packet()
    state = t.handler.drive(packet, trusted=packet["sha256"], copy_pin=t.pin, event=Time())
    assert state["days"][0]["status"] == "WAIT_ROLES" and not t.pins
    assert t.provided == t.clock.closed == 1
    key = state["days"][0]["term"]
    assert key == t.term
    request = state["intake"]["signals"][0]["request"]
    for stage in ("mandate", "plan", "receipt"):
        saved = s.read_v1(t.vault / request / (stage + ".json"))
        assert saved["anchor"] == t.witness.anchor and saved["request"] == request
        proof = s.read_v1(t.public / "s4-public" / request / (stage + "-confirmed.json"))
        assert s.dg(saved["body"]) == proof["pin"]
    t.handler = replace(t.handler, read_pin=PublicCustody(t.box, t.vault, t.witness.anchor))
    assert t.arrive()["status"] == "WAIT_ROLES"
    assert t.provided == t.clock.closed == 1 and not t.pins


def test_no_manual_pin_even_when_input_is_late(auto):
    t = auto
    original = t.handler
    t.handler = replace(original, provide=lambda *_: None)
    assert t.arrive()["pending"] == ["generation"]
    assert (t.vault / t.key / "mandate.json").exists()
    assert not (t.vault / t.key / "plan.json").exists()
    t.handler = original
    assert t.arrive()["pending"] == ["registration"]
    assert not t.pins and not t.jobs.exists()


@pytest.mark.parametrize(
    "reason", ["anchor", "copy", "pause", "policy", "missing", "replaced", "redirect"]
)
def test_witness_stops(auto, reason):
    t = auto
    assert t.arrive()["pending"] == ["registration"]
    original = t.vault / t.key / "plan.json"
    if reason == "anchor":
        t.handler = replace(t.handler, read_pin=replace(t.witness, anchor=s.dg("other")))
    elif reason == "pause":
        (t.vault / "PAUSE").touch()
    elif reason == "missing":
        original.unlink()
    elif reason == "redirect":
        t.handler = replace(t.handler, read_pin=replace(t.witness, root=t.public))
    elif reason == "replaced":
        original.unlink()
        s.publish_v1(original, dict(body={}, anchor=t.witness.anchor, stage="plan", request=t.key))
    elif reason == "copy":
        p = t.root / "copy.json"
        body = s.read_v1(p)
        p.unlink()
        s.publish_v1(p, dict(body, series=s.dg("other")))
    else:
        p = t.vault / "policy.json"
        body = s.read_v1(p)
        p.unlink()
        s.publish_v1(p, dict(body, slots=[1]))
    t.clock.now = source.NOW + 1.05
    errors = dict(
        anchor="CUSTODY_POLICY",
        pause="CUSTODY_VETO",
        missing="CUSTODY_LOST",
        redirect="CUSTODY_PATH",
        replaced="CUSTODY_CHANGED",
        copy="COPY_PIN",
        policy="CUSTODY_POLICY",
    )
    with pytest.raises(ValueError, match=errors[reason]):
        t.arrive()
    assert not t.jobs.exists() and not t.target.exists() and t.clock.closed == 0


@pytest.mark.parametrize("stage", ["mandate", "plan", "receipt"])
def test_no_echo_of_producer(auto, stage):
    t = auto

    def challenge(key, name):
        if name == stage:
            path = t.public / "s4-public" / key / (name + ".json")
            body = s.read_v1(path)
            if name == "mandate":
                body["attempt"] += 1
            if name == "plan":
                body["files"]["features.json"] = s.dg("different")
            if name == "receipt":
                body["receipt"] = s.dg("other")
            path.unlink()
            s.publish_v1(path, body)
        return t.witness(key, name)

    t.handler = replace(t.handler, read_pin=challenge)
    with pytest.raises(ValueError, match="CUSTODY_MISMATCH"):
        if stage == "receipt":
            assert t.arrive()["pending"] == ["registration"]
            t.clock.now = source.NOW + 1.05
            assert t.arrive()["pending"] == ["observation"]
            t.clock.now = source.NOW + 4
        t.arrive()
    assert not t.jobs.exists() and not t.target.exists()
    assert not list(t.vault.glob("*/" + stage + ".json"))


@pytest.mark.parametrize("reason", ["late", "four", "overlap", "copy"])
def test_no_implicit_mandate(inbox, reason):
    t = inbox
    t.create()
    packet = t.packet()
    root = t.root if reason == "overlap" else t.root.parent / "witness"
    slots = [1, 2, 4, 5] if reason == "four" else [1, 2, 3, 4, 5]
    if reason == "late":
        t.clock.now = source.NOW
    with pytest.raises(ValueError, match="CUSTODY_"):
        PublicCustody.initialize(
            t.box,
            root,
            packet,
            trusted=packet["sha256"],
            copy_pin=s.dg("wrong") if reason == "copy" else t.pin,
            slots=slots,
        )
    assert not (root / "policy.json").exists()


def test_incoming_publication_restart_and_rotation(auto):
    import json

    t = auto
    supply = t.handler.provide
    t.handler = handoff.PublicHandoff(t.box, t.witness)
    assert t.arrive()["pending"] == ["generation"]
    s.publish_v1(t.outbox / "publication.json", supply(t.public, t.run, t.key))
    assert t.arrive()["pending"] == ["registration"]
    t.clock.now = source.NOW + 1.05
    assert t.arrive()["pending"] == ["observation"]
    t.clock.now = source.NOW + 4
    assert t.arrive()["status"] == "WAIT_ROLES"
    pointer = t.inputs / "generation.json"
    frozen = json.loads(pointer.read_bytes())
    pointer.write_text(json.dumps(dict(frozen, ranking=s.dg("rotation"))))
    before = {p.name: p.read_bytes() for p in (t.vault / t.key).glob("*.json")}
    t.handler = handoff.PublicHandoff(t.box, PublicCustody(t.box, t.vault, t.witness.anchor))
    assert t.arrive()["status"] == "WAIT_ROLES"
    assert not t.pins and t.clock.closed == 1 and t.provided == 1
    assert json.loads((t.target / "generation.json").read_bytes()) == frozen
    assert before == {p.name: p.read_bytes() for p in (t.vault / t.key).glob("*.json")}
    (t.vault / t.key / "receipt.json").unlink()
    with pytest.raises(ValueError, match="CUSTODY_LOST"):
        t.arrive()
    assert not list(t.jobs.glob("observe-*.json"))


def test_separate_calendar_must_still_agree(auto):
    t = auto

    def changed(key, name):
        t.a.entries[t.a.opening]["baseline"] = s.dg("another calendar")
        return t.witness(key, name)

    t.handler = replace(t.handler, read_pin=changed)
    with pytest.raises(ValueError, match="^STUNDE_NULL_CALENDAR$"):
        t.arrive()
    assert not t.jobs.exists() and not list(t.vault.glob("*/mandate.json"))
