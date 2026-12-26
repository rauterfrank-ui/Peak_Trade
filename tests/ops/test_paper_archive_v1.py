"""Synthetic public-format archives only. No transport, service or operating journal."""

from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
import time

import pytest

from scripts.ops import offline_paper_study_v1 as s
from scripts.ops.offline_flat_originals_v1 import checked, digest, retain
from scripts.ops.offline_flat_paper_v1 import Arm
from scripts.ops.paper_evidence_v1 import (
    archive,
    audit,
    calendar,
    handover,
    host,
    maintenance,
    registration,
    scope,
    series,
    supervisor,
)
from scripts.ops.scheduled_test_slots_v1 import manual, shadow_evidence
from src.ops import ranked_slot_run_source_v1 as ranked
from src.ops.filegate_recovery_authority_v1 import _signed
from tests.ops.test_paper_delivery_v1 import generation
from tests.ops.test_paper_measurement_window_v1 import write_shadow
from tests.ops.test_paper_feedback_v1 import D, fixture, samples

START = fixture.C1
ctl = scope.ctl


def sign(keys, value, roles=("mandate", "reviewer")):
    return {k: _signed(dict(value, role=k), keys[k]) for k in roles}


def capture(trust, facts, keys, index, monkeypatch, *, pair=None):
    lane = facts["slot"]
    name = facts["session"]
    entry = trust["candidates"][str(lane)][0]
    root = Path(entry["archive"])
    folder = root / "requests" / name
    batch = trust["batch"]
    request = retain(
        folder / "request.json",
        dict(
            requested=batch["opens"] + 1,
            facts={k: v for k, v in facts.items() if k not in ("dispatch", "job")},
            plan=entry["plan"],
            journal=series.anchor(facts),
            batch=batch,
            authority="NONE",
        ),
    )
    order = dict(
        schema="offline_paper_collection.v1",
        authority="NONE",
        source="PUBLIC",
        revision=trust["revision"],
        batch=batch,
        run=batch["run"],
        keys=digest(trust["keys"]),
        receiver_sha256=trust["receiver_sha256"],
        plan=entry["plan"],
        lane=f"LANE_{lane}",
        request=request,
        journal=series.anchor(facts),
        assignments=facts["assignments"],
        session=name,
        issued=batch["opens"] + 2,
        expires=batch["expires"],
        arm="wait",
        development=None,
        duration=63,
        gap=63,
    )
    if pair is not None:
        order["observation_pair"] = pair
    ctl.dump(folder / "release.json", dict(order=order, signatures=sign(keys, order)))
    return capture_issued(trust, facts, keys, index, monkeypatch)


def capture_issued(trust, facts, keys, index, monkeypatch):
    root, release, pin, account = freeze_issued(trust, facts, index, monkeypatch)
    body = checked(root / "capture" / digest(release.order) / "closure-request.json", pin)
    roles = ("producer", "reviewer")
    return audit.certify(
        root,
        release,
        pin,
        signatures=sign(keys, body, roles),
        end_signatures=sign(keys, body["completion"], roles),
        account_root=account,
    )


def freeze_issued(trust, facts, index, monkeypatch):
    lane, name, batch = facts["slot"], facts["session"], trust["batch"]
    entry = trust["candidates"][str(lane)][0]
    root, release = scope.read_order(trust, facts, cold=True)
    order = release.order
    plan = checked(root / "plan.json", entry["plan"])
    stream = s.Stream(root, plan, name, (), release)
    account = manual.BASE / "receiver" / name
    cap = host.Capture.__new__(host.Capture)
    cap.__dict__.update(
        root=root,
        plan=plan,
        stream=stream,
        host_root=account,
        key=digest(order),
        start=None,
        pending=None,
        failed=False,
        frozen=False,
        readbacks=[],
        sequences=[],
        name=name,
        release=release,
        model=None,
        model_digest=digest(None),
        check=lambda: None,
        validate=lambda *_: None,
    )
    wall = batch["opens"]
    prices = [
        v.market.mark for v in samples(lane, index, 1 if plan["target"]["side"] == "BUY" else -1)
    ]
    with monkeypatch.context() as patch:
        patch.setattr(host, "time", lambda: wall)
        patch.setattr(time, "monotonic", lambda: wall)
        patch.setattr(fixture, "C1", batch["opens"])
        for n, price in enumerate(prices):
            rs, policy, now = fixture._observations(
                n * 31,
                slot=registration.reconstruct(entry).slot,
                price=price,
                funding_cut=batch["opens"] + 1200,
            )
            # Simulate the transport boundary with generated JSON and test-only IDs.
            rs = {
                k: replace(
                    r,
                    transport_class="FULL_CORE_PRODUCTIVE_READ_ONLY_GET_V1",
                    pretrade_decision_id=f"synthetic-{name}-{n}",
                )
                for k, r in rs.items()
            }
            bodies = {k: json.dumps(r.payload).encode() for k, r in rs.items()}
            market = fixture.bind_zkp_paper_market_v1(
                rs,
                policy=policy,
                observed_unix=now,
                slot=registration.reconstruct(entry).slot,
                original_bodies=bodies,
            )
            if not n:
                arm = Arm(root / "simulation" / name, name, plan, market, None)
                ctl.dump(account / "window.json", dict(started_at=now, duration_seconds=7200))
            wall = now + 0.06
            cap.before(arm.session, market, now + 0.05)
            result = dict(status="EVALUATED")
            path = account / f"{n}.json"
            ctl.dump(path, result)
            cap.after(market, now + 0.05, path, result, arm.account.to_durable_dict())
        wall += 2
        pin = cap.freeze()
    return root, release, pin, account


