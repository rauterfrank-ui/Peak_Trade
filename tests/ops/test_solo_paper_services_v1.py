"""Private offline journal, published test rankings and synthetic market bytes."""

import socket
import sys
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace as NS

import pytest
from nacl.signing import SigningKey

from scripts.ops import offline_solo_roles_v1 as roles
from scripts.ops import solo_paper_v1 as services
from scripts.ops.offline_flat_originals_v1 import checked, digest, study
from scripts.ops.solo_paper_v1 import common, mandate, producer, reviewer
from src.ops.filegate_recovery_authority_v1 import _signed
from tests.ops import test_paper_archive_v1 as a
from tests.ops import test_paper_followup_selection_v1 as ranked

pytestmark = pytest.mark.usefixtures("n1_path_reservation")


def block_network(mp):
    def offline(*args, **kw):
        pytest.fail("network")

    for method in ("connect", "connect_ex"):
        mp.setattr(socket.socket, method, offline)


def publish_inputs(tmp_path, mp):
    sources = ranked.publish(tmp_path / "sources", mp)
    for path in sources.values():
        assert path.resolve().is_relative_to(tmp_path.resolve())
        path.chmod(0o700)
    start = int(ranked.clock) + 60
    mp.setattr(a, "START", start)
    slots = {}
    market = a.registration.market
    for lane, symbol, kind in [
        (2, "SOL", market.RankedPaperSlotV1),
        (5, "AKE", market.IndependentSlot5PaperV1),
    ]:
        slots[lane] = kind(
            f"LANE_{lane}",
            symbol + "-USDT-SWAP",
            f"okx_eea:linear_perpetual:{symbol}:USDT:USDT:{symbol.lower()}-usdt-swap",
            symbol,
            "USDT",
            "SWAP",
        )
    samples = a.samples

    def inputs(lane, index, *args):
        return [
            replace(x, market=a.fixture._market(0, slot=slots[lane], price=x.market.mark))
            for x in samples(lane, index, *args)
        ]

    mp.setattr(a, "samples", inputs)
    return sources, start


@pytest.fixture
def archive(tmp_path, monkeypatch):
    block_network(monkeypatch)
    with monkeypatch.context() as mp:
        sources, start = publish_inputs(tmp_path, mp)
        _, _, refs = a.build(tmp_path, mp, completed=1, revision=ranked.revision, sources=sources)
        ref = refs[0]
        preview = Path(ref["preview"])
        trust = checked(preview / "preview.json", ref["pin"])["trust"]
        receiver = a.manual.BASE / "receiver"
        run = a.manual.checked(trust["batch"]["run"], trust["revision"])
    return NS(
        root=tmp_path,
        start=start,
        trust=trust,
        receiver=receiver,
        run=run,
        preview=preview,
        pin=ref["pin"],
    )


def prepare(x, lane):
    secret = {r: SigningKey.generate() for r in roles.study.ROLES}
    keys = {r: bytes(k.verify_key).hex() for r, k in secret.items()}
    roster = roles.roster(
        owner="a" * 64,
        revision=x.run.sha,
        plan=common.plan(x.pin, 63, 63),
        keys=keys,
        programs={r: digest(r) for r in keys},
        starts=x.start - 100,
        expires=x.start + 12000,
    )
    name = x.run.session(lane)
    root = Path(x.trust["candidates"][str(lane)][0]["archive"])
    source = root / "requests" / name
    req = study.read_v1(source / "request.json")
    order = common.read(source / "release.json")["order"]
    folder = root / "capture" / digest(order)
    assert folder.resolve().is_relative_to(x.root.resolve())
    folder.chmod(0o700)
    closure = study.read_v1(folder / "closure-request.json")
    case = common.Case(roster, x.preview, x.pin, x.receiver, lane, x.run, digest(req), 63, 63)
    capture = common.Capture(digest(order), digest(closure))
    state = roles.Snapshot(
        roles.fingerprint(roster), x.run.sha, roster["plan"], roster["programs"], x.start + 1
    )

    def args(role, late=False):
        return dict(
            snapshot=lambda: replace(state, now=x.start + (130 if late else 1)),
            sign=lambda body: _signed(body, secret[role]),
        )

    return NS(
        case=case,
        capture=capture,
        folder=folder,
        args=args,
        state=state,
        req=req,
        source=source,
        closure=closure,
        order=order,
    )


