"""Generated archives followed by a separate, ranked Paper decision. No network."""

from copy import deepcopy
from dataclasses import replace

import pytest
from scripts.ops import slot2_paper_preparation_v1, slot5_paper_preparation_v1
from scripts.ops.paper_evidence_v1 import archive, calendar, comparison
from tests.ops import test_paper_archive_v1 as a
from tests.ops import test_paper_evidence_ranked_v1 as ranked
from tests.ops.test_paper_delivery_v1 import schedule


def scenario(tmp_path, monkeypatch, lane, near=False, direction=1, phase="comparison", **options):
    revision, name, profile, tape = ranked_entry(
        tmp_path, monkeypatch, lane, near, direction, phase, **options
    )
    monkeypatch.setattr(a, "START", a.fixture.C1 - 86400)
    folder = tmp_path / "development"
    folder.mkdir(mode=0o700)
    template, keys, refs = a.build(
        folder,
        monkeypatch,
        revision=revision,
        market=tape[0].market,
        side="BUY" if direction == 1 else "SELL",
    )
    output = tmp_path / "pair"
    output.mkdir(mode=0o700)
    plan = template["candidates"][str(lane)][0]["plan"]
    args = output, lane, plan, refs
    anchors = template["keys"]
    pin = archive.develop(*args, anchors=anchors, signatures=a.sign(keys, archive.request(*args)))
    note = comparison.availability(pin, name, a.fixture.C1, a.fixture.C1 + 300)
    return output, note, profile, tape, anchors, keys


def ranked_entry(tmp_path, monkeypatch, lane, near, direction, phase, *, index=0, **options):
    revision = ranked.slot2_paper_v1.inspect_code_provenance_v1(ranked.paper.REPO).git_sha
    name = calendar.calendar(revision, **schedule())[str(lane)][phase][index]
    key = schedule()[phase][index]
    with monkeypatch.context() as patch:
        patch.setattr(a.manual, "BASE", tmp_path)
        patch.setattr(a.scope, "check_run", lambda *_: dict(batch=dict(key=key)))
        patch.setattr(a.time, "time", lambda: ranked.originals.OBSERVED_UNIX)
        journal = a.manual.Journal(tmp_path / "receiver")
        journal.initialize(3600)
        with journal.transaction() as db:
            a.manual._request(db, journal, key, revision, True)
        run = a.manual.checked(calendar.reserved(key, revision), revision)
        module = slot2_paper_preparation_v1 if lane == 2 else slot5_paper_preparation_v1
        method = f"slot{lane}_prepare_deadline"
        deadline = getattr(module, method)

        def bind(target, config, now, **kw):
            if journal.job(run, lane)["state"] == "QUEUED":
                journal.change(
                    run,
                    lane,
                    "QUEUED",
                    "PREPARING",
                    binding=dict(scope=a.manual.host.SCOPE, config=config),
                )
            return deadline(target, config, now, **kw)

        patch.setattr(module, method, bind)
        _, rev, profile, tape = ranked.ranked_inputs(
            tmp_path, monkeypatch, lane, direction, near, name, **options
        )
    assert rev == revision
    return revision, name, profile, tape


def compare(output, note, profile, tape, anchors, keys):
    return comparison.compare(
        output,
        note,
        profile,
        tape,
        anchors=anchors,
        signatures=a.sign(keys, note),
        evidence_signatures=a.sign(
            keys, comparison.evidence(note, profile, tape), ("producer", "reviewer")
        ),
    )


pytestmark = pytest.mark.usefixtures("n1_path_reservation")


