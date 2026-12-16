"""Non-authoritative packet evidence for ranked Paper. All displayed intervals are ms."""

from datetime import datetime
import json
import logging
from time import perf_counter_ns

from src.ops.full_core_live_path_composition_root_v1.natural_enter_cross_session_outcome_closure_v1.retention_v1 import (
    immutable_json_v1,
)
from src.ops.p5_productive_layered_core_authority_seam_v1.occupied_mark_state_v1 import (
    read_occupied_scope_mark_snapshot_v1,
)


def elapsed(start, end):
    if start is None or end is None or end < start:
        return None
    return round((end - start) * 1000, 3)


def _volume(market):
    for row in market.candles_payload["data"]:
        if len(row) == 9 and row[-1] == "1" and int(row[0]) == market.g17_c1_open_unix * 1000:
            return dict(
                open_ms=int(row[0]),
                contracts=row[5],
                base=row[6],
                quote=row[7],
                currency=market.slot.quote_currency,
                sha256=market.source_hashes["trade-candles"],
            )
    return None


def record(root, slot, folder, host, episode, market, result, start, acquired, now):
    finished = perf_counter_ns()
    try:
        path = folder / "market-timing.json" if folder else root / "initial-market-timing.json"
        status = result.get("status", "CAPTURE_BLOCKED")
        mark = book = received = signal = confirmed = review = None
        row = dict(
            schema="paper.market_timing.v1",
            authority="NONE",
            session=root.name,
            lane=slot.lane_id,
            instrument=slot.native_id,
            capture=folder.name if folder else "0",
            episode=episode,
            status=status,
            reason=result.get("reason"),
            reasons=result.get("reason_codes", []),
            decision=result.get("decision_id"),
            ended_at=now,
            started_mono_ns=start,
            finished_mono_ns=finished,
            capture_ms=None if start is None else round((acquired - start) / 1e6, 3),
            processing_ms=round((finished - acquired) / 1e6, 3),
        )
        if market is not None:
            mark, book = market.market_event_unix, market.book_event_unix
            received = datetime.fromisoformat(
                market.mark_acquired_at.replace("Z", "+00:00")
            ).timestamp()
            row.update(mark_sha256=market.source_hashes["mark"], volume_1m=_volume(market))
            funding = (market.source_observations or {}).get("funding")
            if funding is not None:
                funding_received = datetime.fromisoformat(
                    funding.acquired_at_utc.replace("Z", "+00:00")
                ).timestamp()
                row.update(
                    funding_event_ms=int(funding.payload["data"][0]["ts"]),
                    funding_received=funding_received,
                    funding_known=getattr(funding, "known", None),
                    funding_receipt_to_ready_ms=elapsed(
                        funding_received, getattr(funding, "known", None)
                    ),
                    funding_receipt_to_packet_ms=elapsed(funding_received, market.observed_unix),
                    funding_receipt_to_result_ms=elapsed(funding_received, now),
                    funding_sha256=funding.body_sha256,
                    replaced_stale_get=bool(
                        folder and (folder / "stale-get" / "receipts.json").is_file()
                    ),
                    funding_source=funding.transport_class,
                    funding_generation=getattr(funding, "generation", None),
                    funding_age_ms=elapsed(int(funding.payload["data"][0]["ts"]) / 1000, now),
                )
        elif folder and (folder / "receipts.json").is_file():
            meta = json.loads((folder / "receipts.json").read_bytes())
            if "mark" in meta:
                received = datetime.fromisoformat(
                    meta["mark"]["acquired_at_utc"].replace("Z", "+00:00")
                ).timestamp()
                row["mark_sha256"] = meta["mark"]["body_sha256"]
            if "funding" in meta:
                row["funding_sha256"] = meta["funding"].get("body_sha256")
                row["funding_received"] = datetime.fromisoformat(
                    meta["funding"]["acquired_at_utc"].replace("Z", "+00:00")
                ).timestamp()
                row["funding_generation"] = meta["funding"].get("generation")
                row["funding_source"] = meta["funding"].get("transport_class") or meta[
                    "funding"
                ].get("schema")
        if host is not None:
            scope = read_occupied_scope_mark_snapshot_v1(host.cursor_root)
            if scope and scope["mark"].get("pending_reversal_episode_id") == episode:
                signal = scope["mark"]["event_unix"]
                row.update(trigger_scope=scope["digest"], cycle=scope["mark"]["cycle_id"])
            candidate = getattr(host, "retry_review", None)
            if candidate and candidate["event"] == mark and candidate["scope"] == scope:
                review = {k: v for k, v in candidate.items() if k != "scope"}
        fill = result.get("fill") or {}
        if status == "NET_REVERSAL_BOOKED" and host.confirmed_ns:
            confirmed = host.confirmed_ns / 1e9
        elif status == "FIRST_FILL_BOOKED":
            confirmed = now  # upper bound at host return, not a reversal receipt
        row.update(
            mark_event=mark,
            mark_received=received,
            book_event=book,
            signal_event=signal,
            retry_review=review,
            fill_id=fill.get("fill_id"),
            fill_at=fill.get("event_time_unix"),
            confirmed_at=confirmed,
            signal_to_result_ms=elapsed(signal, now),
            signal_to_confirmation_ms=elapsed(signal, confirmed),
            receipt_to_confirmation_ms=elapsed(received, confirmed),
            book_to_confirmation_ms=elapsed(book, confirmed),
            mark_to_confirmation_ms=elapsed(mark, confirmed),
            receipt_to_fill_ms=elapsed(received, fill.get("event_time_unix")),
        )
        immutable_json_v1(path, row)
    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        AttributeError,
        RuntimeError,
    ) as exc:
        logging.getLogger(__name__).warning("Paper timing unavailable: %s", type(exc).__name__)