def build(
    tmp_path,
    monkeypatch,
    *,
    lag=3,
    revision=None,
    market=None,
    side="BUY",
    completed=None,
    on_preview=None,
    forecasts=None,
    sources=None,
):
    keys = {}
    template = generation(tmp_path, signers=keys, short=False)
    template.pop("signatures")
    template["checkout"] = str(tmp_path / "checkout")
    if revision:
        template["revision"] = template["batch"]["revision"] = revision
    rev = template["revision"]
    phases = calendar.calendar(rev, **template["calendar"])
    for lane, names in phases.items():
        folder = tmp_path / f"archive-{lane}"
        folder.mkdir(mode=0o700)
        m = (
            market
            if market and market.slot.lane_id == f"LANE_{lane}"
            else samples(int(lane), 0)[0].market
        )
        plan = s.originals.register(
            m,
            revision=rev,
            side=side,
            minutes=1,
            registered=START - 10,
            holdout=START + 12000 * len(names["development"]) + 1000,
            max_lag=lag,
            limit=D(100),
            minimum_delta=D(0),
            max_drawdown=D(1),
            uncertainty=D(2),
            **names,
        )
        template["candidates"][lane] = [
            registration.candidate(folder, retain(folder / "plan.json", plan), m)
        ]
    for k in ("receiver", "directory", "learning"):
        folder = tmp_path / k
        folder.mkdir(mode=0o700)
        monkeypatch.setattr(ctl, k, folder)
    monkeypatch.setattr(manual, "BASE", ctl.receiver)
    monkeypatch.setattr(maintenance, "stopped", lambda: None)
    monkeypatch.setattr(s, "check_installation", lambda *a: None)
    monkeypatch.setattr(scope, "check_run", lambda *a: trust)
    monkeypatch.setattr(supervisor, "audit_handoff", lambda *a: "synthetic")
    monkeypatch.setattr(manual.host, "read_completion", lambda *a: "DONE")
    monkeypatch.setattr(shadow_evidence, "shadow_evidence", lambda path, slot: path / "shadow")
    real_selection = ranked.read_ranked_paper_slot_v1

    def selection(cfg):
        if "paper_entry_admission" in cfg:
            return real_selection(cfg)
        candidate = template["candidates"][cfg["lane"][-1]][0]
        return None, registration.reconstruct(candidate).slot

    if sources is None:
        monkeypatch.setattr(ranked, "read_ranked_paper_slot_v1", selection)
    now = START - 1
    monkeypatch.setattr(time, "time", lambda: now)
    journal = manual.Journal(ctl.receiver / "receiver")
    journal.initialize(3600)
    refs = []
    for i, key in enumerate(template["calendar"]["development"]):
        start = START + 12000 * i
        batch = dict(
            template["batch"],
            key=key,
            run=calendar.reserved(key, rev),
            opens=start,
            expires=start + 11000,
        )
        body = dict(template, batch=batch, review_at=start + 11061, shutdown=start + 11060)
        for k in ("series", "preview", "supervisor"):
            p = tmp_path / f"{k}-{i}"
            p.mkdir(mode=0o700)
            body[k] = str(p)
        trust = dict(body, signatures=sign(keys, body))
        pin = calendar.stage(Path(trust["preview"]), trust, trust["package"], anchors=trust["keys"])
        if on_preview and i:
            on_preview(refs, Path(trust["preview"]), pin, trust, keys)
        if i == completed:
            break
        now = start + (3 if sources is None else 1)
        with journal.transaction() as db:
            manual._request(db, journal, key, rev, True)
        run = manual.checked(batch["run"], rev)
        root = Path(trust["series"])
        certs = {}
        for slot in (1, 2, 4, 5):
            name = run.session(slot)
            path = journal.root / name
            path.mkdir()
            ctl.dump(path / "closeout.json", dict(session=name))
            cfg = dict(
                session_id=name,
                lane=f"LANE_{slot}",
                authority="NONE",
                n5_source=dict(repository_sha=rev),
            )
            if sources is not None and slot in (2, 5):
                cfg = manual.host.selection(run, slot, sources)
            profile = manual.host.profile_path(path)
            profile.parent.mkdir(parents=True)
            ctl.dump(profile, cfg)
            binding = dict(
                config=cfg, profile_digest=manual.host.verify_profile(profile, cfg), dispatch_at=now
            )
            journal.change(run, slot, "QUEUED", "PREPARING")
            journal.change(run, slot, "PREPARING", "STARTING", binding=binding)
            facts = series.journal(run.id, rev, slot)
            series.claim(root, batch, facts, now)
            if slot in (2, 5):
                pair = forecasts.get((i, str(slot))) if forecasts else None
                certs[str(slot)] = capture(trust, facts, keys, i, monkeypatch, pair=pair)
            else:
                (path / "shadow").mkdir()
                write_shadow(path / "shadow", facts)
            now += 1
            journal.change(run, slot, "STARTING", "RETURNED", reason="DONE")
        now = trust["review_at"]
        markers = handover.markers(trust)
        (root / "shutdown").mkdir()
        for k, v in markers.items():
            ctl.save(root / "shutdown" / k, v)
        retain(
            root / "shutdown.json",
            dict(
                inventory=calendar.close(root, batch),
                markers={k: sha256(v).hexdigest() for k, v in markers.items()},
                series=digest(trust),
                authority="NONE",
                automatic_followup=False,
            ),
        )
        review = calendar.review(trust, certs, anchors=trust["keys"], preview_pin=pin)
        slots = checked(root / "review.json", review)["slots"]
        assert set(slots) == {"1", "2", "4", "5"} and all(
            row["terminal"] == "DONE" for row in slots.values()
        )
        for label in ("2", "5"):
            learning = slots[label]["learning"]
            timing = learning["timing"]
            assert timing["start"] < slots[label]["start"]
            assert timing["due"] == timing["start"] + 60
            if learning["status"] == "MEASURED":
                assert timing["reason"] is None
                assert timing["observation"]["index"] == 1
                assert timing["observation"]["known"] == learning["row"]["known"]
                assert timing["observation"]["lag_seconds"] == 2
        for label in ("1", "4"):
            row = slots[label]
            assert row["first_received"] == row["start"] + 2 and row["last_received"] == row["end"]
            assert row["max_gap"] == 2 and row["after_window"] == 1
        refs.append(dict(preview=trust["preview"], pin=pin, review=review))
    return template, keys, refs


