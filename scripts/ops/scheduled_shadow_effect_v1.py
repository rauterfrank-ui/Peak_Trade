"""Prospective paired Shadow and entry diagnostics. No authority or learning writes."""

from datetime import timedelta
from decimal import Decimal
from hashlib import sha256
import json

from scripts.ops import scheduled_shadow_forecast_v1 as fw
from scripts.ops.scheduled_test_slots_v1.journal import require
from src.experiments.canonical_research_prepared_execution_v1 import digest_v1, publish_v1, read_v1
from src.experiments.scheduled_core_learning_v1 import _safe, _utc, _z
from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.constants_v1 import (
    DEFAULT_MAX_STALE_SECONDS,
)

PAIR = "FIRST_FULL_UTC_HOUR_RANK_1_MINUS_RANK_4"
HOUR = timedelta(hours=1)


def schedule(plan):
    """Cover both ends of a two-hour run straddling UTC hours."""
    start = _utc(plan["request"]["horizon_start_time_utc"])
    return dict(
        pair=PAIR,
        method="DISPATCH_PERSISTENCE",
        mean=plan["prior_hour"],
        targets=[_z(start + i * HOUR) for i in (0, 1, 2)],
        authority="NONE",
    )


def _book(evidence, ledger, item, start, slot):
    raw = _safe(evidence, "evidence_manifest.sha256").read_bytes()
    require(sha256(raw).hexdigest() == ledger["manifest"] == item["manifest_digest"], "NET_PARENT")
    pins = {n: h for h, n in (ln.split(maxsplit=1) for ln in raw.decode().splitlines())}
    manifest = _safe(evidence, "session_manifest.json").read_bytes()
    require(sha256(manifest).hexdigest() == pins["session_manifest.json"], "NET_MANIFEST")
    assignment = json.loads(manifest)["n5_assignment"]
    require(
        assignment["venue_native_id"] == item["native"] and assignment["selected_rank"] == slot,
        "NET_RANK",
    )
    boundaries = [start.timestamp(), (start + HOUR).timestamp()]
    samples = [None, None]
    entries = {
        e["cycle"]: e for e in ledger["events"] if e["original"] in ("enter_long", "enter_short")
    }
    fills = []
    h = sha256()
    previous = 0
    params = None
    with _safe(evidence, "bridge_cycle_ledger.jsonl").open("rb") as stream:
        for line in stream:
            h.update(line)
            row = json.loads(line)
            timing = row["shadow_decision_timing"]
            at = timing["bridge_return_ts_unix"]
            book = row["portfolio_snapshot"]
            if params is None:
                params = book["params"]
            require(
                row["session_id"] == ledger["session"]
                and row["instrument_id"] == item["instrument"]
                and previous < at
                and params == book["params"]
                and not book["orders_submitted"]
                and not book["broker_writes"],
                "NET_SCOPE",
            )
            previous = at
            for i, boundary in enumerate(boundaries):
                if at <= boundary:
                    samples[i] = dict(
                        at=at,
                        mark=timing["mark_event_ts_unix"],
                        cycle=row["cycle_index"],
                        metrics=book["economic_metrics"],
                    )
            entry = entries.get(row["cycle_index"])
            if (
                entry
                and row["fill_id"]
                and row["intended_action"]["quantity_source"]
                == "bound_simulated_first_purchase_plan"
            ):
                require(
                    entry["mapped"] == ("BUY" if entry["original"] == "enter_long" else "SELL")
                    and entry["original"] == row["decision_outcome"]
                    and _utc(entry["at"]) == _utc(timing["canonical_decision_time_utc"]),
                    "NET_ENTRY",
                )
                fills.append(
                    dict(
                        decision=entry["decision"],
                        at=entry["at"],
                        fill=row["fill_id"],
                        target=entry["target"],
                        side=entry["mapped"],
                        neutral=entry["neutral"],
                    )
                )
    require(h.hexdigest() == pins["bridge_cycle_ledger.jsonl"], "NET_LEDGER")
    valid = previous >= boundaries[-1] and all(
        s and 0 <= b - s["mark"] <= DEFAULT_MAX_STALE_SECONDS and s["mark"] <= s["at"]
        for b, s in zip(boundaries, samples, strict=True)
    )
    delta = None
    if valid:
        first, last = [s["metrics"] for s in samples]
        delta = {
            k: str(Decimal(str(last[k])) - Decimal(str(first[k])))
            for k in (
                "equity",
                "realized_pnl",
                "unrealized_pnl",
                "fees",
                "slippage",
                "funding",
                "fill_count",
            )
        }
        require(all(Decimal(v).is_finite() for v in delta.values()), "NET_VALUE")
    return dict(
        session=ledger["session"],
        source=digest_v1(ledger),
        assignment=assignment,
        start=_z(start),
        end=_z(start + HOUR),
        params=params,
        samples=samples,
        delta=delta,
        entries=fills,
        authority="NONE",
    )