@pytest.mark.parametrize("lane", [2, 5])
@pytest.mark.parametrize("direction", [1, -1])
def test_decision(tmp_path, monkeypatch, lane, direction):
    args = scenario(tmp_path, monkeypatch, lane, direction=direction)
    output, note, profile, tape, anchors, keys = args
    snapshot = {p: p.read_bytes() for p in output.iterdir()}
    result = compare(*args)
    assert result["authority"] == "NONE" and result["automatic_followup"] is False
    assert result["index"] == 2
    assert result["contrast"]["first_forecast_change"] == 1
    assert result["contrast"]["first_action_change"]["index"] == 2
    quantity = "71" if direction == 1 else "75"
    assert result["contrast"]["first_action_change"]["initial_quantity"] == quantity
    first = result["trace"][1]
    assert first["predictions"]["before"]["choice"] == "ENTER"
    assert first["predictions"]["after"]["choice"] == "WAIT"
    assert first["actions"]["before"] == first["actions"]["after"]
    arms = result["arms"]
    assert arms["before"]["action"][1:] == [
        "FIRST_FILL_BOOKED",
        "BUY" if direction == 1 else "SELL",
        quantity,
    ]
    assert arms["after"]["action"] == arms["wait"]["action"]
    assert arms["after"]["account"] == arms["wait"]["account"] != arms["before"]["account"]
    assert arms["wait"]["comparison"] is None
    assert result["common_input"]["budget_digest"]
    pair = a.checked(output / "result.json", note["result"])
    models = a.s.originals.models(output, pair["request"]["plan"], pair["development"])
    change = result["model_change"]
    assert change["session"] == pair["history"][-1]["session"]
    assert change["receipt"] == a.digest(pair["history"][-1]["row"])
    assert change["known"] < note["available"] < first["reviewed"]
    assert change["before_count"] == 2 and change["after_count"] == 3
    assert change["gross_changed"] and change["gross_delta"] < 0
    for i, arm in enumerate(("before", "after")):
        prediction = arms[arm]["comparison"]["prediction"]
        used = result["trace"][-1]["predictions"][arm]
        assert used["prediction"] == a.digest(prediction)
        assert used["quote"] == prediction["card"]["body"]["inputs"]["quote"]
        assert used["cost_quote"] == prediction["card"]["body"]["total_cost_quote"]
        assert used["gross"] == change[arm + "_gross"]
        assert used["standard_error"] == pair["estimates"][i]["standard_error"]
        for field, value in (
            ("choice", "NEITHER"),
            ("expected_net_quote", 0.0),
            ("standard_error", None),
            ("gross", 0.0),
            ("control_net_quote", False),
        ):
            with pytest.raises(ValueError, match="CONSUMER"):
                comparison._verify_prediction(
                    dict(prediction, **{field: value}),
                    models[i],
                    note["session"],
                    tape[result["index"]],
                )
        assert prediction["model"] == pair["versions"][i]
        assert prediction["gross"] == pair["estimates"][i]["gross"]
        assert prediction["session"] == profile["session_id"]
        report = prediction["card"]["body"]
        assert report["quantity_contracts"] == quantity
        assert report["review"]["budget_digest"] == result["common_input"]["budget_digest"]
        assert prediction["expected_net_quote"] == pytest.approx(
            float(report["notional_quote"]) * prediction["gross"]
            - float(report["total_cost_quote"])
        )
    assert snapshot == {p: p.read_bytes() for p in output.iterdir()}


def test_crossing_deadline(tmp_path, monkeypatch):
    result = compare(*scenario(tmp_path, monkeypatch, 5, near=True))
    assert not result["contrast"]["first_action_change"]
    assert all(not row["predictions"] for row in result["trace"])
    for arm in ("before", "after"):
        assert result["arms"][arm]["comparison"]["blocked"] == ["HORIZON_CROSSES_FUNDING_OR_EXPIRY"]


