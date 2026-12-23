"""Real owner fixtures on temporary storage. No venue, service or credentials."""

from dataclasses import replace
from hashlib import sha256
import json
from types import SimpleNamespace
import pytest
from tests.ops import test_double_play_study_funding_v1 as fixture
from tests.ops.test_slot5_funding_ws_v1 import (  # noqa: F401
    approved,
    env,
    job,
    local,
    matching_contract_grid,
    queued_job,
)
from src.experiments import double_play_study_paper_v1 as paper
from src.experiments import double_play_study_sources_v1 as sources

pytestmark = pytest.mark.usefixtures("n1_path_reservation", "matching_contract_grid")
owner = fixture.owner


def save(folder, packet):
    with owner.retain_public_paper_sources_v1(folder) as retain:
        for name, response in packet[0].items():
            retain(name, response, packet[1][name])


@pytest.fixture
def poll(local, monkeypatch):  # noqa: F811
    x, _ = fixture.prepare(local, monkeypatch, False)
    cid = "8" * 32
    packet = owner.snapshot(local, label=cid, age=0.2)
    folder = x / "public" / cid
    save(folder, packet)
    market = owner.bind(local, owner.Slot5FundingReader(x.name, local.slot), packet)
    ref = sources.reference(x.parent, x.name, cid)
    return x, folder, packet, market, ref


def test_all_routes_and_prefix(poll):
    x, folder, packet, market, ref = poll

    def load():
        return sources.capture(x.parent, ref)

    def prefix():
        return sources._originals(x.parent, x.name, [ref]).digest()

    snap = load()
    assert snap["hashes"] == market.source_hashes and len(snap["hashes"]) == 13
    base = prefix()
    ref = sources.ranked.observe(x, folder.name, market, None)
    # The observer binds a later actual reading than the last GET receipt.
    snap = dict(snap, observed=market.observed_unix, known_ns=paper.ns(market.observed_unix))
    assert load() == snap and prefix() == base
    assert snap["prices"]["last"] == "0.03411"
    assert snap["prices"]["mark"] != snap["prices"]["last"]
    for k, body in packet[1].items():
        file = folder / (k + ".json")
        file.write_bytes(body + b" ")
        with pytest.raises(ValueError):
            load()
        try:
            assert prefix() != base
        except ValueError as exc:
            assert "ORIGINAL_" in str(exc)
        file.unlink()
        for read in (load, prefix):
            with pytest.raises((ValueError, FileNotFoundError)):
                read()
        file.write_bytes(body)
        assert load() == snap and prefix() == base


def test_initial_pin_and_exact_source_sets(poll):
    x, folder, packet, market, ref = poll
    mf = folder / "receipts.json"
    old = mf.read_bytes()
    snap = sources.capture(x.parent, ref)
    obs = SimpleNamespace(
        end=4102444800, session=x.name, directory=SimpleNamespace(receiver=x.parent)
    )
    for k in packet[0]:
        m = json.loads(old)
        m[k]["endpoint"] += "&unused=1"
        mf.write_text(json.dumps(m))
        with pytest.raises(ValueError):
            fixture.read(x, folder.name)
        del m[k]
        mf.write_text(json.dumps(m))
        with pytest.raises(ValueError):
            fixture.read(x, folder.name)
        mf.write_bytes(old)
        altered = {**market.source_hashes, k: "a" * 64}
        with pytest.raises(ValueError, match="WAIT_SOURCES"):
            paper._check_choice(dict(status="WAIT", source_hashes=altered), snap)
        with pytest.raises(ValueError, match="CAPTURE"):
            paper.PaperSession._market(obs, folder.name, replace(market, source_hashes=altered))
    for patch in [dict(acquired_at_utc="2099-12-31T23:59:59Z"), dict(pretrade_decision_id="alien")]:
        m = json.loads(old)
        m["index"].update(patch)
        mf.write_text(json.dumps(m))
        with pytest.raises(ValueError):
            fixture.read(x, folder.name)
    mf.write_bytes(b'{"index":{},' + old[1:])
    with pytest.raises(ValueError):
        fixture.read(x, folder.name)
    mf.write_bytes(old)
    profile = x / "paper-profile.json"
    p = json.loads(profile.read_bytes())
    p["n5_assignment"]["selection_digest"] = "0" * 64
    profile.write_text(json.dumps(p))
    with pytest.raises(ValueError):
        fixture.read(x, folder.name)


