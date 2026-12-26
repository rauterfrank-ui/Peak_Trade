"""Opt-in solo training after a cold four-slot review. No job or trading authority."""

from copy import deepcopy
from dataclasses import dataclass
import os
from pathlib import Path
import time
from typing import Callable

from scripts.ops import offline_flat_originals_v1 as originals
from scripts.ops import offline_paper_study_v1 as study, offline_solo_roles_v1 as roles
from scripts.ops.offline_flat_originals_v1 import checked, digest, retain, study as files, workspace
from scripts.ops.paper_evidence_v1 import archive, maintenance, progression, walkforward
from scripts.ops.scheduled_test_slots_v1 import manual
from . import settlement
from .common import require

LANES = ("2", "5")


@dataclass(frozen=True)
class Training:
    roster: dict
    history: list
    prior: list
    successor: dict | None
    snapshot: Callable
    mandate_sign: Callable
    reviewer_sign: Callable


def plan(preview_pin, history, prior, successor):
    """Prior reviews and the signed successor are fixed before the new outcome."""
    return digest(
        dict(
            schema="solo.training.v1",
            preview=preview_pin,
            history=history,
            prior=prior,
            successor=successor,
            reader="OBSERVE",
            authority="NONE",
        )
    )


def _scope(refs, prior, successor, roster, root):
    anchors = roster["keys"]
    n = len(refs)
    series = []
    for i, ref in enumerate(refs + ([] if successor is None else [successor])):
        require(set(ref) == ({"preview", "pin", "review"} if i < n else {"preview", "pin"}), "REF")
        trust = progression._preview(Path(ref["preview"]), ref["pin"], anchors, i)
        paths = [Path(trust[k]) for k in ("preview", "series", "supervisor")]
        paths.extend(Path(e["archive"]) for group in trust["candidates"].values() for e in group)
        require(
            settlement.rehearsal(trust)
            and trust["revision"] == roster["revision"]
            and roster["starts"] <= trust["batch"]["opens"]
            and trust["review_at"] < roster["expires"]
            and all(
                p.is_relative_to(root.parent)
                and not p.is_relative_to(root)
                and not root.is_relative_to(p)
                for p in paths
            )
            and (
                not series
                or (
                    series[-1]["review_at"] < trust["batch"]["opens"]
                    and all(trust[k] == series[0][k] for k in ("calendar", "checkout", "package"))
                )
            ),
            "TRAINING_SCOPE",
        )
        if 3 <= i < n:
            slots = checked(Path(trust["series"]) / "review.json", ref["review"])["slots"]
            for label in LANES:
                slot = slots[label]
                forecast = slot["learning"].get("forecast")
                require(type(forecast) is dict, "TRAINING_PARENT")
                entry = next(e for e in trust["candidates"][label] if e["plan"] == slot["plan"])
                folder = Path(entry["archive"]) / "forecasts"
                name = f"scheduled-{trust['batch']['run']}-s{label}"
                pair = checked(folder / (name + ".json"), forecast["pair"])
                require(
                    pair["refs"] == refs[:i]
                    and pair["assessment"]["preview"] == ref["pin"]
                    and pair["versions"] == forecast["versions"],
                    "TRAINING_PARENT",
                )
        series.append(trust)
    count = len(series[0]["calendar"]["development"])
    require(
        (successor is None and prior == [] and n == count and n in (3, 5))
        or (successor is not None and count == 5 and n in (3, 4) and len(prior) == n - 1),
        "TRAINING_PHASE",
    )
    return series