def test_invalid_inputs(tmp_path, monkeypatch):
    output, note, profile, tape, anchors, keys = scenario(tmp_path, monkeypatch, 2)
    signatures = a.sign(keys, note)
    evidence = a.sign(keys, comparison.evidence(note, profile, tape), ("producer", "reviewer"))
    for other, cfg, rows in [
        (dict(note, expires=note["expires"] + 1), profile, tape),
        (note, dict(profile, session_id="other"), tape),
        (note, profile, tape[1:]),
    ]:
        with pytest.raises(ValueError, match="SIGNATURE_SCOPE"):
            comparison.compare(
                output,
                other,
                cfg,
                rows,
                anchors=anchors,
                signatures=signatures,
                evidence_signatures=evidence,
            )
    with pytest.raises(ValueError, match="ROLES"):
        comparison.compare(
            output,
            note,
            profile,
            tape,
            anchors=anchors,
            signatures=signatures,
            evidence_signatures=signatures,
        )
    root = tmp_path / "development"
    last = a.s.originals.study.read_v1(root / "preview-2" / "preview.json")["trust"]
    for change in (
        dict(available=last["review_at"] - 1),
        dict(available=tape[0].market.market_event_unix),
        dict(expires=tape[-1].booked),
        dict(session=a.s.originals.study.read_v1(output / "plan.json")["development"][0]),
    ):
        with pytest.raises(ValueError, match="WINDOW"):
            compare(output, dict(note, **change), profile, tape, anchors, keys)
    with pytest.raises(ValueError, match="PROFILE"):
        compare(output, note, dict(profile, lane="LANE_5"), tape, anchors, keys)
    with pytest.raises(ValueError, match="CAPTURE_SESSION"):
        compare(output, note, profile, tape[1:], anchors, keys)
    with pytest.raises(ValueError, match="ANCHOR"):
        compare(output, dict(note, result="0" * 64), profile, tape, anchors, keys)
    missing = next(output.glob("*.observation"))
    saved = missing.read_bytes()
    missing.unlink()
    with pytest.raises(FileNotFoundError):
        compare(output, note, profile, tape, anchors, keys)
    assert not missing.exists()
    missing.write_bytes(saved)
    model = next(output.glob("*.model"))
    model.write_bytes(b'{"body":{},"sha256":"bad"}')
    with pytest.raises(ValueError, match="DIGEST"):
        compare(output, note, profile, tape, anchors, keys)


def test_revoked_and_changed_budget(tmp_path, monkeypatch):
    args = scenario(tmp_path, monkeypatch, 5)
    output, note, *_ = args
    marker = output / (a.digest(note) + ".revoked")
    marker.touch()
    with pytest.raises(ValueError, match="REVOKED"):
        compare(*args)
    marker.unlink()
    step = comparison._step

    def revoked(*values):
        event = step(*values)
        marker.touch()
        return event

    with monkeypatch.context() as patch:
        patch.setattr(comparison, "_step", revoked)
        with pytest.raises(ValueError, match="REVOKED"):
            compare(*args)
    marker.unlink()

    def drift(arm, sample, model):
        event = step(arm, sample, model)
        if model is None and "entry_review" in event["result"]:
            event["result"]["entry_review"]["budget_digest"] = "0" * 64
        return event

    with monkeypatch.context() as patch:
        patch.setattr(comparison, "_step", drift)
        with pytest.raises(ValueError, match="PAIR_INPUTS"):
            compare(*args)
    pair = a.checked(output / "result.json", note["result"])
    (tmp_path / "development" / "series-0" / (pair["history"][0]["order"] + ".revoked")).touch()
    with pytest.raises(ValueError, match="ORDER"):
        compare(*args)


def measurement(args):
    output, note, profile, tape, anchors, keys = args
    prefix, later = tape[:6], tape[6:]
    decision = compare(output, note, profile, prefix, anchors, keys)

    def run(rows, *, signed=None, original=decision, signed_decision=None):
        roles = ("producer", "reviewer")
        return comparison.measure(
            output,
            note,
            profile,
            prefix,
            rows,
            original=original,
            anchors=anchors,
            signatures=a.sign(keys, note),
            evidence_signatures=a.sign(keys, comparison.evidence(note, profile, prefix), roles),
            followup_signatures=a.sign(
                keys,
                comparison.followup_evidence(
                    signed_decision or original, rows if signed is None else signed
                ),
                roles,
            ),
        )

    return decision, later, run