def test_retry_keeps_first_capture(poll):
    x, folder, packet, market, ref = poll
    before = {f.name: f.read_bytes() for f in folder.iterdir()}
    save(folder, packet)
    for k in ("index", "mark"):
        body = packet[1][k] + b" "
        changed = replace(packet[0][k], body_sha256=sha256(body).hexdigest())
        with pytest.raises((RuntimeError, ValueError), match="CONFLICT"):
            save(folder, ({**packet[0], k: changed}, {**packet[1], k: body}))
        assert {f.name: f.read_bytes() for f in folder.iterdir()} == before


def policy(**override):
    from src.experiments import double_play_study_originals_v2 as originals

    limits = dict(
        schema=originals.VERSION,
        market=originals.market.VERSION,
        events=4,
        captures=5,
        capture_bytes=524288,
        packet_bytes=65536,
    )
    limits.update(override)
    return dict(originals=limits)


def test_pinned_observation_and_assignment(poll):
    from src.experiments import double_play_study_originals_v2 as originals

    x, folder, packet, m, old = poll
    profile = owner.read(x / "paper-profile.json")
    cfg = profile["ranked_config"]
    selection = originals.assignment(
        cfg, x.name, 5, profile["repository_sha"], paper.ns(m.observed_unix)
    )
    ref = originals.market.observe(x, folder.name, m, None)
    assert originals.market.observe(x, folder.name, m, None) == ref
    snap = sources.capture(x.parent, ref)
    originals.require_market(snap, ref, selection)
    with pytest.raises(ValueError, match="MARKET"):
        originals.require_market(snap, ref, "f" * 64)
    with pytest.raises(ValueError, match="OBSERVATION"):
        sources.capture(x.parent, old)
    for k in ("transition_id", "selection_id", "selection_digest", "repository_sha"):
        other = dict(cfg, n5_source=dict(cfg["n5_source"], **{k: "a" * 40}))
        with pytest.raises(ValueError):
            originals.assignment(
                other, x.name, 5, profile["repository_sha"], paper.ns(m.observed_unix)
            )
    for k in ("schema", "observation"):
        with pytest.raises(ValueError):
            sources.capture(x.parent, dict(ref, **{k: "a" * 64}))
    assert snap["known_ns"] >= paper.ns(m.observed_unix)
    assert snap["prices"]["ticker_time"] == packet[0]["ticker"].payload["data"][0]["ts"]
    originals.check_capacity(x, policy())
    for opts in (dict(capture_bytes=512), dict(captures=1, events=1)):
        with pytest.raises(ValueError, match="CAPTURE"):
            originals.check_capacity(x, policy(**opts))
    with pytest.raises(ValueError, match="CONFLICT"):
        originals.market.observe(
            x, folder.name, replace(m, observed_unix=m.observed_unix + 0.01), None
        )
    (folder / "observation.json").unlink()
    with pytest.raises((ValueError, FileNotFoundError)):
        sources._originals(x.parent, x.name, [ref])


