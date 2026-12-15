"""Technical questions for A from closed C diagnostics. No DDO export, order or model input."""

import argparse
from collections import Counter
from decimal import localcontext
import json
import os
from pathlib import Path
import time

from src.ops.slot3_testnet_diagnostics_v1 import archive, schedule, timeline
from src.ops.slot3_testnet_diagnostics_v1.sources import digest, number, require, token

HOME = Path.home() / ".local/state/peak_trade/slot3-testnet-diagnostics-v1"


def _geometry(side, reference, mark, sigma):
    """Independent decimal diagnostic on retained inputs. Never an executable switch."""
    r, m, v = map(number, (reference, mark, sigma))
    require(side in ("bull", "bear") and min(r, m, v) > 0, "INVALID_SCOPE")
    with localcontext() as ctx:
        ctx.prec = 96
        high = side == "bull"
        extreme = max(r, m) if high else min(r, m)
        distance = m * v
        counter = abs(m - extreme)
        boundary = extreme - distance if high else extreme + distance
        return dict(
            contact="BEYOND"
            if counter > distance
            else "TOUCH"
            if counter == distance
            else "INSIDE",
            distance=str(distance),
            boundary=str(boundary),
            margin=str(counter - distance),
        )


def _position(mark, order):
    if not order or not order["confirmed"]:
        return "UNCONFIRMED"
    require(
        order["cycle"] == mark["cycle"]
        and order["envelope"] == mark["envelope"] == mark["assessed"]["envelope"],
        "C_BOOKING_PARENT",
    )
    if "contracts_before" not in order or "contracts_after" not in order:
        return "UNKNOWN_POSITION"
    before, after = map(number, (order["contracts_before"], order["contracts_after"]))
    require(
        before * after < 0
        and (before > 0) == (mark["recorded"]["regime_before"] == "bull")
        and (after > 0) == (mark["recorded"]["regime"] == "bull")
        and before == number(mark["assessed"]["current"])
        and after == number(mark["assessed"]["target"]),
        "C_WRONG_OPPOSITE_POSITION",
    )
    return "CONFIRMED"


