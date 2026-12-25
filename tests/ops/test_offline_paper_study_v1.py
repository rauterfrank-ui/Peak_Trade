from dataclasses import replace
from nacl.signing import SigningKey
from scripts.ops import offline_paper_study_v1 as s
from scripts.ops.run_zkp_lane1_paper_v1 import drive_paper_study_v1
from src.ops.filegate_recovery_authority_v1 import _signed
from tests.ops.test_offline_paper_cycle_v1 import case, D, fixture, originals, pytest


def setup(root, lane=2):
    k, dev, series, record = case(root, lane, 1)
    release, feed = signed_sources(root, k, lane, dev)
    base = D(".0335") if lane == 2 else D(".2")
    training = {}
    for i, price in enumerate(
        [".0009", ".0008", "-.0034"] if lane == 2 else [".006", ".004", "-.02"]
    ):
        g = release(str(i))
        training[str(i)] = (
            g,
            feed(g, [record(i * 35, base), record(i * 35 + 31, base + D(price))]),
        )
    return k, dev, series, record, release, feed, training


def signed_sources(root, k, lane, dev=None):
    plan = originals.checked(root / "plan.json", k)
    signers = {role: SigningKey.generate() for role in s.ROLES}
    keys = {r: bytes(sk.verify_key).hex() for r, sk in signers.items()}

    def sign(body, *roles):
        return {r: _signed(dict(body, role=r), signers[r]) for r in roles}

    def release(name, lineage=None, **changes):
        o = dict(
            schema="offline_paper_collection.v1",
            authority="NONE",
            session=name,
            plan=k,
            keys=s.digest(keys),
            revision=plan["revision"],
            lane=f"LANE_{lane}",
            journal="0" * 64,
            source="FIXTURE",
            duration=7 if lineage else 63,
            gap=3 if lineage else 63,
            issued=fixture.C1 + (280 if lineage else -1),
            expires=fixture.C1 + 1100,
            development=dev if lineage else None,
            lineage=lineage,
            assignments=s.digest([]),
        )
        o.update(changes)
        return s.Release(
            keys, o, sign(o, "mandate", "reviewer"), o["journal"], o["revision"], o["revision"]
        )

    def feed(grant, rows, *, bad=False):
        head = s.digest(grant.order)
        for i, sample in enumerate(rows):
            t = sample.market.observed_unix
            head = s.digest(
                dict(
                    previous=head,
                    sequence=i,
                    received=t,
                    point=sample.evidence(),
                    rejection=None,
                    bodies=s._raw(sample, "FIXTURE"),
                )
            )
            yield s.Packet(i, t, sample)
        end = rows[-1].booked + 1.1
        body = s.completion(grant.order, head, len(rows) + int(bad), end)
        yield s.End(end, sign(body, "producer", "reviewer"))

    return release, feed


@pytest.mark.parametrize("lane", [2, 5])
def test_three_accounts(tmp_path, lane):
    k, dev, series, _, grant, feed, batches = setup(tmp_path, lane)
    lineage = s.develop(tmp_path, k, batches)
    assert lineage["development"] == dev
    results = {}
    releases = {}
    for i, name in enumerate("abcd"):
        g = grant(name, s.digest(lineage))
        releases[name] = g
        samples = series(112 + i * 7)
        results[name] = {}
        for arm in s.ARMS:

            def packets():
                for j, p in enumerate(feed(g, samples)):
                    if j:
                        assert len(list(tmp_path.glob("*/attempt-*/*.event"))) >= j
                    yield p

            results[name][arm] = drive_paper_study_v1(
                tmp_path, k, dev, name, packets(), release=g, assignments=[], arm=arm
            )
    report = s.compare(tmp_path, k, dev, releases, results)
    assert report["changed"] and not report["proposal_only"]
    for row in report["sessions"].values():
        assert row["contrast"]["first_action_change"]["index"] == 2
        assert row["arms"]["before"]["openings"] == 1
        assert row["arms"]["after"]["openings"] == row["arms"]["wait"]["openings"] == 0
        assert "OPEN" in row["arms"]["before"]["problems"]
        assert "INCOMPLETE" not in row["arms"]["before"]["problems"]
    ref = drive_paper_study_v1(
        tmp_path, k, dev, name, feed(g, samples), release=g, assignments=[], arm="before"
    )
    assert ref == results[name]["before"]
    results["a"]["after"] = results["b"]["after"]
    with pytest.raises(ValueError, match="ARM"):
        s.compare(tmp_path, k, dev, releases, results)