def test_market_uses_semantics_not_just_fresh_digests(poll):
    x, folder, packet, m, ref = poll
    mf = folder / "receipts.json"
    initial = mf.read_bytes()

    def probe(name, update):
        path = folder / (name + ".json")
        old = path.read_bytes()
        v = json.loads(old)
        update(v["data"])
        body = json.dumps(v).encode()
        rec = json.loads(initial)
        rec[name]["body_sha256"] = sha256(body).hexdigest()
        path.write_bytes(body)
        mf.write_text(json.dumps(rec))
        try:
            return fixture.read(x, folder.name)[1]
        finally:
            path.write_bytes(old)
            mf.write_bytes(initial)

    for name, key, bad in (
        ("instrument", "minSz", "0"),
        ("instrument", "maxMktSz", "0"),
        ("instrument", "ctValCcy", "JPY"),
        ("ticker", "last", "0"),
        ("index", "instId", "foreign"),
        ("usdc-index", "idxPx", "-1"),
        ("ticker", "ts", "4102444800000"),
        ("book", "instId", "alien"),
        ("instrument", "ctVal", "23"),
        ("instrument", "tickSz", "2"),
        ("instrument", "instFamily", "alien"),
        ("instrument", "settleCcy", "JPY"),
        ("instrument", "lotSz", "0"),
        ("open-interest", "oi", "2002"),
    ):
        with pytest.raises(ValueError):
            probe(name, lambda rows: rows[0].update({key: bad}))
    before = sources.capture(x.parent, ref)["prices"]
    changed = probe("ticker", lambda rows: rows[0].update(last="2.01"))["prices"]
    assert changed == dict(before, last="2.01")
    from decimal import Decimal

    def doubled(rows):
        for key in ("vol24h", "volCcy24h"):
            rows[0][key] = str(2 * Decimal(rows[0][key]))

    vol = probe("ticker", doubled)["prices"]
    assert vol == dict(before, volume=str(2 * Decimal(before["volume"])))
    fx = probe("usdc-index", lambda rows: rows[0].update(idxPx="1.03"))["prices"]
    assert fx == dict(before, fx="1.03", quote_per_usdc="1.03")
    primary = probe("mark", lambda rows: rows[0].update(idxPx="0.03"))["prices"]
    assert primary["index"] == "0.03" and primary["index_source"] != before["index_source"]
    assert primary["index_quote"] == before["index_quote"]
    with pytest.raises(ValueError):
        probe("trade-candles", lambda rows: [row.__setitem__(-1, "0") for row in rows])
    with pytest.raises(ValueError):
        probe("book", lambda rows: rows[0].update(asks=[]))


def test_rollover_requires_original_finalized_pair(poll, local):  # noqa: F811
    from datetime import datetime, timedelta

    x, old, packet, first, _ = poll
    prev = sources.ranked.observe(x, old.name, first, None)
    cid = "7" * 32
    receipts, _, now = owner.snapshot(local, label=cid, age=0.2)
    for name, row in receipts.items():
        if name in {"book", "mark", "ticker", "index", "usdc-index", "open-interest", "funding"}:
            row = owner.change(row, ts=str(int(row.payload["data"][0]["ts"]) + 60000))
        later = datetime.fromisoformat(row.acquired_at_utc) + timedelta(seconds=60)
        receipts[name] = replace(row, acquired_at_utc=later.isoformat())
    bodies = {k: json.dumps(r.payload).encode() for k, r in receipts.items()}
    save(x / "public" / cid, (receipts, bodies))
    second = owner.bind_zkp_paper_market_v1(
        receipts,
        policy=local.policy,
        observed_unix=now + 60,
        slot=local.slot,
        original_bodies=bodies,
        previous_market=first,
    )
    with pytest.raises(ValueError, match="CANDLE_PARENT"):
        sources.ranked.observe(x, cid, second, None)
    ref = sources.ranked.observe(x, cid, second, prev)
    assert sources.capture(x.parent, ref)["hashes"] == second.source_hashes
    (old / "mark-candles.json").unlink()
    for reader in (
        lambda: sources.capture(x.parent, ref),
        lambda: sources._originals(x.parent, x.name, [ref]),
    ):
        with pytest.raises((ValueError, FileNotFoundError)):
            reader()


def test_multiple_identical_gets_keep_distinct_origins(local, monkeypatch):  # noqa: F811
    x, _ = fixture.prepare(local, monkeypatch, False)
    refs = []
    for i in range(1, 6):
        name = str(i) * 32
        packet = owner.snapshot(local, label=name, age=0.2)
        save(x / "public" / name, packet)
        refs.append(sources.reference(x.parent, x.name, name))
    assert len({ref["receipts"] for ref in refs}) == 5
    assert len({sources.capture(x.parent, ref)["hashes"]["funding"] for ref in refs}) == 1
    (x / "public" / refs[2]["capture"] / "blocked.json").write_text("{}")
    with pytest.raises(ValueError, match="BLOCKED"):
        sources._originals(x.parent, x.name, refs)
    sources._originals(x.parent, x.name, refs[:2] + refs[3:])


