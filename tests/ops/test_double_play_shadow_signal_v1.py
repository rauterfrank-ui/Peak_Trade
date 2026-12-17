"""Controlled UTC timelines. No scheduler, network or live session."""

from decimal import Decimal
from types import SimpleNamespace
import pytest

from scripts.ops import prepare_double_play_shadow_signal_v1 as archive
from src.experiments import double_play_shadow_signal_v1 as study
from src.experiments.double_play_shadow_signal_v1 import digest, sealed, NS
from tests.ops import test_double_play_comparison_lock_v1 as prior


@pytest.fixture
def clock(monkeypatch):
    stamps = [0]
    monkeypatch.setattr(study, "time_ns", lambda: stamps[0] * NS)
    monkeypatch.setattr(study.lock, "time_ns", study.time_ns)
    return stamps


def make(clock, slot=1, development=None, *, model="model", late=False):
    offset = 100 if slot == 4 else 0
    pair, r = prior.setup(slot)
    r.update(
        data=digest(slot),
        cutoff_ns=(offset + 6) * NS,
        completed_ns=(offset + 7) * NS,
        registered_ns=(offset + 8) * NS,
        expires_ns=(offset + 99) * NS,
    )
    clock[0] = offset + 10
    o = prior.issue(pair, r)
    if late:
        clock[0] += 2
    prediction = study.predict(
        o,
        trusted_order=o["sha256"],
        target_ns=(offset + 82) * NS,
        expected="0.01",
        model=digest(model),
        development=development,
        trusted_development=development and development["sha256"],
    )
    s = prior.selection(o)
    s.update(
        session=f"shadow-{slot}",
        created_ns=(offset + 11) * NS,
        selected_ns=(offset + 12) * NS,
        start_ns=(offset + 13) * NS,
    )
    clock[0] = offset + 14
    views, load = prior.load(o, prior.bind(o, s), prior.artifacts())
    packet = dict(
        session=s["session"],
        instrument="TEST",
        currency="USD",
        decision=f"turn-{slot}",
        observed=offset + 20,
        funding_deadline=offset + 100,
    )
    case = dict(status="COMMON_EXIT", divergence=None, packet=packet, fill_cutoff=offset + 22)
    forecast = dict(
        packet=study.lock.owner.digest(packet),
        currency="USD",
        training_known_at=offset + 4,
        frozen_at=offset + 20,
        expected_net_quote="-0.4",
        horizon_seconds=60,
        candidate=digest("candidate"),
    )
    market = dict(
        decision=f"turn-{slot}",
        instrument="TEST",
        source=digest("inputs"),
        mark="98",
        book=dict(
            old="-1", target="1", asks=[["99", "1"]], bids=[["97", "2"]], unit="NATIVE_CONTRACTS"
        ),
        mark_ns=(offset + 18) * NS,
        book_ns=(offset + 19) * NS,
        known_ns=(offset + 20) * NS,
        expires_ns=(offset + 21) * NS,
    )
    response = dict(
        active=True,
        answer="STOP",
        key=digest([o["sha256"], s["session"], packet["decision"]]),
        source="guard",
        known=(offset + 19) * NS,
        expires=(offset + 21) * NS,
    )
    event = dict(load=load, case=case, forecast=forecast, market=market, response=response)
    clock[0] = offset + 21
    return o, prediction, sealed(s), event


def record(o, p, s, event):
    return study.record(
        o,
        p,
        s,
        sealed(event),
        anchors=dict(
            order=o["sha256"],
            prediction=p["sha256"],
            selection=s["sha256"],
            observation=digest(event),
            load=event["load"]["sha256"],
        ),
    )


def example(clock, slot=1, development=None):
    o, p, s, event = make(clock, slot, development)
    rec = record(o, p, s, event)
    r = rec["body"]
    end = r["target_ns"]
    x = dict(
        record=rec["sha256"],
        identity=r["identity"],
        decision=r["decision"],
        candidate=digest("candidate"),
        session=r["session"],
        data=r["data"],
        target_ns=end,
        training_allowed=False,
        manifest=digest(["manifest", slot]),
        known_ns=end + NS,
        completed_ns=end + 2 * NS,
        status="PASS",
        incomplete=False,
        typed=True,
        start_ns=end - 60 * NS,
        start_mark="100",
        start_known_ns=end - 59 * NS,
        start_valid_until_ns=end - 58 * NS,
        start_final=True,
        mark_ns=end,
        mark="101",
        final=True,
        valid_until_ns=end + 2 * NS,
    )
    clock[0] = end // NS + 3
    return rec, p, x


def settle(rec, p, x, reference=None):
    return study.settle(
        rec,
        p,
        sealed(x),
        trusted_record=rec["sha256"],
        trusted_prediction=p["sha256"],
        trusted_outcome=digest(x),
        reference=reference,
        trusted_reference=reference and digest(reference),
    )


