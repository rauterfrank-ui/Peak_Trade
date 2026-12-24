"""Offline R1/R2 preparation. Output goes to stdout. Never installs, releases or dispatches."""

import argparse
from copy import deepcopy
import json
import os
from pathlib import Path
import re
from time import time_ns

from scripts.ops.scheduled_test_slots_v1.journal import require, DURATION
from src.experiments.double_play_comparison_lock_v1 import digest, pin, sealed, stamp
from src.experiments.double_play_study_trust_v1 import VerifiedDirectory
from src.experiments import double_play_study_market_v2 as market
from src.experiments import double_play_study_measurement_v1 as measurement
from . import betrieb, eignung, lastprobe, messauftrag, rollenplan, steuerung as ctl, studien

ROOT = Path(__file__).resolve().parents[3]


def inactive(revision):
    require(
        re.fullmatch(r"[a-f0-9]{40}", revision)
        and ctl.command("git", "rev-parse", "HEAD", cwd=ROOT) == revision
        and not ctl.command("git", "status", "--porcelain", cwd=ROOT),
        "STUDY_CHECKOUT",
    )
    require(
        all(
            (base / "PAUSE").is_file() and not (base / "PAUSE").is_symlink()
            for base in (ctl.receiver, ctl.learning)
        )
        and not os.path.lexists(ctl.directory / "enabled.json")
        and not os.path.lexists(ctl.receiver / "receiver/active-slots.json"),
        "STUDY_NOT_PAUSED",
    )
    listing = ctl.command("launchctl", "list")
    require(
        not any(
            re.search(r"de\.peaktrade\.(scheduled-|autonomy-)", line)
            for line in listing.splitlines()
        ),
        "STUDY_SERVICES_LOADED",
    )


def outline(revision, package, store):
    rows = messauftrag.inventory(store)
    return dict(
        schema="study.preparation.v1",
        revision=revision,
        package=package,
        batches=rows,
        authority="NONE",
        state="INACTIVE",
        roles=rollenplan.responsibilities(),
        signal="study_clock_v1",
        slots=[4, 5],
        selection="N5",
        horizon_seconds=messauftrag.horizon(),
        methods=["phase", "stationarity_basis", "dependence_basis", "finality"],
        modes=list(eignung.MODES),
        duration_s=DURATION,
        points={k: list(v) for k, v in lastprobe.timing.PHASES.items()},
        outstanding=[
            "FROZEN_PAIR",
            "TRAINING",
            "DESIGN",
            "ROLE_EVIDENCE",
            "ORIGINAL_TRIAL",
            "COLD_AND_CONCURRENT",
            "MANDATE",
            "EXTERNAL_ACCEPTANCE",
        ],
    )


def frozen(program):
    # Timing evidence can exist only after the external trials.
    draft = deepcopy(program)
    for k in ("timing", "finish_ns"):
        draft["originals"].pop(k, None)
    return draft