def test_version_and_registration_bounds(tmp_path, monkeypatch):
    from src.experiments import double_play_study_originals_v2 as originals
    from scripts.ops.autonomy_control_v1 import ressourcen

    for mutation in (
        dict(schema="unknown"),
        dict(market="v1"),
        dict(events=6),
        dict(captures=False),
        dict(extra=1),
    ):
        with pytest.raises(ValueError, match="STUDY_ORIGINAL_"):
            originals.limits(policy(**mutation))
    assert sources._utc("1970-01-01T00:00:01.123456789Z") == 1123456789
    for bad in (
        "1970-01-01T00:00:01.12+02:00",
        "1970-01-01T00:00:01",
        "1970-01-01T00:00:01.1234567899Z",
    ):
        with pytest.raises(ValueError, match="UTC"):
            sources._utc(bad)
    cfg = {}
    names = ("receiver", "owner", "inbox", "requests", "root", "checkpoints", "budget")
    for k in names:
        (tmp_path / k).mkdir(mode=0o700)
        cfg[k] = str(tmp_path / k)
    cfg["operations"] = dict(budget=cfg.pop("budget"), bytes_per_block=dict.fromkeys(names, 100))
    c = SimpleNamespace(
        directory=SimpleNamespace(receiver=tmp_path / "receiver"),
        cfg=cfg,
        p=dict(request=dict(windows=[{}, {}]), **policy()),
    )
    amounts = ressourcen.proposal(c)[2]["bytes"]
    assert len(amounts) == 1
    assert sum(amounts.values()) == 2 * (
        700 + 6 * 524288 + 9 * 65536 + 4 * 8 * 4096 + 2 * 32768 + 16384
    )
    task = dict(block=1, step="SHADOW_BIND", slot=4, window={"data": "abc"}, start_ns=1, end_ns=2)
    from pathlib import Path

    stat = Path.stat

    def split(path, *args, **kw):
        info = stat(path, *args, **kw)
        if path == tmp_path / "owner":
            from os import stat_result

            fields = list(info)
            fields[2] = info.st_dev + 1
            return stat_result(fields)
        return info

    with monkeypatch.context() as patch:
        patch.setattr(Path, "stat", split)
        separate = ressourcen.proposal(c)[2]["bytes"]
    assert len(separate) == 2 and sum(separate.values()) == sum(amounts.values())
    assert 2 * (100 + 9 * 65536 + 16 * 4096) in separate.values()
    root = originals.scope(dict(c.p, rule="a"), task, "trust")
    for field in task:
        assert root != originals.scope(dict(c.p, rule="a"), dict(task, **{field: None}), "trust")


def test_two_writers_and_partial_attempt(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from dataclasses import dataclass

    @dataclass
    class Record:
        payload: dict
        body_sha256: str

    folder = tmp_path.resolve() / "scheduled-205-s5-inputs"
    start = Barrier(2)

    def write(value):
        start.wait(timeout=10)
        try:
            with owner.retain_public_paper_sources_v1(folder) as retain:
                for k in ("index", "ticker"):
                    retain(k, Record({}, sha256(value).hexdigest()), value)
            return True
        except ValueError as exc:
            assert "CONFLICT" in str(exc)
            return False

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(write, [b"first", b"second"])) == [False, True]
    winner = (folder / "index.json").read_bytes()
    assert winner == (folder / "ticker.json").read_bytes()
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert list(pool.map(write, [winner, winner])) == [True, True]
    partial = folder.with_name("scheduled-206-s5-inputs")
    with pytest.raises(InterruptedError):
        with owner.retain_public_paper_sources_v1(partial) as keep:
            keep("index", Record({}, sha256(winner).hexdigest()), winner)
            raise InterruptedError()
    assert (partial / "incomplete.json").is_file()
    assert set(owner.read(partial / "receipts.json")) == {"index"}


