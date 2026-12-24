"""Read-only development, prospective sizing and final preflight. Never register a study."""

from copy import deepcopy
from fractions import Fraction
import re

from scripts.ops.prepare_double_play_preregistration_v1 import source
from scripts.ops.scheduled_test_slots_v1.journal import require, DURATION
from src.experiments import double_play_study_control_v1 as study
from src.experiments import double_play_study_frame_v4 as frame
from src.experiments import double_play_study_market_v2 as market
from src.experiments.double_play_comparison_lock_v1 import digest, read, stamp
from src.experiments import double_play_study_measurement_v1 as measurement
from . import abnahme, betrieb, deckung, eignung, ressourcen, rollenplan, lieferungen


def trial(c):
    # Reopen a closed, independently mandated V2 trial on its own journal.
    # This never turns technical delivery into economic or external acceptance.
    ack = c.snapshot()
    require(ack and ack["step"] in study.CLOSED and c.key == c.cfg["program"], "STUDY_TRIAL_OPEN")
    packet = lieferungen.reconcile(c, ack)
    b = read(packet, packet["sha256"])
    require(
        b["schema"] == "study.acceptance.v2"
        and "balance" in b
        and eignung.policy(c.cfg)["horizon_seconds"] == horizon(),
        "STUDY_TRIAL_PROTOCOL",
    )
    evidence = []
    for row in b["balance"]["windows"]:
        if row["confirmed"] and row["supplied"] and row["opportunity"]["status"] == "EXIT":
            index = row["block"]
            receipts = b["supplier_receipts"][index]
            require(
                [v["kind"] for v in receipts[:5]]
                == ["basis", "decision", "start", "target", "protection"],
                "STUDY_TRIAL_DELIVERY",
            )
            evidence.append(
                dict(block=index, opportunity=row["opportunity"], receipts=digest(receipts))
            )
    return dict(
        acceptance=packet["sha256"],
        study=c.key,
        head=b["head"],
        evidence=evidence,
        reasons=[] if evidence else ["ORIGINAL_TRIAL_MISSING"],
        scope="SHADOW_DELIVERY_ONLY",
        suitability=b["suitability"]["result"],
        external_acceptance=b["external_acceptance"],
        authority="NONE",
    )


def horizon():
    r = study.registration
    return r.protocol(r.REOPEN)["change"]["outcome"]["primary_seconds"]


def inventory(store):
    """Inventory only. A matching batch is not evidence for a PAIRED development result."""
    require(store.is_dir() and store.resolve() == store, "STUDY_DEVELOPMENT_STORE")
    rows = []
    for path in sorted(store.glob("scheduled-*-s[12]/economics-study-v1.json")):
        packet = market.decode(study.sources.raw(path))
        data = read(packet, packet["sha256"])
        b = data["batch"]
        require(
            b["session"] == path.parent.name
            and re.fullmatch(r"scheduled-[1-9][0-9]*-s[12]", b["session"])
            and b["slot"] in (1, 2)
            and b["session"].endswith("-s" + str(b["slot"])),
            "STUDY_DEVELOPMENT_SLOT",
        )
        rows.append(
            dict(
                session=b["session"],
                slot=b["slot"],
                revision=b["revision"],
                native=b["native"],
                instrument=b["instrument"],
                action=data["action"],
                digest=packet["sha256"],
            )
        )
    return rows


def power(design, phases, counts):
    """The economic multiplicity correction changes the exact discrete test."""
    c = study.criteria
    first = c.size(**design)
    require(
        stamp(phases) and counts and all(stamp(n) and n <= design["capacity"] for n in counts),
        "STUDY_POWER_GRID",
    )
    adjusted = Fraction(first["alpha"]) / (1 + 3 * len(c.economics.AXES) * phases)
    values = []
    for n in counts:
        k = c._critical(n, adjusted)
        sufficient = (
            n >= max(first["blocks"], phases)
            and k <= n
            and c._tail(n, k, c._amount(design["alternative"])) >= c._amount(design["power"])
        )
        values.append(
            dict(blocks=n, critical=k, power_sufficient=sufficient, slot_seconds=n * 2 * DURATION)
        )
    return dict(
        design=design,
        phases=phases,
        frequency_minimum=first["blocks"],
        results=values,
        scope="POWER_ONLY",
        authority="NONE",
    )


