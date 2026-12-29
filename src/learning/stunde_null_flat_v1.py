"""04b. Read back pinned Paper originals and paired opportunities. No training or permits."""

import math
from decimal import Decimal

from scripts.ops import offline_flat_originals_v1 as original
from scripts.ops import offline_flat_paper_v1 as paper
from src.experiments.double_play_comparison_lock_v1 import digest, pin, read, sealed
from src.learning import stunde_null_v1 as start
from src.learning.deterministic_decision_outcome_v0 import capture_v0 as capture
from trading.master_v2.naked_mv2_dp_explicit_layered_core_v1 import durable_state_v1 as layers

VERSION = "stunde_null_flat.v1"
PHASES = ("development", "comparison", "replication")


def _require(ok, reason):
    if not ok:
        raise ValueError("STUNDE_NULL_FLAT_" + reason)


def _calendar(plan, registration, sessions, evidence):
    lane = registration["lane"]
    _require(
        lane in ("LANE_2", "LANE_5")
        and registration["authority"] == evidence["authority"] == "NONE"
        and plan["authority"] == "NONE"
        and registration["plan"] == original.digest(plan)
        and registration["revision"] == plan["revision"]
        and registration["profile"] == plan["market"],
        "PROFILE",
    )
    target = plan["target"]
    names = [n for phase in PHASES for n in plan[phase]]
    _require(
        set(names) == set(sessions) == set(evidence["tapes"]) == set(evidence["sources"])
        and all(sessions.values()),
        "INVENTORY",
    )
    first = sessions[plan["development"][0]][0].market
    rebuilt = original.register(
        first,
        revision=plan["revision"],
        side=target["side"],
        minutes=target["minutes"],
        registered=target["registered"],
        holdout=target["holdout"],
        max_lag=target["max_lag"],
        limit=Decimal(plan["limit"]),
        development=plan["development"],
        comparison=plan["comparison"],
        replication=plan["replication"],
        minimum_delta=Decimal(plan["minimum_delta"]),
        max_drawdown=Decimal(plan["max_drawdown"]),
        uncertainty=Decimal(plan["uncertainty"]),
    )
    _require(original.digest(rebuilt) == registration["plan"], "PLAN")
    end = target["registered"]
    for name in names:
        samples = sessions[name]
        source = evidence["sources"][name]
        run = start._source(source)
        _require(
            source["profile"] == registration["profile"] and source["mode"] == "schedule", "PROFILE"
        )
        _require(
            not run.manual
            and not run.research
            and run.session(int(lane[-1])) == name
            and run.sha == plan["revision"]
            and source["identity"] == run.identity()
            and 0 < run.created <= samples[0].market.market_event_unix,
            "SOURCE",
        )
        first_market = samples[0].market
        if name not in plan["development"]:
            end = max(end, target["holdout"])
        _require(min(first_market.market_event_unix, first_market.book_event_unix) > end, "OVERLAP")
        _require(original.tape_key(name, samples) == evidence["tapes"][name], "TAPE")
        previous = None
        for s in samples:
            _require(
                s.market.slot.lane_id == lane
                and original.scope(s.market) == registration["profile"],
                "PROFILE",
            )
            s.verify(plan, previous)
            previous = s
        end = samples[-1].booked
    return lane


def independent(windows):
    """One chronological series per pinned plan. Shared arms count once."""
    seen = set()
    end = None
    for w in windows:
        a, b = w["start"], w["known"]
        _require(
            all(type(t) in (float, int) and math.isfinite(t) for t in (a, b)) and 0 < a < b, "TIME"
        )
        _require(pin(w["book"]) and w["book"] not in seen, "REUSED_BOOK")
        _require(end is None or end < a, "OVERLAP")
        seen.add(w["book"])
        end = b


def _development(root, plan, sessions):
    rows = []
    for name in plan["development"]:
        points = [s.evidence() for s in sessions[name]]
        expected, timing = original.observation_from_points(plan, name, points)
        original.checked(root / (name + ".observation"), original.digest(expected))
        at = timing["observation"]
        row = dict(
            session=name,
            phase="development",
            source=expected["source"],
            status=expected["status"],
            reason=timing["reason"],
            start=timing["start"],
            due=timing["due"],
        )
        if at is not None:
            point = points[at["index"]]
            _require(point["deadline"] == points[0]["deadline"], "DEADLINE")
            row.update(
                known=point["booked"], book=point["sources"]["book"], mark=point["sources"]["mark"]
            )
        rows.append(row)
    return rows