def test_refusals(tmp_path):
    k, dev, series, _, grant, feed, batches = setup(tmp_path)
    lineage = s.develop(tmp_path, k, batches)
    g = grant("a", s.digest(lineage))
    rows = series(112)
    plan = originals.checked(tmp_path / "plan.json", k)

    def read(g, packets):
        return list(s.Stream(tmp_path, plan, "a", packets, g))

    for other in [
        replace(g, receiver_revision="a" * 40),
        replace(g, journal="a" * 64),
        replace(g, revoked_at=fixture.C1 + 281),
        replace(g, keys=dict(g.keys, mandate=g.keys["reviewer"])),
        replace(g, order=dict(g.order, duration=8)),
    ]:
        with pytest.raises(ValueError):
            read(other, feed(other, rows))
    with pytest.raises(ValueError, match="SEQUENCE"):
        read(g, list(feed(g, rows))[1:])
    with pytest.raises(ValueError, match="SIGNATURE_SCOPE"):
        read(g, feed(g, rows, bad=True))
    with pytest.raises(ValueError, match="END_MISSING"):
        read(g, list(feed(g, rows))[:-1])
    with pytest.raises(ValueError, match="INSTALLATION"):
        read(grant("a", s.digest(lineage), source="PUBLIC"), feed(g, rows))
    with pytest.raises(ValueError, match="INVENTORY"):
        s.develop(tmp_path, k, dict(batches, a=()))
    assert not list(tmp_path.glob("*/result.json"))


def test_elapsed():
    assert s.coverage([3, 5, 7], 3, 5, 10, 8.1, 2)
    assert not s.coverage([3, 7], 3, 5, 10, 8.1, 2)
    assert not s.coverage([3, 5, 7], 3, 5, 10, 7.99, 2)
    assert not s.coverage([3, 5, 7], 3, 5, 7, 8, 2)
    assert not s.coverage([], None, 5, 7, 8, 2)


def test_clock_starts_after_readback(tmp_path, monkeypatch):
    from types import SimpleNamespace
    import json
    from scripts.ops import run_zkp_lane1_paper_v1 as driver

    root = tmp_path.resolve()
    path = root / "initial-result.json"
    slot = SimpleNamespace(native_id="N", lane_id="LANE_5")
    session = SimpleNamespace(
        slot=slot, accounting=SimpleNamespace(to_durable_dict=lambda: {"position": None})
    )
    market = SimpleNamespace(slot=slot, source_hashes={"mark": "a" * 64})
    result = dict(
        status="EVALUATED",
        entry_review=dict(lane_id=slot.lane_id, venue_native_id="N"),
        source_hashes=market.source_hashes,
    )
    args = (root, "rev", session, market, path)
    driver._measurement_start(*args, dict(status="BLOCKED"))
    marker = root / "measurement-start.json"
    assert not marker.exists()
    path.write_text("{}")
    with pytest.raises(ValueError, match="READBACK"):
        driver._measurement_start(*args, result)
    path.write_bytes(driver.canonical_bytes_v1(result))
    driver.immutable_json_v1(root / "window.json", dict(started_at=100, duration_seconds=10))
    monkeypatch.setattr(driver, "time", lambda: 104)
    monkeypatch.setattr(driver, "perf_counter_ns", lambda: 10**9)
    driver._measurement_start(*args, result)
    monkeypatch.setattr(driver, "time", lambda: 112)
    monkeypatch.setattr(driver, "perf_counter_ns", lambda: 9 * 10**9)
    driver._measurement_start(*args, result)
    assert driver.read_paper_measurement_v1(root, "rev")["started_at"] == 104
    driver._measurement_end(root, "rev")
    assert json.loads((root / "measurement-end.json").read_bytes())["elapsed"] == 6
    path.write_text("{}")
    with pytest.raises(ValueError, match="BINDING"):
        driver.read_paper_measurement_v1(root, "rev")


