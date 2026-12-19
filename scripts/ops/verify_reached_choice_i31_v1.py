"""I31. Rebuild the historical REOPEN decisions offline, with no scheduler or store writes."""

import argparse
from decimal import Context, Decimal as D, localcontext
import gzip
from hashlib import sha256
import json
from pathlib import Path
from time import time_ns
from types import SimpleNamespace

from scripts.ops import prepare_double_play_acceptance_v1 as acceptance
from scripts.ops import prepare_double_play_forecast_loop_v1 as archive
from scripts.ops import prepare_double_play_paths_v1 as accounts
from scripts.ops import prepare_double_play_test_recovery_v1 as recovery
from src.experiments import double_play_reached_choice_v1 as study
from src.experiments.double_play_comparison_lock_v1 import digest, policy_bytes, read, sealed
from src.experiments.double_play_reached_choice_v1 import require

ACCOUNTS = "c6ca7d90698acd9942411799770c5ba034f8110b6a94406f86b2157e4a66ac34"
I33_REPLAY = "bfb6499fb0544d61569e120e1c044a2667ad3912be6bb47eba5111a6f08f7f8b"


def _packet(root, pattern):
    (path,) = root.glob(pattern)
    require(path.is_file() and path.resolve() == path, "SOURCE")
    raw = path.read_bytes()
    packet = json.loads(gzip.decompress(raw) if path.suffix == ".gz" else raw)
    require(set(packet) == {"body", "sha256"}, "ENVELOPE")
    return packet


def _registration(root):
    def load(key, prefix):
        return read(_packet(root, prefix + "*.json"), acceptance.PINS[key])

    before = load("I12", "I12-Vorpruefung-")
    draft = read(
        load("I07", "I07-Voranmeldung-")["drafts"]["REOPEN"], before["drafts"]["REOPEN"]["pin"]
    )
    protocol = draft["protocol"]
    packet = _packet(root, "I14-Testwechsel-*.json")
    history = read(packet, recovery.I14_PACKET)
    replay = recovery.prepare(root)
    checked = recovery.verify_reference(packet, replay)
    # I32 consumes the I33 receipt. Only after full current verification, restore
    # the plan's original source map and authenticate the entire I33 result.
    historical = dict(replay["body"], plan=history["plan"])
    require(digest(historical) == I33_REPLAY, "I33_REPLAY")
    require(
        before["inputs"]["I07"] == acceptance.PINS["I07"]
        and draft["order"] is None
        and draft["status"] == "WAIT_NEW_INDEPENDENT_REGISTRATION"
        and protocol["question"] == "REOPEN"
        and protocol["source11"] == archive.PLAN
        and protocol["source24"] == before["inputs"]["24"]
        and protocol["change"]["hypothesis"] == study.loop.model.reopening._hypothesis()
        and protocol["unresolved"] == before["unresolved"] == history["unresolved"]
        and before["registered_pairs"]
        == before["registered_measurements"]
        == history["registered_pairs"]
        == 0
        and history["permission"]
        is history["reference_change"]
        is history["first_decision"]
        is None
        and history["inputs"]["I12"] == acceptance.PINS["I12"]
        and history["status"] == "WAIT_FOR_REGISTERED_SHADOW_1",
        "REGISTRATION",
    )
    return history, dict(
        protocol=digest(protocol),
        draft=digest(draft),
        status=history["status"],
        registered_pairs=history["registered_pairs"],
        unresolved=sorted(protocol["unresolved"]),
        generation_change=history["reference_change"],
        first_decision=history["first_decision"],
        readback=dict(checked, replay_sha256=I33_REPLAY),
    )


def _identity(pair, reference, measurement):
    require(
        reference["session"] == measurement["session"] == pair["split"]["session"]
        and pair["split"]["revision"] == measurement["revision"]
        and reference["instrument"] == measurement["instrument"]
        and reference["currency"] == measurement["currency"]
        and reference["proposal"] is None
        and reference["decision"] == "WAIT",
        "REFERENCE",
    )
    for role in ("baseline", "candidate"):
        arm = pair["arms"][role]
        saved = reference["arms"][role]
        require(
            saved["experiment"] == arm["experiment_id"] == measurement["registration"][role]
            and saved["parameters"] == digest(arm["parameters"])
            and arm["parameters"]["question"] == reference["question"]
            and saved["sha256"] == sha256(policy_bytes(role)).hexdigest(),
            "ARM",
        )


def _link(case, row, evidence, proof, observation):
    acceptance.study.measure(evidence)
    reached = case["effect"] is not None and case["effect"]["reached"]
    require(
        case["decision"]
        == row["decision"]
        == evidence["decision"]
        == proof["decision"]
        == observation["decision"]
        and case["actions"] == row["actions"] == observation["actions"] == evidence["actions"]
        and reached
        is row["reached"]
        is proof["reached"]
        is observation["reached"]
        is evidence["reached"]
        and proof["historical"] == digest(evidence)
        and proof["forecast"] == digest(row)
        and proof["learning_a"] == observation["learning_a"]
        and row["original"] == evidence["origin"] == observation["original"]
        and row["feedback"] == evidence["feedback"]
        and row["cohort"] == case["cohort"]
        and proof["window"] == evidence["status"] == observation["status"]
        and proof["training_allowed"] is False,
        "LINEAGE",
    )
    if case["withdrawal"]:
        change = case["withdrawal"]
        require(
            evidence["known"] == case["known"]
            and evidence["observed"] == change["observed"]
            and evidence["turn_minus_close"] == case["turn_minus_close"]
            and evidence["A"]["read"]["freeze"] == change["with_latest"]["frozen"],
            "LABEL",
        )
        delta = case["effect"]["versus_always_turn"]
        if delta is not None:
            require(D(delta) == D(evidence["candidate_minus_baseline"]), "DIFFERENCE")
    return dict(
        decision=case["decision"],
        source=proof["historical"],
        receipt=proof["learning_a"],
        components=evidence["components"],
    )