def _action(row, occupied):
    """Separate the original terminal from the offline arm and simulated booking."""
    status = row["status"]
    decision = row.get("original")
    fill = row["fill"]
    prediction = row.get("prediction")
    rejection = row.get("original_source")
    if rejection is not None:
        _require(pin(rejection) and decision == "blocked", "REJECTION")
    if status == "WAIT":
        _require(not occupied and decision is None and fill is None, "WAIT")
        effect = "WAIT"
    elif status == "HOLD":
        _require(occupied and fill is None, "HOLD")
        effect = "HOLD"
    elif status in ("OPEN", "CLOSE"):
        _require(fill is not None and occupied == (status == "CLOSE"), "FILL")
        effect = "SIMULATED_" + status
    elif status == "FLAT" and row.get("decision") in ("enter_long", "enter_short"):
        _require(
            not occupied
            and fill is None
            and rejection
            and prediction
            and prediction["choice"] == "ENTER"
            and row.get("attempts")
            and row.get("blocked"),
            "NO_FILL",
        )
        effect = "NO_FILL"
    elif status == "FLAT" and prediction and prediction["choice"] == "WAIT":
        _require(not occupied and fill is None and rejection, "WAIT")
        effect = "WAIT"
    else:
        _require(fill is None, "UNBOUND_FILL")
        effect = (
            "NO_ACTION"
            if decision == "no_action"
            else "OBSERVE"
            if decision == "observe"
            else "UNRESOLVED"
        )
    return dict(
        status=status,
        original=decision,
        terminal="REJECTED_ENTRY" if rejection else decision,
        source=rejection,
        card=row.get("card"),
        effect=effect,
        blocked=row.get("blocked"),
        attempted=row.get("decision"),
        prediction=original.digest(prediction) if prediction else None,
        choice=prediction["choice"] if prediction else None,
        fill=fill["fill_id"] if fill else None,
    )


def _measurement(plan, name, phase, index, rows, tape, arms):
    """Reconcile both owner measurements to the first admissible independent exit book."""
    preds = [rows[k].get("prediction") for k in ("before", "after")]
    refs = [original.digest(p) if p else None for p in preds]
    item = dict(
        session=name,
        phase=phase,
        index=index,
        parents=refs,
        source=rows["before"].get("original_source"),
        status="UNPAIRED",
        training_target=False,
    )
    if not all(preds):
        return item
    a, b = preds
    card = a["card"]["body"]
    cut = card["decision_unix"]
    if not (
        item["source"]
        and item["source"] == rows["after"].get("original_source")
        and a["card_version"] == b["card_version"]
        and all(
            card[k] == b["card"]["body"][k]
            for k in ("decision_unix", "quantity_contracts", "side", "costs_quote", "inputs")
        )
    ):
        return item
    target = plan["target"]
    _require(
        cut == tape[index].reviewed
        and all(
            p["session"] == name and p["plan"] == target and p["authority"] == "NONE" for p in preds
        ),
        "BINDING",
    )
    due = cut + 60 * target["minutes"]
    item.update(
        start=cut,
        due=due,
        card=a["card_version"],
        quantity=card["quantity_contracts"],
        side=card["side"],
        quote=plan["quote"],
        choices=[p["choice"] for p in preds],
        versions=[p["model"] for p in preds],
        status="UNMEASURED",
    )
    results = []
    for k, ref in zip(("before", "after"), refs, strict=True):
        arm = arms[k]
        hits = [o for o in arm["opportunities"] if o["source"] == ref]
        _require(len(hits) + arm["pending"].count(ref) == 1, "RECEIPT")
        if not hits or hits[0]["opportunity"] is None:
            item.update(reason="PENDING" if not hits else "OWNER_UNMEASURED")
            return item
        o = hits[0]
        r = o["opportunity"]
        _require(
            o["training_target"] is False
            and r["source"] == ref
            and r["cycle"] == name
            and r["start"] == cut
            and r["target"] == due
            and r["known_at"] == o["known"],
            "MEASUREMENT",
        )
        results.append({j: v for j, v in r.items() if j != "source"})
    _require(results[0] == results[1], "PAIR")
    r = results[0]
    exit_point = next((s for s in tape[index + 1 :] if original.followup(s, cut, target)), None)
    _require(exit_point is not None and exit_point.reviewed == r["known_at"], "POINT")
    m = exit_point.market
    if m.trade_deadline != tape[index].market.trade_deadline:
        item.update(reason="DEADLINE_CHANGED")
        return item
    _require(
        r["side"] == item["side"]
        and r["quantity_contracts"] == item["quantity"]
        and r["quote"] == item["quote"]
        and Decimal(r["gross_quote"]) - Decimal(r["cost_quote"]) == Decimal(r["net_quote"]),
        "TERMS",
    )
    item.update(
        gross_quote=r["gross_quote"],
        cost_quote=r["cost_quote"],
        status="MEASURED",
        known=exit_point.booked,
        observed=exit_point.reviewed,
        book=m.source_hashes["book"],
        mark=m.source_hashes["mark"],
        hypothetical_net_quote=r["net_quote"],
        versus_flat=r["versus_flat"],
    )
    return item