def test_first_observation_is_not_training_or_approval(tmp_path):
    k, _, _, _, _, _, batches = setup(tmp_path)
    for f in list(tmp_path.iterdir()):
        if f.name != "plan.json":
            f.unlink()
    _, _, link = s.collect_one(tmp_path, k, "0", *batches["0"])
    assert link["row"]["session"] == "0"
    assert not list(tmp_path.glob("*.model"))
    with pytest.raises(ValueError, match="DEVELOP_ONLY"):
        s.collect_one(tmp_path, k, "a", *batches["1"])


def test_archive_tampering_blocks_consumption(tmp_path):
    k, dev, series, _, grant, feed, batches = setup(tmp_path)
    lineage = s.develop(tmp_path, k, batches)
    g = grant("a", s.digest(lineage))
    packet = next(tmp_path.glob("capture/*/0.packet"))
    packet.write_text("{}")
    with pytest.raises(ValueError):
        drive_paper_study_v1(
            tmp_path, k, dev, "a", feed(g, series(112)), release=g, assignments=[], arm="before"
        )
    assert not list(tmp_path.glob("*/result.json"))


def test_rejected_then_missing_end_and_recovery(tmp_path):
    k, dev, series, _, grant, feed, batches = setup(tmp_path)
    lineage = s.develop(tmp_path, k, batches)
    g = grant("a", s.digest(lineage))
    rows = series(112)

    def run(items):
        return drive_paper_study_v1(
            tmp_path, k, dev, "a", items, release=g, assignments=[], arm="before"
        )

    with pytest.raises(ValueError, match="END_MISSING"):
        run(list(feed(g, rows))[:-1])
    assert not list(tmp_path.glob("*/result.json"))
    ref = run(feed(g, rows))
    from scripts.ops.offline_paper_cycle_v1 import read_cycle

    result, events = read_cycle(tmp_path / ref["folder"], ref["result"])
    assert result["covered"] and len(events[-1]["account"]["fill_order"]) == 1
    assert ref == run(feed(g, rows))


@pytest.mark.parametrize(
    "lane,lots,mark,net",
    [
        (2, 40, ".03407", "-0.0739417000"),
        (5, 6, ".20675", "-0.0346135000000000000000000040"),
    ],
)
def test_closed_cycle_and_rejected_packet(tmp_path, lane, lots, mark, net):
    k, dev, series, record, grant, feed, batches = setup(tmp_path, lane)
    lineage = s.develop(tmp_path, k, batches)
    g = grant("a", s.digest(lineage), duration=67, gap=60, close_lots=lots)
    rows = series(112) + [record(i, D(mark), 200) for i in [116, 117, 145]]
    ref = drive_paper_study_v1(
        tmp_path, k, dev, "a", feed(g, rows), release=g, assignments=[], arm="before"
    )
    events, c, stats = s._read_arm(tmp_path, ref, "before", g.order, lineage["versions"][0])
    assert c["covered"] and D(stats["net"]) == D(net) and stats["statuses"]["CLOSED"] == 1
    assert len(events[-1]["account"]["fill_order"]) == 3
    other = grant("b", s.digest(lineage))
    stream = s.Stream(
        tmp_path,
        originals.checked(tmp_path / "plan.json", k),
        "b",
        [s.Packet(0, rows[0].market.observed_unix, None, "FUNDING_EXPIRED", (b"input",))],
        other,
    )
    with pytest.raises(ValueError, match="END_MISSING"):
        list(stream)
    saved = originals.checked(stream.directory / "0.packet", stream.head)
    assert saved["rejection"] == "FUNDING_EXPIRED" and bytes.fromhex(saved["bodies"][0]) == b"input"


def test_public_source_requires_real_receipts(tmp_path):
    _, _, series, _, _, _, _ = setup(tmp_path)
    with pytest.raises(ValueError, match="PUBLIC_ORIGINAL"):
        s._raw(series(112)[0], "PUBLIC")