def approvals(y):
    return services.assess_request(
        y.case,
        snapshot=y.args("mandate")["snapshot"],
        mandate_sign=y.args("mandate")["sign"],
        reviewer_sign=y.args("reviewer")["sign"],
    )


def flow(y):
    pair = approvals(y)
    proofs, report = services.assess_capture(
        y.case,
        y.capture,
        pair,
        snapshot=y.args("producer", True)["snapshot"],
        producer_sign=y.args("producer")["sign"],
        reviewer_sign=y.args("reviewer")["sign"],
    )
    assert report["signatures"] == digest(proofs)
    assert proofs["reviewer"]["body"]["subject"] == proofs["producer"]["body"]["subject"]
    return pair, proofs


@pytest.mark.parametrize("lane", [2, 5])
def test_roles(archive, lane):
    y = prepare(archive, lane)
    flow(y)


def snapshot_files(root):
    return {
        p.relative_to(root): (p.stat().st_ino, p.stat().st_mtime_ns, p.read_bytes())
        for p in root.rglob("*")
        if p.is_file()
    }


def cold(y, pair, proofs):
    return reviewer.readback(
        y.case, y.capture, pair, proofs, snapshot=y.args("reviewer", True)["snapshot"]
    )


def test_no_certificate_needed(archive):
    y = prepare(archive, 2)
    (y.folder / "host.json").unlink()
    before = snapshot_files(archive.root)
    pair, proofs = flow(y)
    report = cold(y, pair, proofs)
    assert report["authority"] == "NONE"
    assert report["automatic_followup"] is report["independent_custody"] is False
    assert report["evidence"]["count"] == 2
    assert report["evidence"]["elapsed"] == 64
    assert report["evidence"]["completion"] == digest(y.closure["completion"])
    assert snapshot_files(archive.root) == before
    with pytest.raises(ValueError, match="SOLO_PAIR"):
        cold(y, pair, {"producer": proofs["producer"]})
    with pytest.raises(ValueError, match="SOLO_PAIR"):
        cold(y, {"mandate": pair["mandate"]}, proofs)
    with pytest.raises(ValueError):
        cold(y, pair, dict(proofs, reviewer=pair["reviewer"]))
    with pytest.raises(ValueError, match="SOLO_ORDER"):
        (Path(archive.trust["series"]) / (y.capture.order + ".revoked")).touch()
        cold(y, pair, proofs)


def test_mandate_scope(archive):
    y = prepare(archive, 5)
    options = y.args("mandate")
    options["sign"] = lambda *_: pytest.fail("unexpected signature")
    for change in (
        dict(slot=3),
        dict(slot=True),
        dict(slot=2),
        dict(duration=60),
        dict(gap=1),
        dict(request_pin="c" * 64),
        dict(run=replace(archive.run, created=archive.start)),
        dict(preview_pin="0" * 64),
    ):
        with pytest.raises(ValueError):
            mandate.assess(replace(y.case, **change), **options)
    for at in (archive.start, archive.start + 3601):
        with pytest.raises(ValueError):
            mandate.assess(y.case, snapshot=lambda: replace(y.state, now=at), sign=options["sign"])
    for duration, gap in ((7200, 1), (True, 1), (63, False), (1, float("nan")), (30, 31)):
        with pytest.raises(ValueError, match="SOLO_PLAN"):
            common.plan(archive.pin, duration, gap)
    cfg = a.manual.host.profile_path(archive.receiver / y.order["session"])
    a.ctl.dump(cfg, dict(common.read(cfg), lane="LANE_2"))
    with pytest.raises(ValueError, match="SOLO_PROFILE"):
        mandate.assess(y.case, **options)


