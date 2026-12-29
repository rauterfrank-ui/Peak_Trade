"""07d. Offline, source-specific comparisons for one five-role study."""

from dataclasses import replace
from decimal import Decimal as D
import math
from fractions import Fraction

from scripts.ops.scheduled_test_slots_v1.journal import require
from src.experiments import canonical_advanced_search_v1 as search
from src.experiments import canonical_reality_gap_store_v1 as sl
from src.experiments import research_quote_evidence_v1 as quote
from src.experiments.f2_meta_cost_model_follow_up_v1 import build_f2_meta_cost_model_follow_up_v1
from src.experiments.canonical_reality_gap_store_persist_v1 import CanonicalRealityGapStoreV1
from src.experiments.double_play_comparison_lock_v1 import pin, read, sealed
from src.experiments.scheduled_core_learning_v1 import _utc
from src.ops.productive_futures_accounting_runtime_binding_v1.accounting_engine_v1 import (
    accounting_decimal_context_v1,
)
from src.learning import stunde_null_accounting_v1 as accounts
from src.learning import stunde_null_slot3_public_v1 as public
from src.learning import stunde_null_v1 as start
from src.learning.deterministic_decision_outcome_v0 import (
    self_learning_provenance_eligibility_v1 as gate,
)
from src.learning.stunde_null_attribution_v1 import _offline
from src.ops.slot3_testnet_diagnostics_v1 import reaction

VERSION = "stunde_null_slot3_gaps.v1"
LIMITS = dict(
    authority="NONE",
    training_allowed=False,
    registration_allowed=False,
    productive_apply_authorized=False,
    start_allowed=False,
    automatic_follow_up=False,
)
# This adapter uses the paper owner's leg allocations. It is not a global unit table.
MEASURES = {
    "fee": ("bps", "FEES_ON_TURNOVER"),
    "slippage": ("bps", "SLIPPAGE_IN_FILL_ON_TURNOVER"),
    "funding": (None, "NEGATED_SIGNED_FUNDING"),
    "fill": ("ratio", "TERMINAL_OPEN_FILLED_OVER_REQUESTED"),
    "latency": ("ms", "LOCAL_DECISION_TO_BOOKING"),
    "spread": ("bps", "PUBLIC_FULL_SPREAD"),
    "pnl": (None, "CLOSED_EPISODE_NET"),
}


def _metric(name, policy, observed, currency):
    require(name in sl.GAP_DIMENSIONS and name in MEASURES, "S4_DIMENSION")
    unit, meaning = MEASURES[name]
    unit = unit or currency
    expected, tolerance = policy["expected"], policy["threshold"]
    require(
        set(policy) == {"expected", "threshold", "unit", "meaning"}
        and (policy["unit"], policy["meaning"]) == (unit, meaning)
        and all(
            type(n) in (float, int) and math.isfinite(n) for n in (expected, tolerance, observed)
        )
        and tolerance >= 0
        and (name not in ("fee", "slippage", "latency", "spread") or min(expected, observed) >= 0)
        and (name != "fill" or (0 <= expected <= 1 and 0 <= observed <= 1)),
        "S4_SEMANTICS",
    )
    return sl.RealityGapDimensionV1(name, expected, observed, tolerance, unit)


def _ns(instant):
    return int(_utc(instant).value)


def _time(clock, entry):
    require(
        clock["decision"] == entry["decision_id"]
        and clock["fill"] == entry["fill_id"]
        and clock["stages"] == ["DECISION", "BOOKING_READBACK"],
        "S4_STAGE",
    )
    a, b = [
        reaction.point(x["process_clock"], x["monotonic_ns"])
        for x in (clock["start"], clock["end"])
    ]
    result = reaction.elapsed_ms(a, b)
    require(result is not None, "S4_CLOCK")
    return result


