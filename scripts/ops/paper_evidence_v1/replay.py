"""Reconstruct packets only from a certified host archive, without transport access."""

from dataclasses import replace
from hashlib import sha256
from scripts.ops import offline_paper_study_v1 as study
from scripts.ops.offline_flat_originals_v1 import checked, digest, require, workspace, Sample
from . import audit, series


def window(folder, release):
    o = release.order
    from scripts.ops.offline_flat_originals_v1 import study as files

    cert = files.read_v1(folder / "host.json")
    body = checked(folder / "closure-request.json", cert["request"])
    end = body["completion"]
    roles = ("producer", "reviewer")
    study._signed(release.keys, cert["signatures"], roles, body)
    study._signed(release.keys, cert["end_signatures"], roles, end)
    require(
        body["order"] == cert["order"] == digest(o)
        and body["authority"] == "NONE"
        and end == study.completion(o, end["head"], end["count"], end["at"])
        and release.current(end["at"]),
        "ORDER",
    )
    start = body["start"]
    checked(folder / "write-start.json", digest(start))
    points, first = study._points(folder, end)
    require(digest(points) == cert["points"], "RESULTS")
    audit.read_results(folder, o, body, points)
    actual = series.paper_coverage(
        o, body["window"], first, start, end["at"], body["end_mono"], [p["booked"] for p in points]
    )
    require(actual == body["audit"] and actual["covered"], "INCOMPLETE")
    return dict(start=start["wall"], end=end, points=digest(points), request=cert["request"])


def rebuild(row, slot, policy, previous, session):
    from src.ops.opening_funding_ws_v1 import restore_receipt
    from src.ops.bounded_peaktrade_system_composition_v1.zkp_paper_market_v1 import (
        bind_zkp_paper_market_v1,
    )
    from src.ops.bounded_peaktrade_system_composition_v1.slot2_paper_funding_v1 import (
        FundingGet,
        FundingSelection,
    )

    point = row["point"]
    raw = {k: bytes.fromhex(v) for k, v in row["bodies"].items()}
    current = raw.pop("funding_current", None)

    def receipt(name, meta, body):
        require(sha256(body).hexdigest() == meta["body_sha256"], "BODY")
        return restore_receipt(name, {k: v for k, v in meta.items() if k != "payload"}, body)

    receipts = {k: receipt(k, v, raw[k]) for k, v in point["receipts"].items()}
    market = bind_zkp_paper_market_v1(
        receipts,
        policy=policy,
        observed_unix=row["received"],
        slot=slot,
        original_bodies=raw,
        previous_market=previous,
    )
    if current is not None:
        now = receipt("funding", row["funding_receipt"], current)
        selection = FundingSelection(
            session,
            slot.native_id,
            FundingGet(now, current),
            FundingGet(receipts["funding"], raw["funding"]),
        )
        selection.validate(slot, row["received"], receipts["mark"].pretrade_decision_id)
        market = replace(market, funding_selection=selection)
    sample = Sample(market, point["reviewed"], point["booked"])
    require(sample.evidence() == point and study._raw(sample, "PUBLIC") == row["bodies"], "REBUILD")
    return sample


def packets(root, release, certificate, slot, policy, account_root):
    workspace(root)
    o = release.order
    require(o["source"] == "PUBLIC" and o["lane"] == slot.lane_id, "LANE")
    folder = root / "capture" / digest(o)
    cert = checked(folder / "host.json", certificate)
    require(
        audit.certify(
            root,
            release,
            cert["request"],
            signatures=cert["signatures"],
            end_signatures=cert["end_signatures"],
            account_root=account_root,
        )
        == certificate,
        "CERTIFICATE",
    )
    end = window(folder, release)["end"]
    from scripts.ops.offline_flat_originals_v1 import study as files

    previous = None
    head = digest(o)
    for i in range(end["count"]):
        row = files.read_v1(folder / f"{i}.packet")
        require(row["sequence"] == i and row["previous"] == head, "SEQUENCE")
        head = digest(row)
        if row["point"] is None:
            yield study.Packet(
                i,
                row["received"],
                None,
                row["rejection"],
                tuple(bytes.fromhex(b) for b in row["bodies"]),
            )
        else:
            sample = rebuild(row, slot, policy, previous, o["session"])
            previous = sample.market
            yield study.Packet(i, row["received"], sample)
    require(head == end["head"], "HEAD")
    yield study.End(end["at"], cert["end_signatures"])


def evaluate(root, plan_key, training, holdout):
    """Cold evaluation of one complete preregistered lane, without scheduling."""
    plan = checked(root / "plan.json", plan_key)
    require(
        set(training) == set(plan["development"])
        and set(holdout) == set(plan["comparison"] + plan["replication"]),
        "CALENDAR",
    )
    batches = {name: (args["release"], packets(root, **args)) for name, args in training.items()}
    lineage = study.develop(root, plan_key, batches)
    releases, results, certificates = {}, {}, {}
    for name in plan["comparison"] + plan["replication"]:
        args = holdout[name]
        release = args["release"]
        releases[name] = release
        certificates[name] = args["certificate"]
        from scripts.ops.scheduled_test_slots_v1.host import profile_path
        import json

        profile = profile_path(args["account_root"])
        require(profile.resolve() == profile and profile.stat().st_nlink == 1, "PROFILE")
        assignments = [json.loads(profile.read_bytes())]
        results[name] = {
            arm: study.drive(
                root,
                plan_key,
                lineage["development"],
                name,
                packets(root, **args),
                release=release,
                assignments=assignments,
                arm=arm,
            )
            for arm in study.ARMS
        }
    return audit.assess(root, plan_key, lineage["development"], releases, results, certificates)


def observation(root, release, certificate, account_root, entry):
    """One certified development session. No model fit or enrollment."""
    from .registration import reconstruct

    o = release.order
    binding = reconstruct(entry)
    require(o["arm"] == "wait" and o["development"] is None and entry["plan"] == o["plan"], "PHASE")
    feed = packets(root, release, certificate, binding.slot, binding.policy, account_root)
    stream, samples, link = study.collect_one(root, o["plan"], o["session"], release, feed)
    export = checked(stream.directory / "export.json", digest(link))
    decision = checked(stream.directory / "decision.json", link["decision"])
    require(
        decision["action"] == "OBSERVE"
        and decision["point"] == samples[0].evidence()
        and export["source"] == study.tape_key(o["session"], samples)
        and export["seal"] == stream.seal
        and export["order"] == digest(o),
        "ATTRIBUTION",
    )
    plan = checked(root / "plan.json", o["plan"])
    receipt, timing = study.originals.observation_from_points(
        plan, o["session"], [s.evidence() for s in samples]
    )
    require(digest(receipt["row"]) == digest(export["row"]), "ATTRIBUTION")
    extra = {}
    if "observation_pair" in o:
        from .walkforward import verify_input

        extra["forecast"] = verify_input(
            root, plan, release, samples[0], stream.directory, certificate
        )
    return dict(
        **extra,
        status=receipt["status"],
        timing=timing,
        export=digest(export),
        decision=link["decision"],
        source=link["source"],
        row=receipt["row"],
        trained=False,
        authority="NONE",
    )