@pytest.mark.parametrize("failure", [1, 2])
def test_sync_failure_and_retry(tmp_path, monkeypatch, failure):
    import os
    from src.ops.bounded_peaktrade_system_composition_v1.slot5_originals_v2 import publish_once

    path = tmp_path.resolve() / "packet"
    sync = os.fsync
    calls = []

    def interrupt(fd):
        calls.append(fd)
        if len(calls) == failure:
            raise OSError("TEST_SYNC")
        return sync(fd)

    with monkeypatch.context() as patch:
        patch.setattr(os, "fsync", interrupt)
        with pytest.raises(OSError, match="TEST_SYNC"):
            publish_once(path, b"payload")
    assert path.exists() == (failure == 2)
    publish_once(path, b"payload")
    before = path.stat().st_ino
    with pytest.raises(ValueError, match="CONFLICT"):
        publish_once(path, b"variant")
    assert path.stat().st_ino == before and path.read_bytes() == b"payload"


def test_signed_full_market_reconstruction(poll, monkeypatch):
    """No synthetic replacement of the original lookup, ranked reader or reviewer checks."""
    from nacl.signing import SigningKey
    from src.ops.filegate_recovery_authority_v1 import _signed
    from src.experiments import double_play_study_originals_v2 as originals
    from src.experiments import double_play_study_trust_v1 as trust
    from src.experiments.double_play_comparison_lock_v1 import digest, sealed
    from scripts.ops.autonomy_control_v1 import originale

    x, folder, packet, m, old = poll
    profile = owner.read(x / "paper-profile.json")
    cfg = profile["ranked_config"]
    rev = profile["repository_sha"]
    ref = originals.market.observe(x, folder.name, m, None)
    snap = sources.capture(x.parent, ref)
    now = paper.ns(m.observed_unix)
    monkeypatch.setattr(paper.control.registration, "time_ns", lambda: now)
    selection = originals.assignment(cfg, x.name, 5, rev, now)
    root = x.parent.parent
    keys = {r: SigningKey.generate() for r in set(trust.ROLE.values())}
    owner_dir = root / "authority"
    inbox = root / "inbox"
    owner_dir.mkdir()
    inbox.mkdir()
    for k in ("originals", "rules"):
        (owner_dir / k).mkdir()
    directory = trust.VerifiedDirectory(
        owner_dir,
        x.parent,
        inbox,
        keys={k: bytes(v.verify_key).hex() for k, v in keys.items()},
        checkpoint=lambda k: None,
    )

    def sign(role):
        return lambda body: _signed(body, keys[role])

    rule = sealed(dict(revision=rev))
    code = rule["sha256"]
    rule_path = owner_dir / "rules" / (code + ".json")
    rule_path.write_text(json.dumps(directory.wrap("rules", code, rule, sign("mandate"))))
    program = dict(
        request=dict(instrument=m.slot.native_id),
        rule=code,
        producer=digest("producer"),
        **policy(),
    )
    key = digest(program)
    task = dict(
        step="PAPER_EVENT",
        slot=5,
        block=0,
        window=dict(data=digest("data")),
        start_ns=now - 10**9,
        end_ns=now + 5 * 10**9,
        due=True,
    )
    head = digest("head")
    ctx = dict(
        selection=sealed(dict(session=x.name)),
        original_selection=selection,
        native=sealed(dict(test_terms=dict(funding_due=m.funding_time_unix))),
    )
    ack = dict(head=head, task=task, context=ctx)
    c = SimpleNamespace(
        directory=directory, p=program, key=key, cfg=dict(revision=rev), snapshot=lambda: ack
    )
    model = dict(
        kind="OPEN",
        decision="D1",
        target="1",
        known=m.observed_unix,
        at=m.observed_unix + 1,
        expires=m.observed_unix + 2,
        guards=[],
        source=digest([ref, snap["hashes"]]),
    )
    request = dict(
        study=key,
        kind="OPEN",
        decision="D1",
        target="1",
        ref=ref,
        selection=ctx["selection"]["sha256"],
        head=head,
    )
    supplier = originale.Archive(c)
    assert supplier("frame", head, request) is None
    data = dict(ref=ref, model=model)

    def publish(payload):
        originale.publish(c, head, "frame", x.name, payload, now, sign("producer"))

    publish(data)
    publish(data)
    with pytest.raises(ValueError, match="CONFLICT"):
        publish(dict(data, model=dict(model, target="2")))
    assert supplier("frame", head, request) == model
    event = paper.point(snap, ref, "OPEN", "D1", "1", model, m.funding_time_unix)
    body = dict(
        study=key,
        parent=head,
        producer=program["producer"],
        rule=code,
        known_ns=now,
        data=dict(kind="POINT", append=event, ref=ref),
    )
    assert supplier("producer", head, dict(value=sealed(body))) == sealed(body)
    valid = originals.verify(program, directory, task, ctx, body, now)
    assert valid["bodies"] == m.source_hashes
    extra = folder / "oversized.bin"
    extra.write_bytes(bytes(program["originals"]["capture_bytes"] + 1))
    with pytest.raises(ValueError, match="CAPTURE_BYTES"):
        originals.verify(program, directory, task, ctx, body, now)
    extra.unlink()
    for changes in (dict(block=1), dict(window={}), dict(slot=4)):
        with pytest.raises(ValueError):
            originals.verify(program, directory, dict(task, **changes), ctx, body, now)
    with pytest.raises(ValueError):
        originals.verify(program, directory, task, ctx, body, task["end_ns"])
    with pytest.raises(ValueError):
        originals.verify(
            program,
            directory,
            task,
            ctx,
            dict(body, data=dict(body["data"], append=dict(event, target="2"))),
            now,
        )
    path = owner_dir / "originals" / (valid["address"] + ".json")
    saved = path.read_bytes()
    path.write_bytes(saved + b" " * program["originals"]["packet_bytes"])
    with pytest.raises(ValueError, match="PACKET_BYTES"):
        originals.verify(program, directory, task, ctx, body, now)
    path.unlink()
    with pytest.raises(FileNotFoundError):
        originals.verify(program, directory, task, ctx, body, now)
    path.write_bytes(saved + b" ")
    with pytest.raises(ValueError):
        originals.verify(program, directory, task, ctx, body, now)
    path.write_bytes(saved)
    assert originals.verify(program, directory, task, ctx, body, now) == valid