def _audit(snapshot, revision):
    session = archive.validate(snapshot, revision)
    market = snapshot["market"]
    technical = archive.summarize(snapshot)
    questions = set()
    counts = Counter()

    def report(status):
        return dict(
            session=session,
            source=snapshot["source_digest"],
            status=status,
            counts=dict(counts),
            technical_questions=sorted(questions),
            authority="NONE",
            learning_export=False,
            productive_apply=False,
        )

    if snapshot["terminal"] == "CONFIRMED_NO_ENTRY":
        return report("NO_ENTRY")
    if (
        snapshot["terminal"] != "CONFIRMED_CLOSED"
        or technical["status"] != "VERIFIED"
        or not technical["close_confirmed"]
        or market["unreviewed"]
    ):
        return report("OPEN_EVIDENCE")
    if not market["marks"]:
        return report("NO_MARKS")
    orders = {}
    for order in snapshot["execution"]["orders"]:
        if order["kind"] == "reversal":
            require(order["cycle"] not in orders, "C_DUPLICATE_REVERSAL")
            orders[order["cycle"]] = order
    counts.update(
        rejected=market["rejected_marks"],
        opening_exclusions=len(market.get("opening_exclusions", [])),
        tied_events=market["tied_events"],
        host_interruptions=len(snapshot.get("host_interruptions", [])),
    )
    previous = None
    last_switch = None
    intervals = []
    seen = set()
    for mark in market["marks"]:
        require(mark["cycle"] not in seen and mark["replay"] == "MATCH", "C_INCOMPLETE_MARK")
        seen.add(mark["cycle"])
        recorded = mark["recorded"]
        side = recorded["regime_before"]
        if previous is not None:
            require(
                previous["sequence"] < mark["sequence"]
                and previous["event_ms"] <= mark["event_ms"]
                and side == previous["recorded"]["regime"],
                "C_ORDER",
            )
            prior = previous["recorded"]["running_reference"]
        elif "reference_before_reset" in mark:
            # First tick already replayed by the C owner. The previous extreme is not exported.
            prior = mark["reference_before_reset"]
        else:
            return report("MISSING_INITIAL_REFERENCE")
        expected = timeline.replay(
            snapshot["canonical"],
            side,
            prior,
            mark["mark"],
            mark["volatility"],
            market["l5_basis"],
            basis_epoch=market["l5_observation_epoch"],
        )
        require(
            all(
                recorded[k] == expected[k]
                for k in ("regime", "switched", "distance", "counter_move", "running_reference")
            ),
            "C_SCOPE_CHANGED",
        )
        ref = expected["reference_before_reset"]
        if "boundary_price" in mark:
            boundary = ref + (-1 if side == "bull" else 1) * expected["distance"]
            require(
                mark["boundary_price"] == boundary and mark["reference_before_reset"] == ref,
                "C_BOUNDARY_CHANGED",
            )
        diagnostic = _geometry(side, prior, mark["mark"], mark["volatility"])
        counts[diagnostic["contact"]] += 1
        if expected["switched"] != (diagnostic["contact"] != "INSIDE"):
            counts["decimal_disagreements"] += 1
            questions.add("L10_DECIMAL_CONTACT")
        if expected["switched"]:
            counts["switches"] += 1
            if last_switch is not None:
                intervals.append(
                    dict(
                        elapsed_ms=mark["event_ms"] - last_switch["event_ms"],
                        intervening_marks=counts["holds"] - last_switch["holds"],
                        same_generation=mark["generation"] == last_switch["generation"],
                    )
                )
            last_switch = dict(
                event_ms=mark["event_ms"], holds=counts["holds"], generation=mark["generation"]
            )
            order = orders.pop(mark["cycle"], None)
            position = _position(mark, order)
            counts[position] += 1
            if position != "CONFIRMED":
                questions.add("L10_TO_BOOKING")
            if expected["running_reference"] != mark["mark"]:
                raise ValueError("C_RESET")
            if previous is not None:
                # A movement beyond today's boundary alone does not establish a jump.
                contiguous = (
                    mark["sequence"] == previous["sequence"] + 1
                    and mark["generation"] == previous["generation"]
                )
                if not contiguous:
                    counts["transition_unobserved"] += 1
                else:
                    diff = number(previous["mark"]) - number(diagnostic["boundary"])
                    if side == "bear":
                        diff = -diff
                    if diagnostic["contact"] == "BEYOND" and diff > 0:
                        counts["stepped_over_current_boundary"] += 1
                        questions.add("L10_OVERSHOOT_AND_RESET")
                    elif diff <= 0:
                        counts["prior_mark_already_at_or_beyond_current_boundary"] += 1
                        questions.add("L10_DISTANCE_CHANGE")
            else:
                counts["no_previous_observation"] += 1
        else:
            counts["holds"] += 1
        previous = mark
    require(
        not orders
        and market["switches"] == counts["switches"]
        and market["holds"] == counts["holds"],
        "C_UNASSIGNED_SWITCH",
    )
    counts["continuous_clock"] = technical.get("continuous_clock_reversals", 0)
    if counts["continuous_clock"] < counts["switches"]:
        questions.add("REVERSAL_TIMING_COVERAGE")
    return dict(report("REVIEW" if questions else "CHECKED"), return_intervals=intervals)


def _read_delivery(home, revision):
    """Require the sealed C handoff and every existing reader receipt. No host files."""
    revision = token(revision, 40)
    delivery = home / "delivery" / revision
    reports = home / "reports" / revision
    marker = delivery / "ready.json"
    manifest = archive.read(marker)
    inbox = delivery / "inbox"
    totals = manifest["counts"]
    require(
        set(totals) == {"waiting", "staged", "excluded", "blocked"}
        and all(type(value) is int and value >= 0 for value in totals.values()),
        "C_COUNTS",
    )
    require(
        manifest["branch"] == archive.BRANCH
        and manifest["version"] == archive.VERSION
        and manifest["revision"] == revision
        and type(manifest["observed"]) is int
        and 0 <= time.time() - manifest["observed"] <= 3 * schedule.INTERVAL_SECONDS
        and manifest["counts"]["blocked"] == 0
        and inbox.resolve() == inbox
        and reports.resolve() == reports
        and inbox.is_dir()
        and reports.is_dir()
        and schedule.inventory(inbox) == manifest["inventory"],
        "C_DELIVERY_UNAVAILABLE",
    )
    folders = sorted(inbox.iterdir())
    require(
        {d.name for d in folders} == {d.name for d in reports.iterdir() if d.is_dir()},
        "C_DELIVERY_ROLLBACK",
    )
    summaries = []
    for folder in folders:
        session = token(folder.name)
        require(
            folder.is_dir()
            and folder.resolve() == folder
            and (reports / session).resolve() == reports / session,
            "C_FOLDER",
        )
        previous = None
        first = None
        expected = set()
        for index, path in enumerate(sorted(folder.glob("*.json")), 1):
            snapshot = archive.read(path)
            require(
                session == archive.validate(snapshot, revision)
                and path.name == f"{index:08d}-{snapshot['source_digest']}.json",
                "C_SOURCE",
            )
            identity = digest([snapshot["identity"], snapshot["market"]])
            first = first or identity
            require(first == identity, "C_DECISION_CHANGED")
            key = digest([session, revision, snapshot["source_digest"], archive.VERSION])
            receipt = reports / session / (key + ".json")
            record = archive.read(receipt)
            require(
                record
                == dict(
                    key=key,
                    previous=previous,
                    snapshot_digest=digest(snapshot),
                    snapshot=snapshot,
                    summary=archive.summarize(snapshot),
                )
                and receipt not in expected,
                "C_REPORT_CHANGED",
            )
            previous = digest(record)
            expected.add(receipt)
        require(expected and expected == set((reports / session).glob("*.json")), "C_RECEIPTS")
        summaries.append(_audit(snapshot, revision))
    require(
        archive.read(marker) == manifest and schedule.inventory(inbox) == manifest["inventory"],
        "C_DELIVERY_CHANGED",
    )
    return summaries, totals