@accounting_decimal_context_v1()
def _paper(scope, rule, role, original, cutoff, frozen):
    """Cold-reconcile a single closed 05c episode before using its allocated legs."""
    slot = role["slot"]
    packet, capital, turns = [original[k] for k in ("packet", "capital", "turns")]
    result = accounts.archive(
        packet,
        capital,
        turns,
        source_pin=packet["sha256"],
        capital_pin=capital["sha256"],
        comparison_pin=turns["sha256"],
    )["body"]
    source = packet["body"]["packet"]
    (observed,) = result["rows"]
    (ep,) = source["source"]["episodes"]
    entry, exit_leg = ep["fills"]
    ex = ep["execution"]
    cost = observed["costs"]
    binding = rule["paper"][str(slot)]
    # Decision and fill identifiers can repeat across two isolated sessions.
    parent = dict(session=role["session"], source=observed["source"], episode=ep["episode"])
    require(
        all(
            v["parent"] == parent
            for v in (
                original["opening"],
                original["clock"],
                original["references"]["entry"],
                original["references"]["close"],
            )
        ),
        "S4_LEG_PARENT",
    )
    require(
        role["surface"] == "PAPER_EXCHANGE"
        and slot in (2, 5)
        and source["identity"]["slot"] == slot
        and source["identity"]["session"] == role["session"]
        and source["identity"]["run"] == scope["run"]
        and source["initial_selection"] == scope["selection"]
        and all(scope[k] == source[k] for k in ("instrument", "native", "revision"))
        and observed["experiment"] == binding["experiment"]
        and pin(binding["experiment"])
        and result["status"] == "ARCHIVE_ONLY"
        and cost["status"] == "OBSERVED"
        and (ep["episode"], entry["decision_id"]) == (binding["episode"], binding["decision"])
        and ex["entry"]["book_side"] == binding["entry_side"]
        and ex["currency"] == binding["currency"] == rule["currency"]
        and ex["settlement_currency"] == binding["settlement"]
        and all(
            ex[k] == binding[k]
            for k in ("base_per_contract", "fee_rate", "fee_model", "funding_model")
        )
        and len(binding["pricing"]) == 2
        and binding["pricing"] == [ex[k]["price_source"] for k in ("entry", "close")],
        "S4_PAPER_SCOPE",
    )
    start_ns, end_ns = (_ns(x["fill_event_at_utc"]) for x in (entry, exit_leg))
    require(
        scope["starts"] * 10**9
        <= _ns(entry["decision_observed_at_utc"])
        <= start_ns
        < end_ns
        <= _ns(ep["observed_at"])
        <= source["returned_at"] * 10**9
        < cutoff
        and end_ns <= scope["ends"] * 10**9
        and end_ns - start_ns == binding["holding_ns"]
        and _ns(entry["decision_observed_at_utc"]) > frozen,
        "S4_HORIZON",
    )
    size = D(ex["base_per_contract"])
    for fill, key in ((entry, "entry"), (exit_leg, "close")):
        leg = ex[key]
        quantity = D(fill["episode_contracts"])
        ref = original["references"][key]
        price = D(ref["price"])
        paid = D(leg["fill_price"])
        move = (paid - price) if leg["book_side"] == "ASK" else (price - paid)
        require(
            ref["decision"] == fill["decision_id"]
            and price > 0
            and ref["basis"] == binding["reference_basis"] == "PRE_DECISION_MARK"
            and frozen < _ns(ref["known"]) <= _ns(fill["decision_observed_at_utc"])
            and max(move, D(0)) * quantity * size == D(fill["slippage"]),
            "S4_SLIPPAGE",
        )
        require(
            size > 0
            and quantity > 0
            and D(leg["fill_price"]) * quantity * size == D(fill["notional"])
            and D(fill["fee"]) == D(fill["notional"]) * D(binding["fee_rate"]),
            "S4_NOTIONAL",
        )
    order = original["opening"]
    requested = D(binding["requested"])
    filled = D(entry["episode_contracts"])
    require(
        order["decision"] == entry["decision_id"]
        and order["fill"] == entry["fill_id"]
        and order["terminal"] is True
        and D(order["requested"]) == requested
        and D(order["cumulative"]) == filled == D(ex["entry"]["book_contracts"])
        and 0 < filled <= requested,
        "S4_FILL",
    )
    raw = dict(
        fee=float(cost["fee_bps_on_turnover"]),
        slippage=float(cost["slippage_bps_on_turnover"]),
        funding=-float(cost["funding_signed_quote"]),
        fill=float(Fraction(filled) / Fraction(requested)),
        latency=_time(original["clock"], entry),
        pnl=float(observed["net"]),
    )
    return raw, observed["source"], source["returned_at"]