def test_development(tmp_path, monkeypatch):
    template, keys, refs = build(tmp_path, monkeypatch)
    for lane in (2, 5):
        output = tmp_path / f"result-{lane}"
        output.mkdir(mode=0o700)
        entry = template["candidates"][str(lane)][0]
        source = Path(entry["archive"])
        assert not (source / "development.json").exists()
        args = (output, lane, entry["plan"], refs)
        kw = dict(anchors=template["keys"], signatures=sign(keys, archive.request(*args)))
        with pytest.raises(ValueError, match="SIGNATURE_SCOPE"):
            archive.develop(*args[:-1], refs[::-1], **kw)
        with pytest.raises(ValueError, match="ROLES"):
            archive.develop(*args, anchors=template["keys"], signatures={})
        assert not list(output.iterdir())
        if lane == 2:

            def interrupt(path, value):
                if path.name == "result.json":
                    raise InterruptedError
                return retain(path, value)

            with monkeypatch.context() as patch:
                patch.setattr(archive, "retain", interrupt)
                with pytest.raises(InterruptedError):
                    archive.develop(*args, **kw)
            assert not (output / "result.json").exists()
            assert len(list(output.glob("*.model"))) == 2
        pin = archive.develop(*args, **kw)
        result = checked(output / "result.json", pin)
        assert result["authority"] == "NONE" and result["automatic_followup"] is False
        assert not (source / "development.json").exists() and not list(source.glob("*.model"))
        assert not list(output.glob("*.lineage"))
        assert len(result["history"]) == 3
        assert [x["session"] for x in result["history"]] == checked(
            source / "plan.json", entry["plan"]
        )["development"]
        assert len(list(output.glob("*.model"))) == 2
        a, b = s.originals.models(output, entry["plan"], result["development"])
        assert result["versions"] == [a["version"], b["version"]]
        assert b["versions"][-1]["parent"] == a["version"]
        returns = []
        for i in range(3):
            first, last = samples(lane, i)
            returns.append(float(last.market.mark / first.market.mark - 1))
        for count, estimate in enumerate(result["estimates"], 2):
            assert estimate["count"] == count
            assert estimate["gross"] == pytest.approx(sum(returns[:count]) / count)
        assert result["estimates"][0]["gross"] > 0 > result["estimates"][1]["gross"]
        assert archive.develop(*args, **kw) == pin
        model = output / (a["version"] + ".model")
        model.unlink()
        with pytest.raises(FileNotFoundError):
            archive.develop(*args, **kw)
        assert not model.exists()