def development(p, directory, revision):
    """Before benchmarking, replay the frozen development pair and training examples."""
    r = p["request"]
    locked = read(directory.get("rules", p["rule"]), p["rule"])
    dev = study.study._state(p["development"], p["development"]["sha256"], "FREEZE")
    spec = dev["spec"]
    done = dev["completed"]
    require(
        locked["revision"] == revision
        and set(done) == {"1", "2"}
        and r["contract"] == digest(spec["contract"])
        and r["model"] == spec["model"]
        and done["2"]["accepted_ns"] < p["validation"]["start_ns"]
        and p["validation"]["end_ns"] <= r["issued_ns"],
        "STUDY_DEVELOPMENT",
    )
    windows = [p["train"], spec["windows"]["1"], spec["windows"]["2"], p["validation"]]
    study.study._separate(windows)
    require(
        all(a["end_ns"] + r["embargo_ns"] < b["start_ns"] for a, b in zip(windows, windows[1:])),
        "STUDY_DEVELOPMENT_OVERLAP",
    )
    training = frame.validate(p, locked)
    require(training["horizon"] == horizon(), "STUDY_PRIMARY_HORIZON")
    return dict(
        development=p["development"]["sha256"],
        model=training["model"],
        instrument=r["instrument"],
        currency=r["currency"],
        horizon=training["horizon"],
        results={key: row["result"] for key, row in done.items()},
        sides={side: len(training["streams"].get(side, [])) for side in ("LONG", "SHORT")},
    )


def forecast(p, directory, revision):
    """Pre-mandate estimate using the existing economic owner, without issuing a proposal."""
    dev = development(p, directory, revision)
    r = deepcopy(p["request"])
    require("support_proof" not in r["economics"], "STUDY_SUPPLIED_PROOF")
    rule = read(directory.get("rules", p["rule"]), p["rule"])
    study.sources.bind(
        r, p["development"]["body"]["spec"], rule, directory, p["archive"], r["issued_ns"]
    )
    criteria = study.criteria._build(r)
    if "learning" in p:
        study.selection.training.admit(p, r)
    report = study.research.preflight(criteria, p)["body"]
    return dict(
        development=dev,
        policy=study.research.policy_id(p["request"]),
        economic=report["decision"],
        needs=report["allocation"],
        issues=report["design"]["blockers"],
        scope="DRAFT_ONLY",
        authority="NONE",
    )


def readiness(c, now):
    """Fresh, signed initial program only. No campaign progress, reservation or journal write."""
    p = c.p
    cfg = c.cfg
    ops = cfg["operations"]
    require(
        c.key == cfg["program"] == digest(p)
        and "research_parent" not in p
        and cfg["followups"] is True
        and ops["signal"] == "study_clock_v1"
        and not any(c.root.glob("study-v1.sqlite*")),
        "STUDY_INITIAL_ONLY",
    )
    # Same signature checks, support derivation and statistical owner as initial tick.
    plan = study._setup(p, source, c.directory, now)
    preflight = study.research.preflight(plan, p)["body"]
    dev = development(p, c.directory, cfg["revision"])
    spec = measurement.policy(p)
    rollenplan.assignments(c.directory, spec)
    observed, _ = eignung.assess_load(c.directory, cfg, p)
    betrieb.validate(c)
    projected = abnahme.plan(c, observed)
    q = projected["criterion"]
    require(q["horizon_seconds"] == dev["horizon"], "STUDY_PRIMARY_HORIZON")
    count = projected["windows"]
    need = preflight["allocation"]["total"]
    minimum = max(q[k] for k in ("minimum_windows", "minimum_pairs", "minimum_decisions"))
    reasons = []
    if preflight["decision"] == "REPLAN":
        reasons.append("REPLAN")
    if min(dev["sides"].values()) == 0:
        reasons.append("SIDE_HISTORY")
    if need is None or max(need, minimum) > cfg["max_blocks"]:
        reasons.append("CAPACITY_HOLD")
    if not projected["possible_full_direction_coverage"]:
        reasons.append("DIRECTION_COVERAGE")
    # Read the current volume ledger without reserving or repairing it.
    child = None if need is None else max(need, minimum)
    storage = ressourcen.inspect(c, projected_blocks=child or 0)
    if storage != "OK":
        reasons.append(storage)
    if deckung.inspect(c, now):
        reasons.append("RENEWAL")
    return dict(
        plan=projected,
        development=dev,
        economic=preflight["decision"],
        reasons=reasons,
        allocation=preflight["allocation"],
        capacity=storage,
        child_lower_bound=child,
        min_reached=(q["reached_ppm"] * count + 999999) // 1000000,
        min_shadow=(q["yield_ppm"] * count + 999999) // 1000000,
        authority="NONE",
        scope="PRECHECK_ONLY",
    )
