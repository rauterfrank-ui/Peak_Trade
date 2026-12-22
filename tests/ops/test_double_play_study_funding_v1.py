"""Offline cross-checks from the actual Slot 5 writer to the independent study reader."""

from dataclasses import replace
from hashlib import sha256
import json
from io import BytesIO
from types import SimpleNamespace

import pytest

from src.experiments import double_play_study_sources_v1 as sources
from src.experiments import double_play_study_paper_v1 as paper
from tests.ops import test_slot5_funding_ws_v1 as owner
from tests.ops.test_slot5_funding_ws_v1 import (  # noqa: F401
    approved,
    env,
    job,
    local,
    matching_contract_grid,
    queued_job,
)

pytestmark = pytest.mark.usefixtures("n1_path_reservation", "matching_contract_grid")


def prepare(case, patch, websocket):
    # Synthetic offline writer fixture with the complete receipt schema required
    # by the study. No change to the production source-kind check.
    observations = owner.markets._observations

    def packets(*args, **kwargs):
        receipts, policy, now = observations(*args, **kwargs)
        # The study additionally requires the last trade reported by the ticker.
        receipts = dict(receipts, ticker=owner.change(receipts["ticker"], last="0.03411"))
        return (
            {k: replace(v, data_safety_source_kind="real") for k, v in receipts.items()},
            policy,
            now,
        )

    patch.setattr(owner.markets, "_observations", packets)
    owner.test_current_funding_cannot_authorize_scenario_entry(case, patch, websocket)
    root = case.root
    profile = owner.read(root / "paper-profile.json")
    return root, profile["slot5_initial_funding_v1"]


def read(root, cid="0"):
    ref = sources.reference(root.parent, root.name, cid)
    return ref, sources.capture(root.parent, ref)


@pytest.mark.parametrize("websocket", [True, False], ids=["websocket", "prepared-get"])
def test_study_reads_exact_opening_funding(local, monkeypatch, websocket):  # noqa: F811
    root, proof = prepare(local, monkeypatch, websocket)
    ref, snap = read(root)
    assert snap["hashes"]["funding"] == proof["funding_sha256"]
    result = owner.read(root / "initial-result.json")
    paper._check_choice(result, snap)
    with pytest.raises(ValueError, match="FUNDING_OPENING"):
        paper._check_choice(dict(result, slot5_initial_funding_digest="f" * 64), snap)
    with pytest.raises(ValueError, match="FUNDING_SELECTION"):
        paper._check_choice(dict(result, observed_unix=proof["observed_unix"] + 1), snap)
    with pytest.raises(ValueError, match="FUNDING_SELECTION"):
        paper._check_choice(dict(result, source_hashes={"funding": "f" * 64}), snap)
    with pytest.raises(ValueError, match="BLOCKED"):
        paper._check_choice(dict(result, status="BLOCKED"), snap)
    received = root.with_name(root.name + "-inputs")
    chosen = received if websocket else local.packet
    body = (chosen / "funding.json").read_bytes()
    assert snap["raw"]["funding"] == json.loads(body)["data"]
    assert sha256(body).hexdigest() == proof["funding_sha256"]
    assert (proof["current"]["body_sha256"] == proof["funding_sha256"]) == websocket
    if websocket:
        assert snap["known_ns"] >= paper.ns(proof["current"]["known_at"])
    market = SimpleNamespace(
        native_contract=sources.metadata(snap["spec"]),
        source_hashes=dict(snap["hashes"], funding=proof["funding_sha256"]),
        mark=snap["raw"]["mark"][0]["markPx"],
    )
    observer = SimpleNamespace(
        end=4102444800, session=root.name, directory=SimpleNamespace(receiver=root.parent)
    )
    paper.PaperSession._market(observer, "0", market)
    assert observer.last == (ref, snap)
    expected = b"".join(bytes.fromhex(snap["hashes"][key]) for key in sources.routes(ref))
    assert sources._originals(root.parent, root.name, [ref]).digest() == sha256(expected).digest()
    (chosen / "funding.json").write_bytes(body + b" ")
    with pytest.raises(ValueError, match="ORIGINAL_"):
        sources.capture(root.parent, ref)
    with pytest.raises(ValueError, match="ORIGINAL_"):
        sources._originals(root.parent, root.name, [ref])