def test_refusals(tmp_path, monkeypatch):
    template, keys, refs = build(tmp_path, monkeypatch)
    output = tmp_path / "result"
    output.mkdir(mode=0o700)
    entry = template["candidates"]["2"][0]
    source = Path(entry["archive"])
    plan = checked(source / "plan.json", entry["plan"])
    name = plan["development"][0]

    def run(folder=output, items=refs, lane=2):
        args = (folder, lane, entry["plan"], items)
        return archive.develop(
            *args, anchors=template["keys"], signatures=sign(keys, archive.request(*args))
        )

    for items, reason in [
        (refs[:2], "DESIGN"),
        (refs[::-1], "PHASE"),
        (refs + [refs[0]], "INVENTORY"),
        ([refs[0], refs[0], refs[2]], "PHASE"),
        ([dict(refs[0], review=refs[1]["review"]), *refs[1:]], "ANCHOR"),
    ]:
        with pytest.raises(ValueError, match=reason):
            run(items=items)
    with pytest.raises(ValueError, match="MEASUREMENT"):
        run(lane=5)
    with pytest.raises(ValueError, match="OVERLAP"):
        run(folder=source)
    with monkeypatch.context() as patch:
        patch.setattr(maintenance, "stopped", lambda: s.originals.require(False, "ACTIVE"))
        with pytest.raises(ValueError, match="ACTIVE"):
            run()
    packet = source / "requests" / name / "release.json"
    order = json.loads(packet.read_bytes())["order"]
    revoked = tmp_path / "series-0" / (digest(order) + ".revoked")
    revoked.touch()
    with pytest.raises(ValueError, match="ORDER"):
        run()
    revoked.unlink()
    profile = manual.host.profile_path(manual.BASE / "receiver" / name)
    saved = profile.read_bytes()
    ctl.dump(profile, dict(json.loads(saved), session_id="wrong"))
    with pytest.raises(ValueError, match="PROFILE"):
        run()
    ctl.save(profile, saved)
    for path in (
        source / (name + ".observation"),
        source / "capture" / digest(order) / "decision.json",
        tmp_path / "series-0" / "inventory.json",
        tmp_path / "series-0" / "review.json",
    ):
        saved = path.read_bytes()
        path.unlink()
        with pytest.raises(FileNotFoundError):
            run()
        assert not path.exists()
        path.write_bytes(saved)
    raw = source / "capture" / digest(order) / "0.packet"
    saved = raw.read_bytes()
    raw.write_text('{"body":{},"sha256":"bad"}')
    with pytest.raises(ValueError, match="DIGEST"):
        run()
    raw.write_bytes(saved)
    assert not list(output.iterdir())
    original = s.originals.develop

    def late(*args, **kwargs):
        pin = original(*args, **kwargs)
        revoked.touch()
        return pin

    monkeypatch.setattr(s.originals, "develop", late)
    with pytest.raises(ValueError, match="REVOKED"):
        run()
    assert not (output / "result.json").exists()


def test_late_measurement_cannot_seed_development(tmp_path, monkeypatch):
    template, keys, refs = build(tmp_path, monkeypatch, lag=0)
    review = checked(tmp_path / "series-0" / "review.json", refs[0]["review"])
    output = tmp_path / "result"
    output.mkdir(mode=0o700)
    for lane in (2, 5):
        learning = review["slots"][str(lane)]["learning"]
        assert learning["status"] == "UNMEASURED" and learning["row"] is None
        assert learning["timing"]["observation"] is None and learning["timing"]["reason"] == "LATE"
        args = (output, lane, template["candidates"][str(lane)][0]["plan"], refs)
        with pytest.raises(ValueError, match="MEASUREMENT"):
            archive.develop(
                *args, anchors=template["keys"], signatures=sign(keys, archive.request(*args))
            )
    assert not list(output.iterdir())


def test_readback_never_publishes(tmp_path):
    p = tmp_path / "evidence"
    with s.originals.verify_existing():
        with s.originals.verify_existing(), pytest.raises(FileNotFoundError):
            retain(p, {"a": 1})
        with pytest.raises(FileNotFoundError):
            retain(p, {"a": 1})
    pin = retain(p, {"a": 1})
    with s.originals.verify_existing():
        assert retain(p, {"a": 1}) == pin
        with pytest.raises(ValueError, match="ANCHOR"):
            retain(p, {"a": True})