def test_withdraw_in_flight(archive):
    y = prepare(archive, 2)
    options = y.args("mandate")
    for step in (0, 1, 2, 3):
        states = iter([y.state] * step + [replace(y.state, active_pin=None)])
        with pytest.raises(ValueError, match="SOLO_WITHDRAWN"):
            mandate.assess(y.case, snapshot=lambda: next(states), sign=options["sign"])
    with pytest.raises(ValueError, match="SOLO_CLOCK"):
        states = iter([y.state, replace(y.state, now=archive.start)])
        mandate.assess(y.case, snapshot=lambda: next(states), sign=options["sign"])

    def change(body):
        proof = options["sign"](body)
        (y.source / "request.json").unlink()
        return proof

    with pytest.raises(FileNotFoundError):
        mandate.assess(y.case, snapshot=options["snapshot"], sign=change)


def test_wrong_signatures(archive):
    y = prepare(archive, 2)
    with pytest.raises(ValueError, match="FILEGATE_SIGNATURE"):
        mandate.assess(y.case, **y.args("producer"))
    pair, proofs = flow(y)
    for proof in [
        pair["reviewer"],
        proofs["producer"],
        prepare(archive, 5).args("mandate")["sign"](pair["mandate"]["body"]),
    ]:
        with pytest.raises(ValueError):
            reviewer.assess(y.case, proof, **y.args("reviewer"))
    for at in (archive.start, archive.start + 3):
        early = y.args("mandate")["sign"](dict(pair["mandate"]["body"], at=at))
        with pytest.raises(ValueError, match="SOLO_SEQUENCE"):
            producer.document(
                y.case, y.capture, dict(pair, mandate=early), **y.args("producer", True)
            )
    for edit in (dict(at=archive.start + 1), dict(at=archive.start + 131), dict(subject="d" * 64)):
        signed = y.args("producer")["sign"](dict(proofs["producer"]["body"], **edit))
        with pytest.raises(ValueError):
            reviewer.confirm(y.case, y.capture, pair, signed, **y.args("reviewer", True))


def rewrite(path, body):
    path.unlink()
    return a.retain(path, body)


def test_fresh_signatures_cannot_move_start(archive):
    y = prepare(archive, 5)
    pair, proofs = flow(y)
    result = cold(y, pair, proofs)["evidence"]
    start = dict(y.closure["start"], result=y.closure["results"][1])
    rewrite(y.folder / "write-start.json", start)
    pin = rewrite(y.folder / "closure-request.json", dict(y.closure, start=start))
    capture = replace(y.capture, closure=pin)
    forged = y.args("producer")["sign"](
        dict(proofs["producer"]["body"], subject=digest(dict(result, closure=pin)))
    )
    with pytest.raises(ValueError, match="START_RESULT"):
        producer.document(y.case, capture, pair, **y.args("producer", True))
    with pytest.raises(ValueError, match="SOLO_FIRST"):
        reviewer.confirm(y.case, capture, pair, forged, **y.args("reviewer", True))


def test_rebuild_ignores_producer_totals(archive, monkeypatch):
    y = prepare(archive, 2)
    pair, proofs = flow(y)
    # The reviewer reconstructs the source bytes without the producer's reverse walk.
    with monkeypatch.context() as mp:
        mp.setattr(a.s, "_points", lambda *_: pytest.fail("producer called"))
        assert cold(y, pair, proofs)["evidence"]["count"] == 2
    path = y.folder / "1.packet"
    packet = study.read_v1(path)
    packet["point"]["mark"] = "999"
    head = rewrite(path, packet)
    result = study.read_v1(y.folder / "1.result")
    original = study.read_v1(y.folder / "1.input")
    original["market"]["mark"] = "999"
    result["input"] = rewrite(y.folder / "1.input", original)
    result["packet"] = head
    y.closure["results"][1] = rewrite(y.folder / "1.result", result)
    y.closure["completion"]["head"] = head
    pin = rewrite(y.folder / "closure-request.json", y.closure)
    y.capture = replace(y.capture, closure=pin)
    p = producer.document(y.case, y.capture, pair, **y.args("producer", True))
    with pytest.raises(ValueError, match="REBUILD"):
        reviewer.confirm(y.case, y.capture, pair, p, **y.args("reviewer", True))