def _session(root, plan, name, phase, tape, stamp):
    folder = root / name
    result = original.checked(folder / "result.json", stamp)
    head = result["head"]
    events = []
    measures = []
    for i in reversed(range(result["count"])):
        state = original.checked(folder / f"{i}.account", head)
        decision = original.checked(folder / f"{i}.decision", state["decision"])
        rows = decision["arms"]
        entry = dict(
            session=name,
            phase=phase,
            index=i,
            decision=state["decision"],
            account=head,
            previous=decision["parent"],
            time=tape[i].reviewed,
            mark=tape[i].market.source_hashes["mark"],
            book=tape[i].market.source_hashes["book"],
            arms={},
        )
        prior = (
            original.checked(folder / f"{i - 1}.account", decision["parent"])["states"]
            if i
            else None
        )
        for k in paper.ARMS:
            before = prior is not None and prior[k]["position"] is not None
            after = state["states"][k]["position"] is not None
            _require((before != after) == (rows[k]["fill"] is not None), "POSITION")
            entry["arms"][k] = _action(rows[k], before)
        events.append(entry)
        if any(r.get("prediction") for r in rows.values()):
            measures.append(_measurement(plan, name, phase, i, rows, tape, result["arms"]))
        head = decision["parent"]
    return events[::-1], measures[::-1]


def audit(root, sessions, *, registration, registration_pin, evidence, evidence_pin):
    """Read only the frozen case. Owner replay uses disposable scratch portfolios."""
    _require(
        capture.current_capture_binding_v0() is None and layers.SLOT3_TESTNET_L10_V1.get() is None,
        "OFFLINE",
    )
    reg, proof = read(registration, registration_pin), read(evidence, evidence_pin)
    _require(proof["registration"] == registration_pin and reg["schema"] == VERSION, "PARENT")
    key = reg["plan"]
    original.workspace(root)
    with original.verify_existing():
        plan = original.checked(root / "plan.json", key)
        lane = _calendar(plan, reg, sessions, proof)
        report = original.checked(root / "comparison.json", proof["comparison"])
        dev = report["development"]
        versions = original.models(root, key, dev)
        observations = _development(root, plan, sessions)
        events = []
        measurements = []
        for phase in PHASES[1:]:
            for name in plan[phase]:
                tape = sessions[name]
                stamp = paper.replay(root, key, dev, name, tape, trusted=proof["tapes"][name])
                _require(stamp == report["results"][name], "RESULT")
                actions, pairs = _session(root, plan, name, phase, tape, stamp)
                events.extend(actions)
                measurements.extend(pairs)
        _require(
            original.digest(paper.evaluate(root, key, dev, report["results"]))
            == proof["comparison"],
            "VERDICT",
        )
    independent([w for w in observations + measurements if w["status"] == "MEASURED"])
    return sealed(
        dict(
            schema=VERSION,
            registration=registration_pin,
            evidence=evidence_pin,
            plan=key,
            lane=lane,
            instrument=plan["target"]["instrument"],
            native=plan["target"]["native"],
            revision=plan["revision"],
            side=plan["target"]["side"],
            quote=plan["quote"],
            profile=reg["profile"],
            phase_checks=report["phases"],
            versions=[v["version"] for v in versions],
            development=observations,
            events=events,
            measurements=measurements,
            authority="NONE",
            training_allowed=False,
            realized_pnl=None,
        )
    )


def project(raw, report, *, report_pin):
    b = read(report, report_pin)
    keys = ("archive", "tests", "matrix", "n1")
    _require(
        set(b) == {"schema", "register", "authority", *keys}
        and b["schema"] == VERSION
        and b["register"] == start.REGISTER
        and b["authority"] == "NONE"
        and all(pin(b[k]) for k in keys),
        "REPORT",
    )
    return {
        k: dict(v, check=report_pin if v["first_case"] == "04b" else None)
        for k, v in start.routes(raw).items()
    }