def test_selected_poll_round_trip(local, monkeypatch):  # noqa: F811
    root, _ = prepare(local, monkeypatch, False)
    reader = owner.Slot5FundingReader(root.name, local.slot)
    for cid, age in [("1" * 32, 0.2), ("2" * 32, 1.2)]:
        packet = owner.snapshot(local, label=cid, age=age)
        with owner.retain_public_paper_sources_v1(root / "public" / cid) as keep:
            for name, response in packet[0].items():
                keep(name, response, packet[1][name])
        market = owner.bind(local, reader, packet)
    assert market.funding_selection is not None
    wire = []
    sender = SimpleNamespace(send=lambda *args: wire.append(args))
    owner.paper._PaperReceiptChannel.market(sender, cid, market)
    ((method, capture, spec, hashes, mark, proof),) = wire
    assert (method, capture) == ("market", cid)
    assert proof["funding_selection"] == market.funding_selection.evidence()
    observer = SimpleNamespace(
        end=4102444800, session=root.name, directory=SimpleNamespace(receiver=root.parent)
    )
    paper.PaperSession._market(observer, cid, market)
    ref, snap = observer.last
    # Serialize through the actual receiver as in the isolated child. No external socket.
    messages = [("begin", str(root), snap["revision"], snap["spec"]["symbol"]), *wire, ("finish",)]

    class Channel(BytesIO):
        def makefile(self, mode):
            return self

        def sendall(self, reply):
            assert reply == b"+"
            self.responses += 1

    parent = Channel(b"".join(json.dumps(message).encode() + b"\n" for message in messages))
    parent.responses = 0
    observer.failure = None
    observer.last = None
    observer.done = False
    observer.begin = lambda *args: None
    observer.market = lambda *args: paper.PaperSession._market(observer, *args)
    observer.finish = lambda: None
    paper.PaperSession._receive(observer, root, parent, 10)
    assert parent.responses == 3 and observer.last == (ref, snap)
    assert ref["funding"] == proof
    assert sources.capture(root.parent, ref) == snap
    assert snap["hashes"]["funding"] == hashes["funding"]
    assert snap["hashes"]["funding"] != read(root, cid)[1]["hashes"]["funding"]
    assert snap["raw"]["funding"] == [market.funding_selection.selected.row]
    raw = sources._originals(root.parent, root.name, [ref])
    assert (
        raw.digest()
        == sha256(b"".join(bytes.fromhex(snap["hashes"][k]) for k in sources.routes(ref))).digest()
    )
    paper._check_choice(dict(source_hashes=hashes, **market.funding_evidence()), snap)
    with pytest.raises(ValueError, match="FUNDING_SELECTION"):
        paper._check_choice({}, snap)
    with pytest.raises(ValueError, match="CAPTURE"):
        paper.PaperSession._market(
            observer,
            cid,
            SimpleNamespace(
                native_contract=market.native_contract, source_hashes=hashes, mark=mark
            ),
        )
    for key in [
        "scheduled-404-s5:" + "1" * 32 + ":funding",
        root.name + ":../bad:funding",
        root.name + ":" + cid + ":funding",
    ]:
        wrong = json.loads(json.dumps(ref))
        wrong["funding"]["funding_selection"]["selected"]["request_id"] = key
        with pytest.raises(ValueError, match="ORIGINAL_FUNDING"):
            sources.capture(root.parent, wrong)
    for delta in [-1, 16]:
        wrong = dict(ref, funding=dict(proof, observed_unix=proof["observed_unix"] + delta))
        with pytest.raises(ValueError, match="ORIGINAL_FUNDING"):
            sources.capture(root.parent, wrong)
    previous = root / "public" / ("1" * 32)
    manifest = previous / "receipts.json"
    original = manifest.read_bytes()
    manifest.write_bytes(original + b" ")
    with pytest.raises(ValueError, match="FUNDING_PIN"):
        sources.capture(root.parent, ref)
    manifest.write_bytes(original)
    (previous / "blocked.json").write_text("{}")
    with pytest.raises(ValueError, match="FUNDING_REFERENCE"):
        sources.capture(root.parent, ref)
    (previous / "blocked.json").unlink()
    path = previous / "funding.json"
    path.write_bytes(path.read_bytes() + b" ")
    with pytest.raises(ValueError, match="ORIGINAL_"):
        sources._originals(root.parent, root.name, [ref])