@pytest.mark.parametrize(
    "damage,reason",
    [
        ("count", "INVENTORY"),
        ("clock", "GAP"),
        ("side_effect", "OBSERVATION"),
        ("sequence", "CHAIN"),
        ("lost", "INVENTORY"),
        ("tail", "INVENTORY"),
        ("end", "END"),
        ("head", "HEAD"),
        ("window", "WINDOW"),
    ],
)
def test_bad_original(archive, damage, reason):
    y = prepare(archive, 2)
    pair, proofs = flow(y)
    body = y.closure
    if damage == "count":
        body["completion"]["count"] -= 1
    elif damage == "clock":
        body["end_mono"] -= 2
    elif damage == "side_effect":
        path = y.folder / "1.result"
        event = study.read_v1(path)
        event["result"]["orders_sent"] = 1
        body["results"][1] = rewrite(path, event)
    elif damage == "sequence":
        path = y.folder / "1.result"
        event = study.read_v1(path)
        body["results"][1] = rewrite(path, dict(event, previous="0" * 64))
    elif damage == "lost":
        (y.folder / "0.input").unlink()
    elif damage == "tail":
        (y.folder / "2.packet").touch()
    elif damage == "end":
        body["completion"]["at"] = archive.start + 131
    elif damage == "head":
        body["completion"]["head"] = "0" * 64
    elif damage == "window":
        body["window"]["duration_seconds"] -= 1
    pin = rewrite(y.folder / "closure-request.json", body)
    capture = replace(y.capture, closure=pin)
    with pytest.raises(ValueError, match="SOLO_" + reason):
        reviewer.confirm(y.case, capture, pair, proofs["producer"], **y.args("reviewer", True))


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS keychain integration")
def test_three_macos_signers(archive):
    from tempfile import TemporaryDirectory

    from tests.ops import test_offline_solo_roles_v1 as store

    def exercise(keys, programs, invoke):
        y = prepare(archive, 5)
        record = dict(y.case.roster, keys=keys, programs=programs())
        y.case = replace(y.case, roster=record)

        def args(role, late=False):
            def snapshot():
                return replace(
                    y.state,
                    active_pin=roles.fingerprint(record),
                    programs=programs(),
                    now=archive.start + (130 if late else 1),
                )

            def sign(body):
                assert body["role"] == role
                data = "\n".join([body["profile"], body["subject"], body["stage"], str(body["at"])])
                return dict(body=body, signature=invoke(role, "decision", role, data))

            return dict(sign=sign, snapshot=snapshot)

        y.args = args
        pair, proofs = flow(y)
        report = cold(y, pair, proofs)
        assert report["profile"] == roles.fingerprint(record)
        assert report["authority"] == "NONE"

    before = store._preferences()
    try:
        with TemporaryDirectory(prefix="pt-solo-test-") as root:
            store._probe(Path(root).resolve(), exercise)
    finally:
        assert store._preferences() == before


def test_deadline_and_revocation_at_readback(archive):
    y = prepare(archive, 5)
    pair, proofs = flow(y)
    late = y.args("reviewer", True)["snapshot"]()
    for stop in (replace(late, active_pin=None), replace(late, now=archive.trust["review_at"])):
        states = iter([late, stop])
        with pytest.raises(ValueError, match="SOLO_(CLOCK|WITHDRAWN)"):
            reviewer.readback(y.case, y.capture, pair, proofs, snapshot=lambda: next(states))
    states = iter([y.state, replace(y.state, now=archive.start + 3601)])
    with pytest.raises(ValueError, match="SOLO_EXPIRED"):
        mandate.assess(y.case, snapshot=lambda: next(states), sign=lambda *_: pytest.fail("signed"))


def test_foreign_account(archive):
    y = prepare(archive, 2)
    pair = approvals(y)
    path = y.folder / "1.result"
    event = study.read_v1(path)
    event["account"] = study.read_v1(prepare(archive, 5).folder / "1.result")["account"]
    y.closure["results"][1] = rewrite(path, event)
    pin = rewrite(y.folder / "closure-request.json", y.closure)
    with pytest.raises(ValueError, match="SOLO_OBSERVATION"):
        producer.document(y.case, replace(y.capture, closure=pin), pair, **y.args("producer", True))