def scope_probe():
    """Controlled L8–L10 boundary cases. No market history or account data."""
    cases = []
    for side, sign in (("bull", 1), ("bear", -1)):
        for kind, gap, sigma in (
            ("inside", 1.9999, 0.02),
            ("touch", 2, 0.02),
            ("decimal_touch", 0.1, 0.001),
            ("outside", 2.0001, 0.02),
            ("overshoot", 6, 0.02),
            ("distance_contracts", 1.9999, 0.01),
        ):
            ref = 100.0 + sign * gap
            observation = timeline.replay(
                "synthetic", side, ref, 100.0, sigma, 100.0, basis_epoch=1
            )
            geometry = _geometry(side, ref, 100.0, sigma)
            cases.append(
                dict(
                    side=side,
                    kind=kind,
                    reference=ref,
                    mark=100.0,
                    sigma=sigma,
                    geometry=geometry,
                    observation=observation,
                    disagrees=observation["switched"] != (geometry["contact"] != "INSIDE"),
                )
            )
    return dict(
        origin="CONTROLLED",
        authority="NONE",
        productive_apply=False,
        cases=cases,
        disagreements=sum(row["disagrees"] for row in cases),
    )


def review_questions(sessions, totals):
    """Only technical topics go to A. No observations enter learning or validation."""
    topics = sorted({q for session in sessions for q in session["technical_questions"]})
    pending = totals["waiting"] or any(
        s["status"] not in ("REVIEW", "CHECKED", "NO_ENTRY") for s in sessions
    )
    return dict(
        schema="scheduled_slot3_technical_review.v1",
        sessions=sessions,
        delivery_counts=totals,
        learning_a_review=dict(
            questions=topics, scope="TECHNICAL_REVIEW_ONLY", training_cases=0, validation_cases=0
        ),
        status="OPEN"
        if pending
        else "NO_REPORTS"
        if not sessions
        else "REVIEW"
        if topics
        else "READ",
        learning_export=False,
        productive_apply=False,
        authority="NONE",
    )


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    mode = cli.add_mutually_exclusive_group(required=True)
    mode.add_argument("--approved-sha")
    mode.add_argument("--probe", action="store_true")
    args = cli.parse_args(argv)
    if args.probe:
        print(json.dumps(scope_probe(), allow_nan=False, indent=2))
        return 0
    try:
        revision = token(args.approved_sha, 40)
        schedule.require_checkout(revision)
        host = HOME.parent / "slot3-einzelbetrieb"
        delivery = HOME / "delivery" / revision
        inbox = delivery / "inbox"
        require(
            not host.exists()
            and not host.is_symlink()
            and delivery.resolve() == delivery
            and inbox.resolve() == inbox
            and not any(os.access(f, os.W_OK) for f in (delivery, inbox, *inbox.iterdir())),
            "C_READER_NOT_ISOLATED",
        )
        report = review_questions(*_read_delivery(HOME, revision))
        print(json.dumps(report, allow_nan=False))
        return 0 if report["status"] in ("REVIEW", "READ") else 2
    except (OSError, ValueError, TypeError, KeyError, IndexError, ArithmeticError):
        print('{"status":"BLOCKED"}')
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