def _record(identity, surface, metrics, policy, refs, created, proof=None):
    rec = sl.build_canonical_reality_gap_record_v1(
        sl.CanonicalRealityGapRecordRequestV1(
            experiment_identity=identity,
            observed_surface=surface,
            metric_definitions=quote.METRIC if proof else VERSION,
            threshold_policy_digest=policy,
            gap_dimensions=metrics,
            evidence_refs=refs,
            created_at=created,
            research_quote_evidence=proof,
        )
    )
    return sl.canonical_record_payload(rec)


def _half(scope, rule, proof, identity, eid, cutoff, prior_ns):
    # A separate prospective ticker observation. Never halve a Paper fill cost.
    plan = proof["plan"]
    half = rule["half"]
    require(
        set(half) == {"expected", "threshold", "unit", "meaning", "memory_digest", "registered"}
        and (half["unit"], half["meaning"]) == ("bps", "PUBLIC_HALF_SPREAD")
        and pin(half["memory_digest"])
        and plan["registered"] == half["registered"]
        and plan["model_half_spread_bps"] == half["expected"]
        and plan["tolerance_bps"] == half["threshold"]
        and plan["memory_digest"] == half["memory_digest"]
        and plan["scheduled_contract"]["native"] == scope["native"]
        and plan["scheduled_contract"]["kind"]
        == {"linear_perpetual": "SWAP", "linear_dated_future": "FUTURES"}[
            scope["instrument"].split(":")[1]
        ]
        and prior_ns < _ns(plan["registered"]) < _ns(proof["received"]) < cutoff
        and _ns(proof["received"]) <= scope["ends"] * 10**9,
        "S4_QUOTE_PLAN",
    )
    refs = [
        dict(kind=sl.EVIDENCE_KIND_EXPERIMENT_RECORD, ref=eid, digest=plan["memory_digest"]),
        dict(
            kind=sl.ARTIFACT_KIND_STORE_RELATIVE_REF,
            ref="observation.json",
            digest=quote.evidence_digest(proof),
        ),
    ]
    return _record(
        identity,
        quote.SURFACE,
        [
            sl.RealityGapDimensionV1(
                "spread", half["expected"], quote.observed_bps(proof), half["threshold"], "bps"
            )
        ],
        quote.evidence_digest(plan),
        refs,
        proof["received"],
        proof,
    )


def _episode(scope, rule, role, original, cutoff, memory, frozen):
    raw, source, returned = _paper(scope, rule, role, original, cutoff, frozen)
    slot = str(role["slot"])
    policy = rule["paper"][slot]["metrics"]
    require(set(policy) == set(raw) == set(MEASURES) - {"spread"}, "S4_DIMENSIONS")
    metrics = [_metric(k, policy[k], v, rule["currency"]) for k, v in raw.items()]
    created = original["available"]
    require(returned * 10**9 <= _ns(created) < cutoff, "S4_LATE")
    refs = [
        dict(
            kind=sl.EVIDENCE_KIND_EXPERIMENT_RECORD,
            ref=memory["experiment_id"],
            digest=memory["integrity"]["content_sha256"],
        ),
        dict(
            kind=sl.ARTIFACT_KIND_STORE_RELATIVE_REF,
            ref="paper-" + slot + ".json",
            digest=quote.evidence_digest(original),
        ),
    ]
    rec = _record(
        memory["experiment_identity"],
        role["surface"],
        metrics,
        quote.evidence_digest(
            dict(binding=rule["paper"][slot], slot=slot, selection=scope["selection"])
        ),
        refs,
        created,
    )
    sl.validate_gap_parent_v1(memory, rec)
    return rec, source


def _study(base, run, study, study_pin, receipt_pin, cutoff, policy, policy_pin):
    rule = read(policy, policy_pin)
    f = read(study, study_pin)
    bundle = public.study_roles(
        base,
        run,
        study,
        plan_pin=study_pin,
        mode=f["mode"],
        cutoff_ns=cutoff,
        receipt_pin=receipt_pin,
    )
    common = bundle["body"]["shared"]["body"]
    q = common["question"]
    scope = q["scope"]
    require(
        common["comparison"] == policy_pin
        and rule["schema"] == VERSION
        and rule["authority"] == "NONE"
        and set(rule["paper"]) == {"2", "5"}
        and rule["currency"] == q["quote_currency"]
        and rule["scope"] == scope
        and rule["mode"] == f["mode"]
        and type(rule["registered_ns"]) is int
        and scope["starts"] * 10**9 <= rule["registered_ns"] <= f["frozen_ns"]
        and q["observed_surface"] == "PUBLIC_BOOK"
        and q["fill_source"] == "NO_FILL",
        "S4_STUDY",
    )
    return rule, bundle, q


