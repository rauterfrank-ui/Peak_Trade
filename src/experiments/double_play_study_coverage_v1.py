"""Reconcile a closed, ordered panel. Native criteria own credit. No trading authority."""

from collections import Counter

from src.experiments.double_play_comparison_lock_v1 import digest, sealed

VERSION = "double_play_study_coverage.v1"
SIDES = ("LONG", "SHORT")


def require(ok):
    if not ok:
        raise ValueError("STUDY_COVERAGE_EVIDENCE")


def before_start(now_ns, embargo_ns, start_ns):
    require(all(type(v) is int and v >= 0 for v in (now_ns, embargo_ns, start_ns)))
    return now_ns + embargo_ns < start_ns


def ledger(program, plan, native, rows, primary, allocation, action, interruption):
    """The first veto ends the panel. Only the exact native prefix earned block credit."""
    r = plan["body"]["request"]
    observations = native["observations"]
    n = len(observations)
    credited = native["blocks"]
    require(type(credited) is int and max(0, n - 1) <= credited <= n <= len(r["windows"]))
    require(credited == n or native["next_step"].startswith("STOP_"))
    models = program.get("learning", {}).get("models")
    phases = sorted(r["regimes"])
    observed, admitted, paired, eligible = Counter(), Counter(), Counter(), Counter()
    schema = VERSION
    windows = []
    calendar = program.get("calendar", [])
    for i, window in enumerate(r["windows"]):
        block = dict(
            block=i,
            paper=digest(window),
            shadow=digest(calendar[i]["shadow"]) if i < len(calendar) else None,
        )
        windows.append(block)
        if i >= n:
            if action == "REPLAN":
                block.update(status="DESIGN_REJECTED", reason=action)
            elif i == n and interruption:
                require(interruption["block"] == i)
                stage = interruption["step"]
                if stage in ("REGISTER", "SHADOW_BIND"):
                    status = (
                        "EXPIRED_UNSTARTED"
                        if action.startswith("MISSED_")
                        else "REJECTED_BEFORE_BIND"
                    )
                else:
                    status = "INTERRUPTED"
                block.update(
                    status=status, reason=action, step=stage, receipt=interruption.get("receipt")
                )
                if "diagnosis" in interruption:
                    diagnosis = interruption["diagnosis"]
                    require(diagnosis["schema"] == "study.gap.v2")
                    schema = "double_play_study_coverage.v2"
                    block["diagnosis"] = diagnosis
                    if "decision_blocker" in interruption:
                        require(interruption["decision_blocker"] == diagnosis["cause"])
                        block["decision_blocker"] = interruption["decision_blocker"]
            else:
                block.update(
                    status="NOT_REACHED" if n or interruption else "UNKNOWN", reason=action
                )
            continue
        obs = observations[i]["body"]
        phase = obs["regime"]
        require(phase in phases and ("window" not in obs or obs["window"] == window))
        credit = i < credited
        observed[phase] += 1
        admitted[phase] += int(credit)
        side = primary.get(i)
        score = rows[i] if models else {}
        if side:
            paired[phase, side] += 1
            eligible[phase, side] += int(credit)
        reason = None
        if not credit:
            reason = native["next_step"]
        elif not models:
            reason = "NO_MODEL_MEASUREMENT"
        elif not side:
            reason = "MISSING_FORECAST" if score["missing"] else score["status"]
        block.update(
            status="REVIEWED",
            regime=phase,
            session=obs["session"],
            report=obs["report"],
            observation=observations[i]["sha256"],
            review=obs.get("review"),
            known_ns=obs.get("known_ns"),
            side=side,
            credited=credit,
            reason=reason,
            primary_index=(score.get("common", obs["coverage"]["reached"]) - 1 if side else None),
            missing=score.get("missing", []),
        )
    table = {}
    for phase in phases:
        minimum = allocation["blocks"][phase]
        table[phase] = dict(
            observed=observed[phase],
            credited=admitted[phase],
            minimum=minimum,
            shortfall=None if minimum is None else max(0, minimum - admitted[phase]),
        )
    cells = (
        [
            dict(regime=r, side=s, technical=paired[r, s], credited=eligible[r, s])
            for r in phases
            for s in SIDES
        ]
        if models
        else []
    )
    require(sum(admitted.values()) == credited and sum(eligible.values()) <= credited)
    return sealed(
        dict(
            schema=schema,
            study=digest(program),
            plan=plan["sha256"],
            models=models["sha256"] if models else None,
            windows=windows,
            direction_status=("MEASURED" if paired else "NO_PRIMARY_PAIR")
            if models
            else "NOT_APPLICABLE",
            by_regime=table,
            cells=cells,
            authority="NONE",
        )
    )


def holds(body):
    """Keep research disposition separate from suitability for a Paper comparison."""
    if body["disposition"] != "REPLICATED":
        return []
    causes = []
    if not body["winners"] or not all(body["winners"].values()):
        causes.append("NO_MODEL_WINNER")
    if body["outcomes"]["missing_exposures"]:
        causes.append("UNPAIRED_DIRECTIONS")
    return causes