@study.accounting_decimal_context_v1()
def advance(case, current):
    """Restart from pinned reports and complete signature pairs, never from a latest model."""
    require(
        type(case) is Training
        and not originals._verify_existing.get()
        and originals._draft.get() is None,
        "TRAINING",
    )
    roster, profile = roles.validated(case.roster)
    history, prior, successor, current = deepcopy(
        (case.history, case.prior, case.successor, current)
    )
    require(
        study.is_digest_v1(current["pin"])
        and roster["plan"] == plan(current["pin"], history, prior, successor),
        "TRAINING_PLAN",
    )
    refs = history + [current]
    base = manual.BASE.parent
    workspace(base)
    root = base / ("training-" + current["pin"])
    series = _scope(refs, prior, successor, roster, root)
    reserved = (
        manual.BASE,
        maintenance.ctl.directory,
        maintenance.ctl.learning,
        Path(series[0]["checkout"]),
    )
    require(
        all(not root.is_relative_to(p) and not p.is_relative_to(root) for p in reserved),
        "TRAINING_ROOT",
    )
    anchors = roster["keys"]
    n = len(refs)
    latest = series[n - 1]
    deadline = series[-1]["batch"]["opens"] if successor else roster["expires"]
    report = Path(latest["series"]) / "review.json"
    with maintenance.locked(report) as locks:
        previous = 0
        seals = {}

        def guard():
            nonlocal previous
            now = roles._check(roster, profile, case.snapshot())
            require(
                previous <= now and latest["review_at"] <= now <= time.time() < deadline,
                "TRAINING_CLOCK",
            )
            previous = now
            locks()
            maintenance.stopped()
            for ref in refs + ([] if successor is None else [successor]):
                checked(Path(ref["preview"]) / "preview.json", ref["pin"])
            for item, ref in zip(series[:n], refs, strict=True):
                folder = Path(item["series"])
                require(
                    not os.path.lexists(folder / "excluded.json")
                    and not os.path.lexists(Path(item["supervisor"]) / "recovery-blocked.json"),
                    "TRAINING_EXCLUDED",
                )
                checked(folder / "review.json", ref["review"])
            for path, seal in seals.items():
                checked(path, seal)
            return now

        start = guard()
        root.mkdir(mode=0o700, exist_ok=True)
        workspace(root)
        intent, done = root / "intent.json", root / "result.json"
        names = ("assessment", "forecast") if successor else LANES
        steps = [root / (name + ".approval") for name in names]
        flags = [os.path.lexists(p) for p in (intent, *steps, done)]
        require(flags == sorted(flags, reverse=True), "TRAINING_GAP")
        if flags[0]:
            start = files.read_v1(intent)["at"]
        require(type(start) is int and latest["review_at"] <= start <= previous, "TRAINING_CLOCK")
        seals[intent] = retain(intent, dict(profile=profile, refs=refs, at=start, authority="NONE"))
        committed = files.read_v1(done) if flags[-1] else None
        require(not flags[-1] or type(committed) is dict, "TRAINING_RESULT")

        def approve(path, subject):
            guard()
            if os.path.lexists(path):
                proofs = files.read_v1(path)["signatures"]
            else:
                proofs = {}
                for role, sign in (
                    ("mandate", case.mandate_sign),
                    ("reviewer", case.reviewer_sign),
                ):
                    proofs[role] = deepcopy(sign(dict(deepcopy(subject), role=role)))
                    guard()
                    study._signed(anchors, proofs, tuple(proofs), subject)
            study._signed(anchors, proofs, ("mandate", "reviewer"), subject)
            seals[path] = retain(
                path, dict(intent=seals[intent], signatures=proofs, authority="NONE")
            )
            return proofs

        if successor:
            preview, pin = Path(successor["preview"]), successor["pin"]
            opts = dict(anchors=anchors, prior=prior, at=start)
            decision = progression.propose(refs, preview, pin, **opts)
            review = dict(refs=refs, prior=prior, at=start, signatures=approve(steps[0], decision))
            signatures = approve(steps[1], walkforward.request(pin, review))
            guard()
            if committed is None:
                pairs = walkforward.prepare(
                    preview,
                    pin,
                    anchors=anchors,
                    review=review,
                    signatures=signatures,
                    before_publish=guard,
                )
            else:
                pairs = committed["pairs"]
            require(
                walkforward.schedule(series[-1], pin, review, decision["observations"]) == pairs,
                "TRAINING_PAIRS",
            )
            result = dict(status="FORECAST_READY", review=review, preview=pin, pairs=pairs)
        else:
            slots = checked(report, current["review"])["slots"]
            pairs = _final(root, refs, anchors, slots, steps, approve, guard, committed)
            result = dict(status="DEVELOPMENT_READY", pairs=pairs)
        guard()
        return retain(
            done, dict(result, intent=seals[intent], authority="NONE", automatic_followup=False)
        )


def _final(root, refs, anchors, slots, steps, approve, guard, committed):
    """Validate both complete populations before requesting either final fit."""
    jobs = {}
    revoked = []
    for label in LANES:
        folder = root / ("lane-" + label)
        if committed is None:
            folder.mkdir(mode=0o700, exist_ok=True)
        workspace(folder)
        args = (folder, int(label), slots[label]["plan"], refs)
        *_, withdrawals, _ = archive._inputs(*args, anchors)
        revoked.extend(withdrawals)
        jobs[label] = args

    def check():
        guard()
        archive._check_stopped(revoked)

    signatures = {}
    for label, path in zip(LANES, steps, strict=True):
        check()
        signatures[label] = approve(path, archive.request(*jobs[label]))
    pairs = {}
    for label, args in jobs.items():
        check()
        if committed is None:
            pairs[label] = archive.develop(
                *args, anchors=anchors, signatures=signatures[label], before_publish=check
            )
        else:
            pairs[label] = committed["pairs"][label]
        folder = args[0]
        checked(
            folder / "request.json",
            digest(dict(body=archive.request(*args), signatures=signatures[label])),
        )
        _, before, _, _, _ = archive.read_pair(folder, pairs[label], anchors=anchors)
        if len(refs) == 5:
            forecast = slots[label]["learning"]["forecast"]
            require(forecast["versions"][-1] == before["version"], "TRAINING_PARENT")
    check()
    return pairs