def evaluate(
    base,
    run,
    study,
    policy,
    evidence,
    *,
    study_pin,
    receipt_pin,
    policy_pin,
    evidence_pin,
    cutoff_ns,
):
    """Compare two independent paper episodes and two distinct spread observations."""
    _offline()
    rule, bundle, q = _study(
        base, run, study, study_pin, receipt_pin, cutoff_ns, policy, policy_pin
    )
    data = read(evidence, evidence_pin)
    scope = q["scope"]
    memory = data["memory"]
    identity = memory["experiment_identity"]
    require(
        rule["dataset"] == identity["dataset_digest"]
        and data["study"] == study_pin
        and set(data) == {"study", "memory", "paper", "quote"}
        and set(data["paper"]) == {"2", "5"}
        and memory["completeness"] == "COMPLETE"
        and identity["git_sha"] == scope["revision"]
        and _ns(memory["created_at"]) <= rule["registered_ns"]
        and rule["half"]["memory_digest"] == memory["integrity"]["content_sha256"],
        "S4_PARENT",
    )
    require(
        rule["models"] == {k: identity[v] for k, v in sl.GAP_DIMENSION_IDENTITY_BINDINGS.items()},
        "S4_MODEL",
    )
    full = _metric("spread", rule["full"], float(q["observed_bps"]), rule["currency"])
    # The 07a book belongs to PUBLIC_BOOK. It is not a new ticker or a fill.
    (full_row,) = sl._evaluate_dimensions([full], identity)
    half = _half(
        scope,
        rule,
        data["quote"],
        identity,
        memory["experiment_id"],
        cutoff_ns,
        bundle["body"]["shared"]["body"]["cutoff_ns"],
    )
    sl.validate_gap_parent_v1(memory, half)
    paper = {}
    sources = set()
    for slot in (2, 5):
        role, _ = public.read_role(
            bundle, bundle_pin=bundle["sha256"], slot=slot, run=run, mode=rule["mode"]
        )
        rec, source = _episode(
            scope,
            rule,
            role,
            data["paper"][str(slot)],
            cutoff_ns,
            memory,
            study["body"]["frozen_ns"],
        )
        require(source not in sources, "S4_SHARED_EPISODE")
        sources.add(source)
        paper[str(slot)] = rec
    return sealed(
        dict(
            schema=VERSION,
            **LIMITS,
            policy=policy_pin,
            evidence=evidence_pin,
            study=study_pin,
            cutoff_ns=cutoff_ns,
            roles=bundle,
            full=full_row,
            quote=half,
            paper=paper,
        )
    )


def _verified(report, anchor, store):
    _offline()
    result = read(report, anchor)
    require(
        result["schema"] == VERSION and all(result[k] == v for k, v in LIMITS.items()), "S4_REPORT"
    )
    archive = CanonicalRealityGapStoreV1(store)
    for record in [*result["paper"].values(), result["quote"]]:
        saved = archive.get(record["reality_gap_record_id"])
        require(sl.canonical_record_payload(saved) == record, "S4_GAP_CHANGED")
    return result


def _checks(rows):
    return [
        dict(dimension=r["name"], model=r["identity_digest"], unit=r["unit"])
        for r in rows
        if r["name"] in sl.GAP_DIMENSION_IDENTITY_BINDINGS and r["observed"] > r["expected"]
    ]


def read_role(report, *, report_pin, run, slot, mode, store):
    """No pooling of fills, account results or modelling errors across roles."""
    b = _verified(report, report_pin, store)
    bundle = b["roles"]
    role, shared = public.read_role(
        bundle, bundle_pin=bundle["sha256"], slot=slot, run=run, mode=mode
    )
    require(shared["comparison"] == b["policy"] and shared["plan"] == b["study"], "S4_ROLE")
    own = b["paper"].get(str(slot))
    return sealed(
        dict(
            schema=VERSION,
            **LIMITS,
            case=report_pin,
            consumer=role,
            instrument=shared["question"]["scope"]["instrument"],
            native=shared["question"]["scope"]["native"],
            currency=shared["question"]["quote_currency"],
            dataset=b["quote"]["experiment_identity"]["dataset_digest"],
            full=b["full"],
            half=b["quote"]["dimension_results"][0],
            episode=own["reality_gap_record_id"] if own else None,
            results=own["dimension_results"] if own else [],
            cost_checks=_checks(own["dimension_results"]) if own else [],
        )
    )


