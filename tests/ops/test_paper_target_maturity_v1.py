"""Reconstruct the first admissible observation from persisted offline points."""

import pytest

from tests.ops.test_offline_paper_study_v1 import setup, s, originals


def replace_record(path, value):
    path.unlink()
    return originals.retain(path, value)


@pytest.mark.parametrize("lane", [2, 5])
@pytest.mark.parametrize("change", ["price", "known", "action", "session"])
def test_signed_history_requires_original_outcome(tmp_path, lane, change):
    key, _, _, _, _, _, batches = setup(tmp_path, lane)
    release, feed = batches["0"]
    stream, _, link = s.collect_one(tmp_path, key, "0", release, feed)
    s._check_development(tmp_path, {"history": [link]}, release.keys)
    if change == "action":
        path = stream.directory / "decision.json"
        decision = originals.checked(path, link["decision"])
        link["decision"] = replace_record(path, dict(decision, action="ENTER"))
    elif change == "session":
        points, _ = s._points(
            stream.directory, originals.checked(stream.directory / "end.json", link["seal"])["body"]
        )
        link.update(session="1", source=s.digest(["1", points]))
    else:
        row = link["row"]
        if change == "price":
            row["last"] = row["first"]
        else:
            row["known"] = row["end"]
    replace_record(stream.directory / "export.json", link)
    with pytest.raises(ValueError, match="TRAINING_SOURCE|ATTRIBUTION"):
        s._check_development(tmp_path, {"history": [link]}, release.keys)


@pytest.mark.parametrize("lane", [2, 5])
@pytest.mark.parametrize("change", ["status", "action", "refit"])
def test_model_requires_derived_row(tmp_path, lane, change):
    key, dev, *_ = setup(tmp_path, lane)
    before, after = originals.models(tmp_path, key, dev)
    path = tmp_path / "2.observation"
    receipt = originals.study.read_v1(path)
    if change == "status":
        receipt["status"] = "UNMEASURED"
    elif change == "action":
        receipt["action"] = "ENTER"
    else:
        # Keep all points and their source pins. Refit the sibling with a
        # different last mark, giving a consistent model but a wrong outcome.
        row = receipt["row"]
        row["last"] = row["first"]
        changed = originals.study.fit(after["plan"], [*before["rows"], row])
        version = changed["version"]
        assert version != after["version"]
        originals.study.save(tmp_path / (version + ".model"), changed)
        manifest = originals.checked(tmp_path / "development.json", dev)
        dev = replace_record(
            tmp_path / "development.json", dict(manifest, versions=[before["version"], version])
        )
    replace_record(path, receipt)
    with pytest.raises(ValueError, match="ATTRIBUTION"):
        originals.models(tmp_path, key, dev)


def timeline(lane):
    from tests.ops.test_paper_feedback_v1 import samples

    first = samples(lane, 0)[0].evidence()
    start = first["reviewed"]
    target = dict(
        instrument=first["instrument"],
        native=first["native"],
        minutes=1,
        max_lag=3,
        registered=start - 5,
        holdout=start + 100,
    )

    def later(offset, mark):
        t = start + offset
        return dict(first, event=t, book=t, received=t, reviewed=t, booked=t, mark=mark)

    plan = dict(target=target, development=["A"])
    return plan, [first, later(60, "0.20"), later(62, "0.22"), later(63, "0.23")]


@pytest.mark.parametrize("lane", [2, 5])
@pytest.mark.parametrize("early", ["event", "book", None])
def test_first_eligible_wins(lane, early):
    plan, points = timeline(lane)
    if early:
        points[1][early] -= 0.01
    receipt, timing = originals.observation_from_points(plan, "A", points)
    i = 2 if early else 1
    assert receipt["status"] == "MEASURED" and timing["reason"] is None
    assert timing["observation"]["index"] == i
    assert timing["observation"]["point"] == s.digest(points[i])
    assert receipt["row"]["last"] == float(points[i]["mark"])
    assert receipt["row"]["known"] == points[i]["reviewed"]
    assert timing["due"] == points[0]["reviewed"] + 60
    assert timing["decision_point"] == s.digest(points[0])
    assert timing["observation"]["lag_seconds"] == (2 if early else 0)


@pytest.mark.parametrize("lane", [2, 5])
def test_limits(lane):
    plan, points = timeline(lane)
    first, last = points[0], points[-1]
    row, timing = originals.observation_from_points(plan, "A", [first, last])
    assert row["row"]["known"] == timing["latest"]
    late = last["reviewed"] + 0.01
    for tape, reason in (
        ([first], "NO_MATURE_POINT"),
        ([first, dict(last, reviewed=late, booked=late)], "LATE"),
        ([dict(first, deadline=last["reviewed"]), last], "TRADE_DEADLINE"),
    ):
        receipt, proof = originals.observation_from_points(plan, "A", tape)
        assert receipt["status"] == "UNMEASURED" and receipt["row"] is None
        assert proof["observation"] is None and proof["reason"] == reason


@pytest.mark.parametrize(
    "field,value",
    [
        ("lane", "LANE_3"),
        ("native", "other"),
        ("instrument", "other"),
        ("reviewed", True),
        ("booked", False),
        ("event", float("inf")),
        ("book", float("nan")),
    ],
)
def test_all_points_checked_after_maturity(field, value):
    plan, points = timeline(5)
    points[-1][field] = value
    with pytest.raises(ValueError, match="TIME|MARKET"):
        originals.observation_from_points(plan, "A", points)


@pytest.mark.parametrize("slots", [[1, 2, 3, 4, 5], [1, 2, 3, 4]])
def test_signed_calendar_keeps_demo_separate(tmp_path, slots):
    from tests.ops.test_paper_delivery_v1 import generation
    from scripts.ops.paper_evidence_v1 import calendar

    trust = generation(tmp_path, edit=lambda body: body["batch"].update(slots=slots), short=False)
    with pytest.raises(ValueError, match="SCHEDULE"):
        calendar.verify(trust)


def test_demo_cannot_be_a_paper_observation():
    plan, points = timeline(2)
    with pytest.raises(ValueError, match="MARKET"):
        originals.observation_from_points(plan, "A", [dict(p, lane="LANE_3") for p in points])