def test_websocket_wrong_identity_and_time(local, monkeypatch):  # noqa: F811
    root, _ = prepare(local, monkeypatch, True)
    folder = root.with_name(root.name + "-inputs")
    records = folder / "receipts.json"
    original = records.read_bytes()
    for field in ("revision", "transition", "selection", "session", "lane", "native", "canonical"):
        m = json.loads(original)
        m["funding"]["scope"][field] = "different"
        records.write_text(json.dumps(m))
        with pytest.raises(ValueError, match="ORIGINAL_FUNDING"):
            read(root)
    for field, value in (
        ("schema", "unknown"),
        ("generation", "0" * 32),
        ("ack", "{}"),
        ("known", 4102444800),
        ("pretrade_decision_id", "wrong"),
    ):
        m = json.loads(original)
        m["funding"][field] = value
        records.write_text(json.dumps(m))
        with pytest.raises(ValueError, match="ORIGINAL_FUNDING"):
            read(root)
    for key in ("acquired_at_utc", "ack", "schema", "known"):
        m = json.loads(original)
        del m["funding"][key]
        records.write_text(json.dumps(m))
        with pytest.raises(ValueError, match="ORIGINAL_FUNDING"):
            read(root)
    records.write_bytes(original)
    read(root)


def test_opening_cannot_drop_or_substitute_the_proof(local, monkeypatch):  # noqa: F811
    root, proof = prepare(local, monkeypatch, False)
    profile = root / "paper-profile.json"
    original = profile.read_bytes()
    for mutation in ("missing", "changed", "foreign", "clock", "pin"):
        p = json.loads(original)
        opening = p["slot5_initial_funding_v1"]
        if mutation == "missing":
            del p["slot5_initial_funding_v1"]
        elif mutation == "changed":
            opening["funding_sha256"] = proof["current"]["body_sha256"]
        elif mutation == "foreign":
            opening["funding_selection"]["session"] = "scheduled-404-s5"
        elif mutation == "clock":
            opening["observed_unix"] += 16
        else:
            del p["ranked_config"]["paper_account_opening"]["slot5_prepared_funding_v1"]
        profile.write_text(json.dumps(p))
        with pytest.raises(ValueError, match="ORIGINAL_FUNDING"):
            read(root)
    profile.write_bytes(original)
    read(root)


@pytest.mark.parametrize("kind", ["HOLD", "END"])
def test_wait_requires_a_positive_market_receipt_on_cold_read(tmp_path, kind):
    from tests.ops import test_double_play_study_control_v1 as fixture

    receiver = tmp_path.resolve()
    session = "scheduled-123-s5"
    refs = []
    events = []
    for at, event in [(415, "HOLD"), (416, "END")]:
        ref = fixture.archive(SimpleNamespace(receiver=receiver), session, at)
        snap = sources.capture(receiver, ref)
        result = dict(status="WAIT", decision_id="WAITED", source_hashes=snap["hashes"])
        fixture.put(paper._path(receiver, ref), result)
        refs.append(ref)
        events.append(dict(kind=event, decision="WAITED", funding=None, at=at))
    ctx = dict(prefix=events, archive=refs, witnesses=[{}, {}])
    first = paper.reconcile(receiver, ctx)
    assert paper.reconcile(receiver, ctx) == first
    path = paper._path(receiver, refs[0 if kind == "HOLD" else 1])
    original = json.loads(path.read_bytes())
    for hashes in (None, {}, dict(original["source_hashes"], funding="f" * 64)):
        changed = dict(original)
        if hashes is None:
            del changed["source_hashes"]
        else:
            changed["source_hashes"] = hashes
        fixture.put(path, changed)
        with pytest.raises(ValueError, match="PAPER5_STUDY_WAIT_SOURCES"):
            paper.reconcile(receiver, ctx)


def test_blocked_or_incomplete_capture_is_never_an_original(tmp_path):
    from tests.ops import test_double_play_study_control_v1 as fixture

    receiver = tmp_path.resolve()
    session = "scheduled-123-s5"
    ref = fixture.archive(SimpleNamespace(receiver=receiver), session, 415)
    folder = receiver / session / "public" / ref["capture"]
    block = folder / "blocked.json"
    block.write_text("{}")
    with pytest.raises(ValueError, match="ORIGINAL_BLOCKED"):
        sources.capture(receiver, ref)
    with pytest.raises(ValueError, match="ORIGINAL_BLOCKED"):
        sources._originals(receiver, session, [ref])
    block.unlink()
    (folder / "receipts.json").write_text("{}")
    with pytest.raises(ValueError, match="ORIGINAL_INCOMPLETE"):
        read(receiver / session, ref["capture"])