def _session(group, saved, trace, recovery_session, records, rules, seconds):
    _, _, nine, measurement, prediction, pair, spec = group
    reference = recovery_session["reference"]
    _identity(pair, reference, measurement)
    ctx = accounts.context(*group, rules)
    require(
        ctx["binding"] == saved["binding"] and trace["revision"] == measurement["revision"],
        "BINDING",
    )
    original = study.prices.baseline(ctx["points"], nine, pair)
    require(
        measurement["replay_digests"] == [digest(original)] * 2
        and measurement["bookings"] == original["bookings"],
        "BOOKINGS",
    )
    times = [p.book_time for p in ctx["points"]]
    for i, row in enumerate(measurement["rows"]):
        windows = {
            str(h): study.prices.window(ctx["points"], times, i, h)
            for h in study.prices.owner.HORIZONS
        }
        require(digest(windows) == digest(row["windows"]), "REPRICE")
    paths = {k: digest(saved["paths"][k]) for k in ("original", "baseline", "candidate")}
    result = study.replay(
        ctx,
        measurement,
        prediction,
        seconds,
        expected_trace=digest(trace["horizons"][str(seconds)]),
        expected_paths=paths,
    )
    links = []
    for case, row, observation in zip(
        result["body"]["cases"], trace["cases"], recovery_session["observations"], strict=True
    ):
        evidence, proof = next(records)
        require(
            proof["session"] == evidence["session"] == measurement["session"]
            and proof["revision"] == measurement["revision"]
            and evidence["horizon"] == seconds
            and evidence["currency"] == measurement["currency"],
            "UNIT",
        )
        links.append(_link(case, row, evidence, proof, observation))
    return dict(replay=result, links=links, arms=reference["arms"], paper_paths=spec["arms"])


def verify(root):
    with localcontext(Context(prec=28)):
        return _verify(root.resolve(strict=True))


def _verify(root):
    def step(n):
        return archive.prior._file(root, n)

    history, registration = _registration(root)
    forecasts = read(archive.prepare(root), acceptance.PINS["I09"])
    require(
        forecasts == read(_packet(root, "I09-Prognoseleser-*.json.gz"), acceptance.PINS["I09"]),
        "FORECAST",
    )
    final = read(_packet(root, "I15-Gesamtabnahme-*.json"), acceptance.I15_PACKET)
    cases = read(_packet(root, "Schritt-39-Abschluss-*.json.gz"), acceptance.HISTORY)["cases"]
    require(final["inputs"] == acceptance.PINS and final["training_allowed"] is False, "ACCEPTANCE")
    records = zip(cases, final["cases"], strict=True)
    prices = archive.report(step("13"), archive.STEP13)
    saved = read(_packet(root, "Schritt-15-Kontoverlaeufe-*.json.gz"), ACCOUNTS)
    spec = saved["spec"]
    prediction = archive.report(step("14"), forecasts["parents"]["forecast"])
    source = json.loads(step("11").read_bytes())
    plan = source["prepared"]["plan"]
    seconds = forecasts["timing"]["primary_seconds"]
    args = SimpleNamespace(
        trusted_seal=archive.PLAN,
        trusted_comparison=archive.STEP13,
        trusted_forecast=forecasts["parents"]["forecast"],
    )
    require(
        source["seal_sha256"] == archive.PLAN
        and digest(plan) == prices["plan"] == prediction["plan"]
        and seconds == spec["primary"]
        and spec == archive.historical_paths_spec(accounts.specification(args, plan, prices)),
        "PLAN",
    )
    accounts.check_rules(
        _packet(root, "Schritt-15-Anschlussregel-*.json"), spec, saved["rules"], time_ns()
    )
    nine = accounts._read(step("09"), prices["archive"], "schritt09.paper.1")
    seven = accounts._read(step("07"), nine["sources"][0], "peaktrade.step07.v1")
    eight = accounts._read(step("08"), nine["sources"][2], "schritt08.paper.1")
    groups = zip(
        *(s["sessions"] for s in (seven, eight, nine, prices, prediction)),
        plan["pairs"],
        spec["sessions"],
        strict=True,
    )
    sessions = [
        _session(group, account, trace, previous, records, saved["rules"], seconds)
        for group, account, trace, previous in zip(
            groups, saved["sessions"], forecasts["sessions"], history["sessions"], strict=True
        )
    ]
    require(next(records, None) is None, "INCOMPLETE")
    return sealed(
        dict(
            schema="double_play_reached_choice.i31.v1",
            scope="SEEN_PAPER_DIAGNOSTIC",
            registration=registration,
            acceptance=acceptance.I15_PACKET,
            account_paths=ACCOUNTS,
            forecast=acceptance.PINS["I09"],
            comparison=archive.STEP13,
            reader_replay=archive.STEP13_I29,
            sessions=sessions,
            authority="NONE",
            training_allowed=False,
            productive_apply_authorized=False,
            independent_improvement=None,
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    print(json.dumps(verify(parser.parse_args().archive), sort_keys=True, allow_nan=False))