def prepare(request, receiver, now):
    """No registration and no time measurement. Bind the independent replies to the exact draft."""
    require(
        set(request)
        == {
            "revision",
            "package",
            "owner",
            "inbox",
            "keys",
            "roster",
            "limits",
            "draft",
            "thresholds",
            "max_blocks",
        }
        and stamp(request["max_blocks"])
        and pin(request["package"]),
        "STUDY_PREPARATION",
    )

    def no_checkpoint(_):
        raise ValueError("STUDY_DRAFT_ONLY")

    d = VerifiedDirectory(
        request["owner"], receiver, request["inbox"], keys=request["keys"], checkpoint=no_checkpoint
    )
    p = request["draft"]
    require(
        frozen(p) == p
        and "research_parent" not in p
        and "sha256" not in p
        and p["source"] == digest(messauftrag.source()),
        "STUDY_DRAFT",
    )
    o = p["originals"]
    spec = o["measurement"]
    limits = request["limits"]
    require(
        o["schema"] == messauftrag.frame.VERSION
        and set(spec) == {"schema", "source_key", "partners", "methods", "uncertainty_ns"}
        and limits["packet_bytes"] == o["packet_bytes"]
        and limits["shadow_bytes"] == o["shadow_bytes"],
        "STUDY_DRAFT_LIMITS",
    )
    protocol = lastprobe.protocol(d, request["revision"], spec, limits)
    result = messauftrag.forecast(p, d, request["revision"])
    thresholds = request["thresholds"]
    required = {
        "minimum_windows",
        "minimum_decisions",
        "minimum_pairs",
        "reached_ppm",
        "delivery_ppm",
        "yield_ppm",
    }
    require(
        set(thresholds) == required
        and all(stamp(v) for v in thresholds.values())
        and all(v <= 1000000 for k, v in thresholds.items() if k.endswith("_ppm")),
        "STUDY_THRESHOLDS",
    )
    n = len(p["request"]["windows"])
    require(
        n == len(p["calendar"])
        and n >= max(v for k, v in thresholds.items() if k.startswith("minimum_")),
        "STUDY_SAMPLE_PLAN",
    )
    need = result["needs"]["total"]
    reasons = []
    if (
        limits["from_ns"] + 2 * DURATION * 10**9 + 2 * spec["uncertainty_ns"]
        >= p["request"]["issued_ns"]
    ):
        reasons.append("BENCHMARK_TIME")
    if p["request"]["issued_ns"] <= now:
        reasons.append("ISSUANCE_ELAPSED")
    if result["economic"] == "REPLAN":
        reasons.append("REPLAN")
    if not min(result["development"]["sides"].values()):
        reasons.append("SIDE_HISTORY")
    if not need or max(need, n) > request["max_blocks"]:
        reasons.append("CAPACITY_HOLD")
    requests = rollenplan.requests(d, spec, digest(request), request["roster"])
    return dict(
        schema="study.prepared.v1",
        input=digest(request),
        plan=protocol,
        development=result,
        roles=requests,
        reasons=reasons,
        authority="NONE",
    ), d


def review(request, prepared, receipts, now):
    checks = rollenplan.verify(prepared["roles"], receipts, now)
    require(
        all(v["expires_ns"] > request["limits"]["from_ns"] for v in checks.values()),
        "STUDY_REHEARSAL_EXPIRES",
    )
    require(now < request["limits"]["from_ns"], "STUDY_TRIAL_ALREADY_DUE")
    require(not prepared["reasons"], "STUDY_DRAFT_HOLD")
    return dict(
        roles=checks,
        plan=prepared["plan"],
        input=digest(request),
        authority="NONE",
        scope="BEFORE_LOAD_ONLY",
    )


def audit(request, c, proof, archives, now):
    """Join the real program to the unchanged pre-measurement scope, limits and archives."""
    cfg = c.cfg
    spec = c.p["originals"]["measurement"]
    limits = request["limits"]
    q = eignung.policy(cfg)
    require(
        frozen(c.p) == request["draft"]
        and cfg["revision"] == request["revision"]
        and cfg["keys"] == request["keys"]
        and cfg["owner"] == request["owner"]
        and cfg["inbox"] == request["inbox"]
        and cfg["max_blocks"] == request["max_blocks"]
        and cfg["timeout"] == limits["timeout"]
        and cfg["measurement_from_ns"] >= limits["from_ns"]
        and c.p["originals"]["timing"]["guard_ns"] == limits["guard_ns"]
        and all(q[k] == v for k, v in request["thresholds"].items())
        and all(q[k] == limits[k] for k in ("minimum_bytes", "session_extra_bytes")),
        "STUDY_PLAN_CHANGED",
    )
    timing = c.p["originals"]["timing"]
    estimate = c.directory.get("measurements", timing["evidence"], max_bytes=limits["packet_bytes"])
    source = measurement.upstream(c.directory, c.p, estimate["source"])
    loads = lastprobe.reopen(
        c.directory,
        spec,
        proof["plan"],
        source["refs"],
        {m: archives / m for m in eignung.MODES},
        now,
    )
    require(q["archives"] == loads["archives"], "STUDY_LOAD_CHANGED")
    result = messauftrag.readiness(c, now)
    return dict(result, loads=loads)