@pytest.mark.parametrize("lane,direction", [(2, 1), (5, -1), (2, -1), (5, 1)])
def test_outcome(tmp_path, monkeypatch, lane, direction):
    phase = "comparison" if lane == 2 else "replication"
    args = scenario(tmp_path, monkeypatch, lane, direction=direction, count=36, phase=phase)
    output = args[0]
    snapshot = {p: p.read_bytes() for p in output.iterdir()}
    decision, later, run = measurement(args)
    pin = a.digest(decision)
    result = run(later)
    assert a.digest(decision) == result["inputs"]["decision"] == pin
    assert result["inputs"]["continuation"]["profile"] == decision["inputs"]["profile"]
    assert result["status"] == "MEASURED" and result["reason"] is None
    assert result["authority"] == "NONE" and not result["automatic_followup"]
    assert result["partition"] == phase and not result["training_target"]
    assert result["start"] == decision["reviewed"] and result["due"] == decision["reviewed"] + 60
    assert args[3][32].market.market_event_unix < result["due"] == args[3][32].reviewed
    point = args[3][33]
    assert result["observation"] == dict(
        index=33, point=a.digest(point.evidence()), known=point.reviewed
    )
    for i, key in enumerate(("before", "after")):
        prediction = decision["arms"][key]["comparison"]["prediction"]
        score = result["scores"][key]
        row = score["measurement"]
        assert row["source"] == result["sources"][key]["prediction"] == a.digest(prediction)
        assert score["model"] == result["sources"][key]["model"] == decision["versions"][i]
        assert score["training_target"] is False and score["authority"] == "NONE"
        assert row["start"] == result["start"] and row["target"] == result["due"]
        assert row["known_at"] == point.reviewed and row["cycle"] == result["session"]
        assert row["exit_side"] == ("SELL" if direction == 1 else "BUY")
        assert row["quote"] == "USDT"
        assert a.D(row["cost_quote"]) > 0
        assert a.D(row["net_quote"]) == a.D(row["gross_quote"]) - a.D(row["cost_quote"])
        assert (a.D(row["net_quote"]) > 0) == (lane == 2)
        assert score["incremental_quote"] == (float(row["net_quote"]) if i == 0 else 0)
    assert snapshot == {p: p.read_bytes() for p in output.iterdir()}


def test_missing_late_and_gaps(tmp_path, monkeypatch):
    _, later, run = measurement(scenario(tmp_path, monkeypatch, 2, count=36))
    for rows, reason in (
        ([], "NO_MATURE_POINT"),
        (later[:27], "NO_MATURE_POINT"),
        (
            later[:27]
            + [
                replace(
                    later[27], reviewed=later[27].reviewed + 1.01, booked=later[27].booked + 1.01
                )
            ],
            "LATE",
        ),
    ):
        result = run(rows)
        assert result["status"] == "UNMEASURED" and result["reason"] == reason
        assert result["scores"] is result["observation"] is None
    with pytest.raises(ValueError, match="POLL_GAP"):
        run(later[:27] + later[28:])
    with pytest.raises(ValueError, match="SIGNATURE_SCOPE"):
        run(later[:-1], signed=later)


def test_first_book_has_no_depth(tmp_path, monkeypatch):
    _, later, run = measurement(scenario(tmp_path, monkeypatch, 5, count=35, thin_at=34))
    result = run(later)
    assert result["status"] == "UNMEASURED" and result["scores"] is None
    assert result["observation"]["index"] == 33
    assert result["reason"] == "UNMEASURED_OPPORTUNITY"
    assert comparison.followup(later[-1], result["start"], result["target"])
    assert later[-1].market.book.execution_v1("SELL", a.D(71)) is not None


def test_wrong_decision_and_revocation(tmp_path, monkeypatch):
    args = scenario(tmp_path, monkeypatch, 2, count=34)
    decision, later, run = measurement(args)
    original = deepcopy(decision)
    original["arms"]["after"]["comparison"]["attempts"][0]["replay"] = "0" * 64
    with pytest.raises(ValueError, match="SIGNATURE_SCOPE"):
        run(later, original=original, signed_decision=decision)
    original = deepcopy(decision)
    original["arms"]["after"]["comparison"]["prediction"]["model"] = decision["versions"][0]
    with pytest.raises(ValueError, match="DECISION"):
        run(later, original=original)
    settle = comparison.settle

    def revoked(*values):
        score = settle(*values)
        (args[0] / (a.digest(args[1]) + ".revoked")).touch()
        return score

    monkeypatch.setattr(comparison, "settle", revoked)
    with pytest.raises(ValueError, match="REVOKED"):
        run(later)