@pytest.mark.parametrize("sidecar", ["slot5-retry.json", "funding-fallback.json"])
def test_opening_control_record_is_not_a_partial_market(tmp_path, sidecar):
    from src.ops.bounded_peaktrade_system_composition_v1.slot5_originals_v2 import retain_once

    root = tmp_path.resolve() / "scheduled-706-s5-entry" / "scheduled-706-s5"
    for prior_body in (True, False):
        folder = root / ("opening-market-20261222T12345600000" + str(int(prior_body)) + "Z")
        folder.mkdir(parents=True)
        proof = folder / sidecar
        proof.write_bytes(b'{"authority":"NONE"}')
        if prior_body:
            (folder / "funding.json").write_bytes(b"partial")
            with pytest.raises(ValueError, match="INCOMPLETE"):
                with retain_once(folder):
                    pytest.fail("a control record cannot release a partial attempt")
            assert (folder / "funding.json").read_bytes() == b"partial"
        else:
            with retain_once(folder):
                pass
            assert (folder / "receipts.json").is_file()
        assert proof.read_bytes() == b'{"authority":"NONE"}'


def test_process_death_cannot_complete_partial_capture(tmp_path):
    import subprocess
    from pathlib import Path
    from src.ops.bounded_peaktrade_system_composition_v1.slot5_originals_v2 import retain_once

    root = Path(__file__).resolve().parents[2]
    folder = tmp_path.resolve() / "scheduled-205-s5-inputs"
    script = """
from pathlib import Path
import os,sys
from dataclasses import dataclass
from src.ops.bounded_peaktrade_system_composition_v1.slot5_originals_v2 import retain_once
@dataclass
class Source:
    payload: dict
with retain_once(Path(sys.argv[1])) as keep:
    keep("mark",Source({}),b"first")
    os._exit(37)
"""
    result = subprocess.run(
        [str(root / "scripts/pt"), "-B", "-c", script, str(folder)], cwd=root, timeout=30
    )
    assert result.returncode == 37
    with pytest.raises(ValueError, match="INCOMPLETE"):
        with retain_once(folder):
            pytest.fail("unsealed bytes cannot be merged with a new capture")
    assert (folder / "mark.json").read_bytes() == b"first" and not (
        folder / "receipts.json"
    ).exists()
