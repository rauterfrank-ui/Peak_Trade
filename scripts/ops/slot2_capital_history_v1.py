"""Branch B only. Replay independently recorded Paper 2 holds over closed fill intervals."""

from decimal import Decimal
from hashlib import sha256
from pathlib import Path

from scripts.ops.prepare_scheduled_learning_v1 import _read
from scripts.ops.scheduled_test_slots_v1.journal import require
from src.ops.bounded_peaktrade_system_composition_v1.slot2_paper_capital_v1 import (
    FIELD,
    MODEL,
    booking_event,
)
from src.ops.bounded_peaktrade_system_composition_v1.xperp_paper_episode_outcome_v1 import _utc
from src.ops.exit_policy_producer_binding_v1.models_v1 import canonical_digest_v1 as digest
from src.ops.productive_futures_accounting_runtime_binding_v1.accounting_engine_v1 import (
    ProductiveFuturesAccountingSessionV1,
)


def episode_digest(source):
    return digest([e["source_digest"] for e in source["episodes"]])


def _verify_event(archive, identity, plan, booking, prior):
    require(FIELD in booking, "B_SLOT2_CAPITAL_GAP")
    _, history = archive.episode(identity)
    account = ProductiveFuturesAccountingSessionV1.from_durable_dict(
        history["accounting_checkpoint"]
    )
    event = booking_event(archive.profile["ranked_config"], account, plan, booking, prior)
    require(
        history["fills"][-1] == booking["fill"] and digest(event) == digest(booking[FIELD]),
        "B_SLOT2_CAPITAL_EVENT_CHANGED",
    )
    return event


class Slot2CapitalHistory:
    """Only receives the archive that the original Paper execution reader verified."""

    archive = None

    def child(self, parent, run):
        packet = parent["packet"]
        source = packet["source"]
        session = run.session(2)
        profile = _read(
            Path(__file__).resolve().parents[2] / "docs/ops/specs/B_CAPITAL_LANE_2_V1.json"
        )
        profile.pop("example")
        require(
            profile["contract_id"] == "B_CAPITAL_LANE_2_V1"
            and profile["measurement"] == "B_CAPITAL_TIME_V1"
            and profile["phase"] == "OFFLINE_SIMULATION_ONLY"
            and profile["clock"] == "PAPER_FILL_UNIX"
            and profile["model"] == MODEL
            and profile["guard"] == "CLOSE_OPEN_ONE_FILL"
            and profile["source_marker"] == "slot2_book"
            and profile["authority"] == packet["authority"] == "NONE"
            and profile["lane"] == "LANE_2"
            and packet["identity"] == dict(profile["parent"], session=session, run=run.identity())
            and source["kind"] == profile["source_kind"] == "SIMULATED_CLOSED_EPISODES"
            and source["open_successor_excluded"] is True
            and digest(packet) == parent["content_digest"]
            and digest(packet["identity"]) == parent["key"],
            "B_SLOT2_CAPITAL_PARENT_MISMATCH",
        )
        archive = self.archive
        require(archive is not None and FIELD in archive.opening, "NO_RESERVATION_HISTORY")
        require(
            archive.slot.lane_id == "LANE_2"
            and archive.root.name == session
            and archive.profile["repository_sha"] == packet["revision"] == run.sha
            and archive.slot.instrument_id == packet["instrument"]
            and archive.slot.native_id == packet["native"]
            and archive.profile["ranked_config"]["n5_source"]["selection_digest"]
            == packet["initial_selection"]
            == source["selection"]
            and archive.window["started_at"] == source["started_at"]
            and archive.read("opening-fill.json") == archive.opening,
            "B_SLOT2_CAPITAL_ARCHIVE_MISMATCH",
        )
        chain = archive.closed()
        require(list(chain) == [e["episode"] for e in source["episodes"]], "B_SLOT2_CAPITAL_CHAIN")
        events = []
        integral = Decimal(0)
        for row in source["episodes"]:
            original, successor, booking = chain[row["episode"]]
            if not events:
                events.append(
                    _verify_event(
                        archive, original, archive.read("opening-plan.json"), archive.opening, None
                    )
                )
            current = events[-1]
            following = _verify_event(archive, successor, booking["plan"], booking, current)
            opening, closing = row["fills"]
            execution = row["execution"]
            require(
                current["fill"] == opening["fill_id"]
                and following["fill"]
                == closing["fill_id"]
                == execution["account_after"]["last_fill"]
                and current["decision"] == opening["decision_id"]
                and following["decision"] == closing["decision_id"]
                and opening["episode_fill_role"] == "OPEN"
                and closing["episode_fill_role"] == "CLOSE"
                and opening["fill_event_at_utc"] == _utc(float(current["effective_at"]))
                and closing["fill_event_at_utc"] == _utc(float(following["effective_at"]))
                and row["currency"] == current["currency"] == archive.slot.quote_currency
                and Decimal(current["after"]) == Decimal(execution["initial_margin_required_quote"])
                and Decimal(following["equity"]) == Decimal(execution["account_after"]["equity"]),
                "B_SLOT2_CAPITAL_ALLOCATION",
            )
            # One reversal ends this interval and establishes the next. The final
            # successor has no observed duration beyond its own opening fill.
            seconds = Decimal(following["effective_at"]) - Decimal(current["effective_at"])
            integral += Decimal(current["after"]) * seconds
            events.append(following)
        start, end = events[0]["effective_at"], events[-1]["effective_at"]
        require(
            Decimal(str(source["started_at"]))
            <= Decimal(start)
            <= Decimal(end)
            <= Decimal(str(packet["returned_at"]))
            and archive.manifest.read_bytes() == archive.manifest_raw,
            "B_SLOT2_CAPITAL_WINDOW",
        )
        identity = dict(
            parent_key=parent["key"],
            parent_digest=parent["content_digest"],
            contract=profile["contract_id"],
            profile_digest=digest(profile),
            model=MODEL,
            lane="LANE_2",
            session=session,
            measurement=profile["measurement"],
            clock=profile["clock"],
            start=start,
            end=end,
            archive_sha256=sha256(archive.manifest_raw).hexdigest(),
            episode_digest=episode_digest(source),
        )
        measurement = dict(
            identity=identity,
            authority="NONE",
            scope=profile["phase"],
            returned_at=packet["returned_at"],
            currency=events[0]["currency"],
            events=events,
            last_checkpoint=events[-1],
            occupied_seconds=str(Decimal(end) - Decimal(start)),
            simulated_bound_capital_hours=str(integral / 3600),
            right_censored=True,
        )
        return dict(key=digest(identity), packet=measurement, content_digest=digest(measurement))