def paired(a, b):
    require(
        a["start"] == b["start"]
        and a["end"] == b["end"]
        and a["params"] == b["params"]
        and a["currency"] == b["currency"]
        and a["run"] == b["run"]
        and a["assignment"]["selected_rank"] == 1
        and b["assignment"]["selected_rank"] == 4
        and a["assignment"]["venue_native_id"] != b["assignment"]["venue_native_id"],
        "NET_INCOMPARABLE",
    )
    require(a["delta"] and b["delta"], "NET_INCOMPLETE")
    return dict(
        rule=PAIR,
        rank1=digest_v1(a),
        rank4=digest_v1(b),
        currency=a["currency"],
        start=a["start"],
        end=a["end"],
        simulated_equity_difference=str(
            Decimal(a["delta"]["equity"]) - Decimal(b["delta"]["equity"])
        ),
        same_ranking=a["assignment"]["ranking_digest"] == b["assignment"]["ranking_digest"],
        causal_profit_proven=False,
        authority="NONE",
    )


def _window(work, run, plan, target, entries, mean):
    end = _utc(target) + 2 * HOUR
    folder = _safe(work, "core/entry-" + str(int(end.timestamp())))
    now = _utc(fw._now())
    archive = _safe(folder, "marks")
    if now < end:
        return dict(status="PENDING", end=_z(end))
    if not archive.exists() and (now - end).total_seconds() > fw._MAX_END_AGE_SECONDS:
        return dict(status="EXPIRED", end=_z(end))
    binding = _safe(work.parent, "binding.json")
    captured = fw.capture_public_mark_window_v1(
        output=archive,
        start_utc=target,
        hours=2,
        binding_path=binding,
        binding_sha256=sha256(binding.read_bytes()).hexdigest(),
        repository_sha=run.sha,
    )
    observed = captured["available_at_utc"]
    require(
        end
        <= _utc(observed)
        <= min(_utc(fw._now()), end + timedelta(seconds=fw._MAX_END_AGE_SECONDS)),
        "ENTRY_AGE",
    )
    observation = fw.recorded.measure_recorded_market_horizon_v1(
        archive=fw.read_captured_mark_archive_v1(archive),
        request=dict(plan["request"], horizon_start_time_utc=target),
        evaluated_at_utc=observed,
    )
    realized = observation["measurement"]["log_return"]
    side = 1 if entries[0]["side"] == "BUY" else -1
    result = dict(
        status="MEASURED",
        plan=plan["exact_content_digest"],
        target=target,
        entries=entries,
        first=entries[0]["decision"],
        mean=mean,
        realized=realized,
        observation=observation["exact_content_digest"],
        filter_mark_delta=-side * realized if side * mean < 0 else 0,
        net_profit=None,
        authority="NONE",
    )
    publish_v1(_safe(folder, "result.json"), result)
    return result


def due(work):
    path = _safe(work, "core/entry-schedule.json")
    if not path.exists():
        return False
    now = _utc(fw._now())
    return any(
        0 <= (now - _utc(t)).total_seconds() <= fw._MAX_END_AGE_SECONDS
        and not _safe(work, "core/entry-" + str(int(_utc(t).timestamp())) + "/result.json").exists()
        for t in read_v1(path)["ends"]
    )


def supplement(work, evidence, run, slot, item, summary):
    base = _safe(work.parents[2], "market-research-v1/sessions/" + run.session(slot))
    plan = read_v1(_safe(base, "plan.json"))
    link = read_v1(_safe(base, "link.json"))
    pin = item["forecast"]
    ledger = read_v1(_safe(work, "core/original-cycles.json"))
    frozen = schedule(plan)
    require(
        fw.digest_v1(link) == pin["digest"]
        and link["schedule"] == frozen
        and link["plan"]
        == plan["exact_content_digest"]
        == fw.digest_v1({k: v for k, v in plan.items() if k != "exact_content_digest"})
        and ledger["session"] == plan["scope"]["session"] == run.session(slot)
        and ledger["run"] == plan["scope"]["run"] == run.identity()
        and plan["scope"]["instrument"] == item["instrument"]
        and plan["scope"]["native"] == item["native"]
        and summary["digest"] == digest_v1(ledger),
        "ENTRY_SOURCE",
    )
    start = _utc(frozen["targets"][0])
    book = _book(evidence, ledger, item, start, slot)
    metadata = json.loads(_safe(work.parent, "binding.json").read_bytes())["instrument_metadata"]
    require(metadata["instId"] == item["native"] and metadata["settleCcy"], "NET_CURRENCY")
    book.update(currency=metadata["settleCcy"], run=run.identity(), pin=pin)
    publish_v1(_safe(work, "core/shadow-net.json"), book)
    groups = {}
    for e in book["entries"]:
        require(
            _utc(pin["sealed_at"]) <= _utc(e["at"])
            and _utc(e["at"]).ceil("h") == _utc(e["target"])
            and e["target"] in frozen["targets"],
            "ENTRY_CLOCK",
        )
        groups.setdefault(e["target"], []).append(e)
    publish_v1(
        _safe(work, "core/entry-schedule.json"),
        dict(source=book["source"], ends=[_z(_utc(t) + 2 * HOUR) for t in groups]),
    )
    return dict(
        status="OBSERVED" if groups else "NO_ENTRY",
        net=book["delta"],
        windows=[
            _window(work, run, plan, t, entries, frozen["mean"]) for t, entries in groups.items()
        ],
        authority="NONE",
    )