def test_complete_prospective_cycle(clock):
    dev = settle(*example(clock))
    rec, p, x = example(clock, 4, dev)
    assert p["body"]["development"] == dev["sha256"]
    assert rec["body"]["choices"] == {"baseline": "TURN", "candidate": "CLOSE"}
    assert (
        rec["body"]["decision_reason"] == "NEGATIVE_NET" and rec["body"]["read_net_quote"] == "-0.4"
    )
    assert rec["body"]["committed_ns"] < x["start_ns"] < x["target_ns"]
    result = settle(rec, p, x)["body"]
    assert result["role"] == "INDEPENDENT" and result["learning_path"] == "A"
    assert result["step18"]["changed"] and result["step18"]["feasibility"]
    assert result["step18"]["feasibility"]["arms"] == {
        "baseline": {"sufficient": False, "quantity": "2"},
        "candidate": {"sufficient": True, "quantity": "1"},
    }
    assert float(result["step18"]["observed"]) == pytest.approx(0.009950330853168092)
    assert Decimal(result["step18"]["delta"]) == Decimal(result["step18"]["observed"]) - Decimal(
        "0.01"
    )
    assert result["step19"]["quality"] == "UNRESOLVED"
    assert result["paper_profit"] is None and not result["training_allowed"]
    with pytest.raises(ValueError, match="PRIOR"):
        make(clock, 4, sealed(result))


def test_no_prior_and_no_changed_model(clock):
    with pytest.raises(ValueError, match="DEVELOPMENT"):
        make(clock, 4)
    dev = settle(*example(clock))
    with pytest.raises(ValueError, match="PRIOR"):
        make(clock, 4, dev, model="refit")
    with pytest.raises(ValueError, match="PREDICTION"):
        record(*make(clock, 4, dev, late=True))


@pytest.mark.parametrize(
    "key,bad",
    [
        ("session", "wrong"),
        ("decision", "next"),
        ("candidate", digest("MA")),
        ("data", digest("past")),
        ("incomplete", True),
        ("typed", False),
        ("final", False),
        ("mark", "0"),
        ("mark", "NaN"),
        ("known_ns", 82 * NS - 1),
        ("mark_ns", 82 * NS + 1),
        ("target_ns", 83 * NS),
        ("valid_until_ns", 82 * NS),
        ("start_mark", "-1"),
        ("start_final", False),
        ("start_ns", 20 * NS),
        ("start_known_ns", 25 * NS),
        ("completed_ns", 90 * NS),
        ("training_allowed", True),
        ("record", digest("another")),
    ],
)
def test_bad_outcome(clock, key, bad):
    r, p, x = example(clock)
    with pytest.raises(ValueError):
        settle(r, p, dict(x, **{key: bad}))


@pytest.mark.parametrize("key", ["arms", "question", "metric", "unit", "family", "compatibility"])
def test_swapped_identity(clock, key):
    r, p, x = example(clock)
    x["identity"] = dict(x["identity"], **{key: "MA"})
    with pytest.raises(ValueError, match="OUTCOME"):
        settle(r, p, x)


@pytest.mark.parametrize(
    "field,bad",
    [
        ("mark_ns", 21 * NS),
        ("book_ns", 10 * NS),
        ("expires_ns", 20 * NS),
        ("mark", "0"),
        ("known_ns", 22 * NS),
        ("instrument", "other"),
        ("book", 1),
    ],
)
def test_bad_market(clock, field, bad):
    o, p, s, event = make(clock)
    event["market"][field] = bad
    with pytest.raises(ValueError, match="MARKET"):
        record(o, p, s, event)


@pytest.mark.parametrize(
    "field,bad",
    [
        ("candidate", digest("MA")),
        ("horizon_seconds", 30),
        ("training_known_at", 19),
        ("frozen_at", 21.5),
        ("currency", "USDT"),
    ],
)
def test_wrong_decision_value(clock, field, bad):
    o, p, s, event = make(clock)
    event["forecast"][field] = bad
    with pytest.raises(ValueError):
        record(o, p, s, event)


@pytest.mark.parametrize(
    "value,reason,changed",
    [(None, "NO_FORECAST", None), ("0", "ZERO_NET", True), ("0.00000001", "POSITIVE_NET", False)],
)
def test_decision_reasons(clock, value, reason, changed):
    o, p, s, event = make(clock)
    if value is None:
        event["forecast"] = None
    else:
        event["forecast"]["expected_net_quote"] = value
    row = record(o, p, s, event)["body"]
    assert row["decision_reason"] == reason and row["changed"] is changed


def test_no_late_commit_or_hidden_label(clock):
    o, p, s, event = make(clock)
    with pytest.raises(ValueError, match="EVENT"):
        record(o, p, s, dict(event, outcome="win"))
    clock[0] = 22
    with pytest.raises(ValueError, match="WINDOW"):
        record(o, p, s, event)


def test_abort_is_not_a_measurement(clock):
    rec, p, x = example(clock)
    x.update(status="ABORT", incomplete=True, reason="DATA_GAP", mark=None)
    d = settle(rec, p, x)
    assert d["body"]["status"] == "ABORTED"
    assert d["body"]["step18"] is d["body"]["step19"] is None
    with pytest.raises(ValueError, match="PRIOR"):
        make(clock, 4, d)


