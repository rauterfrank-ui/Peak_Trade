"""Cost eligibility before the independent Shadow or Paper 5 publication only."""

from datetime import datetime
from math import isfinite
from scripts.ops.scheduled_test_slots_v1.journal import SURFACES

from scripts.ops.independent_paper_model_v1 import MINUTES, MIN_WINDOWS, digest
from scripts.ops.independent_shadow_history_v1 import fit_prior
from src.ops.integrated_paper_shadow_observation_session_v1.portfolio_economics_model_v1 import (
    PortfolioEconomicsModelParamsV1,
)
from src.ops.mf_membership_context_artifact_contract_v1 import (
    CAP22_TOP20_LIMIT,
    eligible_prefix_from_cap22_snapshot,
)


def _time(stamp):
    dt = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise ValueError("TEST_SELECTION_TIMESTAMP")
    return dt.timestamp()


def _screen(native, bundle, observed, *, lane):
    from src.ops.wallclock_full_canonical_decision_to_simulated_economics_runtime_bridge_hardening_v2.hardening_cycle_bridge_v2 import (
        _default_policies,
    )

    if type(lane) is not int or lane not in (1, 4, 5):
        raise ValueError("TEST_SELECTION_SCOPE")
    quote = bundle["ticker"]
    bid, ask = float(quote["bid_px"]), float(quote["ask_px"])
    acquired = _time(quote["capture_or_receive_timestamp"])
    event = int(quote["ticker_event_timestamp"]) / 1000
    if not (
        not bundle["failure_codes"]
        and quote["venue_native_id"] == native
        and 0 < bid <= ask
        and isfinite(ask)
        and 0 < event <= acquired <= observed
        and observed - event <= 300
    ):
        raise ValueError("TEST_SELECTION_QUOTE")
    rows = sorted(
        (
            int(x["ts_ms"]),
            float(x["mark_px"]),
            _time(x["receive_or_capture_timestamp"]),
            x["venue_native_id"],
        )
        for x in bundle["marks"]
        if x["confirm"] == "1"
    )[-61:]
    if not (
        len(rows) == 61
        and 0 <= observed - rows[-1][0] / 1000 - 60 <= 300
        and all(
            ts % 60000 == 0
            and 0 < px
            and isfinite(px)
            and ts / 1000 + 60 <= at <= observed
            and symbol == native
            for ts, px, at, symbol in rows
        )
        and all(b[0] - a[0] == 60000 for a, b in zip(rows, rows[1:]))
    ):
        raise ValueError("TEST_SELECTION_MARKS")
    prices = [v[1] for v in rows]
    train = prices[: -MINUTES - 1][-(MINUTES * MIN_WINDOWS + 1) :]
    model = fit_prior(
        dict(
            side="BUY",
            minutes=MINUTES,
            end=rows[-MINUTES - 2][0] / 1000 + 60,
            native=native,
            holdout=observed,
        ),
        train,
    )
    drift = model["versions"][-1]["gross"]
    params = PortfolioEconomicsModelParamsV1()
    # Indicative top-of-book only. The actual lot uses both sides of the fresh book.
    midpoint = bid + (ask - bid) / 2
    spread = (ask - bid) / midpoint
    costs = 2 * float(params.fee_rate_bps) / 10000 + max(
        spread, 2 * float(params.slippage_bps) / 10000
    )
    if lane == 5:
        from src.ops.bounded_peaktrade_system_composition_v1.zkp_paper_market_v1 import (
            PAPER_FEE_RATE,
        )

        # Paper charges fees on both legs with no artificial slippage floor.
        costs = 2 * float(PAPER_FEE_RATE) + spread
    floor = _default_policies().survival.min_net_edge
    net = abs(drift) - costs
    # The independent holdout must support the signed estimate. This is
    # a nomination filter only. Never seed the two-hit cursor with these marks.
    recent = (prices[-1] - prices[-1 - MINUTES]) / prices[-1 - MINUTES]
    if not all(map(isfinite, (drift, recent, costs, net))):
        raise ValueError("NONFINITE_SELECTION")
    aligned = recent * drift > 0
    return dict(
        eligible=net >= floor and net > 0 and (lane == 4 or aligned),
        recent=recent,
        aligned=aligned,
        drift=drift,
        spread=spread,
        cost=costs,
        net=net,
        minimum=floor,
        source=digest(bundle),
        event=event,
    )