def final(request, c, proof, archives, now):
    checks = rollenplan.verify(proof["roles"], archives / "roles", now)
    result = audit(request, c, proof, archives, now)
    ends = min(c.p["request"]["expiry_ns"], min(v["expires_ns"] for v in checks.values()))
    require(ends > now, "STUDY_REHEARSAL_EXPIRES")
    return dict(
        result, roles=checks, bindings=rollenplan.peers(c, ends) if not result["reasons"] else {}
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "stage", choices=("inventory", "draft", "review", "loads", "final", "trial")
    )
    parser.add_argument("package", type=Path)
    parser.add_argument("revision")
    parser.add_argument("digest")
    parser.add_argument("controller", type=Path)
    parser.add_argument("staging", type=Path)
    parser.add_argument("--request", type=Path)
    parser.add_argument("--sha256")
    parser.add_argument("--evidence", type=Path)
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--manifest-sha256")
    args = parser.parse_args()

    def check():
        inactive(args.revision)
        return betrieb.verify_inactive(
            args.package, args.revision, args.digest, args.controller, args.staging
        )

    initial = check()
    if args.stage == "inventory":
        result = outline(args.revision, args.digest, ctl.learning)
    elif args.stage == "trial":
        require(args.manifest and pin(args.manifest_sha256), "STUDY_MANIFEST_REQUIRED")
        raw = ctl.private(args.manifest)
        cfg = market.decode(raw)
        require(
            ctl.sha(raw) == args.manifest_sha256 and cfg["revision"] == args.revision,
            "STUDY_MANIFEST",
        )
        result = messauftrag.trial(studien.Campaign(cfg, ctl.receiver / "receiver"))
        require(ctl.private(args.manifest) == raw, "STUDY_MANIFEST")
    else:
        require(args.request is not None and pin(args.sha256), "STUDY_REQUEST_REQUIRED")
        data = ctl.private(args.request)
        require(ctl.sha(data) == args.sha256, "STUDY_REQUEST_PIN")
        request = market.decode(data)
        require(
            request["revision"] == args.revision and request["package"] == args.digest,
            "STUDY_PREPARATION_RELEASE",
        )
        receiver = ctl.receiver / "receiver"
        result, directory = prepare(request, receiver, time_ns())
        if args.stage != "draft":
            folder = args.evidence
            require(folder and folder.resolve(strict=True) == folder, "STUDY_PROBE_PATH")
            if args.stage == "review":
                result = review(request, result, folder / "roles", time_ns())
            elif args.stage == "loads":
                spec = request["draft"]["originals"]["measurement"]
                refs = market.decode(ctl.private(folder / "refs.json"))
                result = lastprobe.reopen(
                    directory,
                    spec,
                    result["plan"],
                    refs,
                    {m: folder / m for m in eignung.MODES},
                    time_ns(),
                )
            else:
                require(args.manifest and pin(args.manifest_sha256), "STUDY_MANIFEST_REQUIRED")
                raw = ctl.private(args.manifest)
                require(ctl.sha(raw) == args.manifest_sha256, "STUDY_MANIFEST")
                cfg = market.decode(raw)
                require(
                    not os.path.lexists(Path(cfg["root"]) / "study-v1.sqlite"), "STUDY_INITIAL_ONLY"
                )
                campaign = studien.Campaign(cfg, receiver)
                result = final(request, campaign, result, folder, time_ns())
                require(ctl.private(args.manifest) == raw, "STUDY_MANIFEST")
        require(ctl.private(args.request) == data, "STUDY_REQUEST_CHANGED")
    require(initial == check(), "STUDY_SETUP_CHANGED")
    if args.stage == "final":
        require(
            time_ns() < campaign.p["request"]["expiry_ns"]
            and not any(campaign.root.glob("study-v1.sqlite*")),
            "STUDY_INITIAL_ONLY",
        )
    if args.stage in ("final", "review"):
        require(
            all(v["expires_ns"] > time_ns() for v in result["roles"].values()),
            "STUDY_REHEARSAL_EXPIRES",
        )
    print(json.dumps(sealed(dict(result, state="INACTIVE")), sort_keys=True, indent=2))
    if result.get("reasons"):
        raise SystemExit(2)


if __name__ == "__main__":
    main()