@pytest.mark.parametrize("danger,quality", [(True, "JUSTIFIED_STOP"), (False, "FALSE_ALARM")])
def test_independent_reference(clock, danger, quality):
    r, p, x = example(clock)
    ref = dict(
        key=r["body"]["key"],
        known=19 * NS,
        expires=20 * NS,
        source="independent",
        independent=True,
        danger=danger,
    )
    assert settle(r, p, x, ref)["body"]["step19"]["quality"] == quality
    with pytest.raises(ValueError):
        settle(r, p, x, dict(ref, source="guard"))
    with pytest.raises(ValueError):
        settle(r, p, x, dict(ref, known=21 * NS))


def test_verified_session_link(clock, tmp_path, monkeypatch):
    r, p, x = example(clock)
    root = tmp_path.resolve() / x["session"]
    root.mkdir()
    manifest = root / "evidence_manifest.sha256"
    manifest.write_bytes(b"fixture")
    x["manifest"] = archive.sha256(manifest.read_bytes()).hexdigest()
    d = dict(
        session_id=x["session"],
        lane_id="LANE_1",
        decision_event_ref=x["decision"],
        venue_instrument_id="TEST",
        decision_event_time_utc="1970-01-01T00:00:20Z",
        decision_input_digest=digest("inputs"),
        shadow_manifest_sha256=x["manifest"],
    )
    check = SimpleNamespace(
        verified=True,
        verdict="PASS",
        incomplete=False,
        typed_ddo_requirement_met=True,
        selected_shadow_decision=d,
    )
    monkeypatch.setattr(archive, "shadow_evidence", lambda folder, slot: folder)
    monkeypatch.setattr(archive, "verify_wallclock_evidence_bundle_v1", lambda **kw: check)

    def run():
        return archive.verified_return(
            root,
            r,
            p,
            sealed(x),
            trusted_record=r["sha256"],
            trusted_prediction=p["sha256"],
            trusted_outcome=digest(x),
        )

    assert run() == settle(r, p, x)
    d["decision_event_ref"] = "other"
    with pytest.raises(ValueError, match="DDO"):
        run()
    manifest.write_bytes(b"other")
    with pytest.raises(ValueError, match="MANIFEST"):
        run()


def test_same_series_or_manifest_is_not_new(clock):
    dev = settle(*example(clock))
    r, p, x = example(clock, 4, dev)
    x["manifest"] = dev["body"]["manifest"]
    with pytest.raises(ValueError, match="OUTCOME"):
        settle(r, p, x)
    assert study.series("scheduled-777-s1") == study.series("scheduled-777-s4")
    assert study.series("scheduled-777-s1") != study.series("scheduled-778-s4")


def test_unknown_danger_stays_open_even_on_equivalent_choices(clock):
    o, p, s, event = make(clock)
    event.update(response=None)
    event["market"]["book"] = None
    event["forecast"]["expected_net_quote"] = "1"
    r = record(o, p, s, event)
    _, _, x = example(clock)
    x.update(record=r["sha256"])
    result = settle(r, p, x)["body"]
    assert result["step19"]["quality"] == "UNRESOLVED"
    assert result["step18"]["changed"] is False
    assert result["step18"]["feasibility"] is None


def test_prestart_rejection_is_not_a_measurement(tmp_path):
    root = tmp_path.resolve() / "scheduled-77-s1"
    (root / "LANE_1").mkdir(parents=True)
    (root / "LANE_1/slot.json").write_bytes(
        study.lock.encode(
            dict(
                session_id=root.name,
                lane="LANE_1",
                surface="SHADOW",
                authority="NONE",
                native_instrument_id="TEST",
            )
        )
    )
    assert archive.inspect(root, [])["status"] == "MISSING_BUNDLE"
    folder = root / "Steuerung" / root.name
    folder.mkdir(parents=True)
    (folder / "abbruch-test.json").write_bytes(
        study.lock.encode(dict(sitzung=root.name, grund="FUNDING"))
    )
    a = archive.inspect(root, ["TEST"])
    assert a["status"] == "PRESTART_ABORT" and a["instrument_in_group"] and a["measurement"] is None


@pytest.mark.parametrize(
    "bad",
    [
        dict(asks=[["97", "2"]]),
        dict(unit="USD"),
        dict(target="-3"),
        dict(bids=[["96", "1"], ["97", "2"]]),
        dict(asks=[["99", "0"]]),
    ],
)
def test_bad_shadow_depth(clock, bad):
    o, p, s, event = make(clock)
    event["market"]["book"].update(bad)
    with pytest.raises(ValueError):
        record(o, p, s, event)


def test_sell_depth_uses_bids_and_unknown_choice_is_not_a_zero():
    book = dict(
        old="2",
        target="-1",
        bids=[["99", "1"], ["98", "2"]],
        asks=[["101", "1"]],
        unit="NATIVE_CONTRACTS",
    )
    check = study.depth(book, dict(baseline="TURN", candidate=None))
    assert check["side"] == "bids" and check["arms"]["baseline"] == dict(
        quantity="3", sufficient=True
    )
    assert check["arms"]["candidate"] == dict(quantity=None, sufficient=None)