def _nominate(rank, number, running, raw, observed, session):
    import re
    from src.ops.independent_shadow_clock_v1 import scope

    if not (
        type(number) is int
        and SURFACES.get(number) == ("PAPER_EXCHANGE" if number == 5 else "SHADOW")
        and isinstance(session, str)
        and (
            (number in (1, 4) and scope(session))
            or (number == 5 and re.fullmatch(r"pt-s5-[a-f0-9]{9}-[a-f0-9]{12}", session))
        )
        and session.startswith(f"pt-s{number}-")
        and number not in running
        and isfinite(observed)
    ):
        raise ValueError("TEST_SELECTION_SCOPE")
    ordered = list(eligible_prefix_from_cap22_snapshot(rank))
    eligible = eligible_prefix_from_cap22_snapshot(rank, n_value=CAP22_TOP20_LIMIT)
    ids = {r["canonical_instrument_id"]: r["venue_native_id"] for r in rank["ranked_candidates"]}
    if len(ordered) < number or len(set(ids.values())) != len(rank["ranked_candidates"]):
        raise ValueError("TEST_SELECTION_IDENTITY")
    original = ordered[number - 1]
    reserved = {
        inst for lane, inst in enumerate(ordered, 1) if lane != number and lane not in running
    }
    checked = []
    for inst in eligible:
        native = ids[inst]
        if native in running.values() or inst in reserved:
            result = dict(eligible=False, reason="OCCUPIED_OR_NOMINATED")
        else:
            try:
                result = _screen(native, raw[native], observed, lane=number)
            except (ValueError, TypeError, KeyError, OverflowError, AttributeError):
                result = dict(eligible=False, reason="MISSING_OR_INVALID_COST_INPUT")
        checked.append(dict(native=native, **result))
        if not result["eligible"]:
            continue
        if inst in ordered:
            ordered[ordered.index(inst)] = original
        ordered[number - 1] = inst
        return ordered, dict(
            session=session,
            lane=number,
            surface=SURFACES[number],
            authority="NONE",
            ranking=rank["integrity_digest"],
            selected=native,
            original=ids[original],
            observed=observed,
            checked=checked,
        )
    raise ValueError("NO_FREE_COST_ELIGIBLE_TEST_CONTRACT")


def _publish_membership(root, rank, raw, observed, session, number):
    """Use only the original ranking and the independent starter's private topology."""
    from src.ops.independent_slot_occupancy_v1 import active_contracts
    from src.ops.mf_membership_context_artifact_contract_v1 import (
        build_membership_context_artifact_v1,
        cap22_provenance_from_snapshot_file,
        write_membership_context_artifact_v1,
        read_membership_context_artifact_v1,
    )
    from src.ops.productive_futures_ranking_producer_v1.constants_v1 import SNAPSHOT_FILENAME
    from src.ops.nonlive_write_paths_v1 import require_nonlive_write_paths_v1
    from src.ops.full_core_live_path_composition_root_v1.natural_enter_cross_session_outcome_closure_v1.retention_v1 import (
        immutable_json_v1,
    )

    require_nonlive_write_paths_v1(root)
    provenance, document = cap22_provenance_from_snapshot_file(
        root / "ranking" / SNAPSHOT_FILENAME, source_relative_path="ranking/" + SNAPSHOT_FILENAME
    )
    if document != rank.to_dict() or (root / "topology").exists():
        raise ValueError("TEST_SELECTION_GENERATION")
    ordered, audit = _nominate(document, number, active_contracts(), raw, observed, session)
    membership = build_membership_context_artifact_v1(
        ordered_instrument_ids=ordered,
        cap22_provenance=provenance,
        bootstrap=True,
        prior_membership_reference=None,
    )
    immutable_json_v1(
        root / ("paper-cost-check.json" if number == 5 else "shadow-cost-check.json"), audit
    )
    write_membership_context_artifact_v1(membership, store_root=root / "membership")
    if membership != read_membership_context_artifact_v1(
        membership.instance_id, store_root=root / "membership"
    ):
        raise ValueError("TEST_MEMBERSHIP_READBACK")
    return membership


def publish_paper5_membership(root, rank, raw, observed, session):
    """Use only the independent Paper 5 nomination. No other session is reassigned."""
    return _publish_membership(root, rank, raw, observed, session, 5)