def _gate(record):
    # The direct legacy search validates integrity and time but not the archive boundary.
    gate.require_learning_surface_v1(record["observed_surface"])
    require(record["observed_surface"] == quote.SURFACE, "S4_PUBLIC_ONLY")
    sl.validate_canonical_reality_gap_record_v1(record)


def search_quote(report, request, *, report_pin, store):
    """One bounded, explicitly requested readback. Return only the disposition of its region."""
    b = _verified(report, report_pin, store)
    require(
        len(request.reality_gap_records) == 1
        and not request.failure_records
        and not request.meta_learning_signals
        and request.meta_learning_identity is None
        and request.parent_experiment_identity is None
        and request.retest_reason is None
        and _ns(request.created_at) > b["cutoff_ns"],
        "S4_REQUEST",
    )
    record = sl.canonical_record_payload(request.reality_gap_records[0])
    _gate(record)
    require(record == b["quote"], "S4_FOREIGN_QUOTE")
    result = search.build_canonical_advanced_search_v1(
        replace(request, reality_gap_records=(b["quote"],))
    )
    hits = [r for r in result["candidates"] if r["experiment_id"] == record["experiment_id"]]
    require(len(hits) == 1, "S4_REGION")
    return sealed(
        dict(
            schema=VERSION,
            **LIMITS,
            case=report_pin,
            experiment=record["experiment_id"],
            gap=record["reality_gap_record_id"],
            status=hits[0]["status"],
            proposals=len(result["offline_experiment_requests"]),
        )
    )


def review_cost(view, *, view_pin, dimension, meta_record, meta_pin, proposal_id, grid, grid_pin):
    """Match an independently issued SL11 research proposal. Never mint one from a Paper result."""
    _offline()
    data = read(view, view_pin)
    require(
        data["schema"] == VERSION
        and all(data[k] == v for k, v in LIMITS.items())
        and type(data["consumer"]["slot"]) is int
        and data["consumer"]["slot"] in (2, 5)
        and data["consumer"]["surface"] == "PAPER_EXCHANGE"
        and dimension in sl.GAP_DIMENSION_IDENTITY_BINDINGS
        and pin(data["episode"])
        and data["cost_checks"] == _checks(data["results"]),
        "S4_COST_ROLE",
    )
    checks = [v for v in data["cost_checks"] if v["dimension"] == dimension]
    require(len(checks) == 1, "S4_COST_QUESTION")
    model = checks[0]["model"]
    require(
        pin(model) and checks[0]["unit"] == (MEASURES[dimension][0] or data["currency"]),
        "S4_COST_UNIT",
    )
    proposals = [r for r in meta_record["research_proposals"] if r["proposal_id"] == proposal_id]
    require(len(proposals) == 1 and proposals[0]["target"] == model, "S4_COST_PROPOSAL")
    result = build_f2_meta_cost_model_follow_up_v1(
        meta_record=meta_record,
        expected_meta_identity=meta_pin,
        proposal_id=proposal_id,
        f2_result_path=grid,
        expected_f2_execution_digest=grid_pin,
    )
    require(
        result["dimension"] == dimension
        and result["cost_model_digest"] == model
        and result["instrument_id"] == data["instrument"]
        and result["native_instrument_id"] == data["native"]
        and result["dataset_digest"] == data["dataset"]
        and result["authority"] == "NONE",
        "S4_COST_GRID",
    )
    return sealed(
        dict(
            schema=VERSION,
            **LIMITS,
            view=view_pin,
            proposal=proposal_id,
            grid=grid_pin,
            dimension=dimension,
            model=model,
            disposition=result["disposition"],
        )
    )


def project(raw, report, *, report_pin):
    body = read(report, report_pin)
    keys = ("metrics", "origins", "roles", "tests", "n1")
    require(
        set(body) == {"schema", "register", "authority", *keys}
        and body["schema"] == VERSION
        and body["register"] == start.REGISTER
        and body["authority"] == "NONE"
        and all(pin(body[k]) for k in keys)
        and len({body[k] for k in keys}) == len(keys),
        "REPORT",
    )
    return {
        k: dict(v, check=report_pin if v["first_case"] == "07d" else None)
        for k, v in start.routes(raw).items()
    }
