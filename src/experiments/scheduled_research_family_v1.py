"""An explicitly frozen SWAP or dated X-Perp family for the original scheduled native worker."""

from contextvars import ContextVar
from hashlib import sha256
import json
import math
import re
from decimal import Decimal
from dataclasses import dataclass, replace

from src.experiments import scheduled_contract_v1 as products
from src.experiments import canonical_native_research_measurements_v1 as native
from src.experiments.canonical_advanced_search_v1 import build_canonical_advanced_search_v1
from src.experiments.canonical_research_prepared_execution_v1 import digest_v1 as digest, read_v1
from src.experiments.double_play_comparison_lock_v1 import read
from scripts.ops.offline_trial_evidence_v1 import (
    ZeroExecution,
    check_execution_volume,
    observations,
)


PREFIX = "ScheduledFixedFamily.v1."
# Only the explicit copy receiver may bind a job. No process-wide mode switch.
_active = ContextVar("scheduled_fixed_family", default=None)


_deadline = ContextVar("scheduled_source_deadline", default=None)


class StudyIssue(ValueError):
    """Only explicit checks of scheduled inputs may produce a classified failure."""

    def __init__(self, reason, source, *, close_ns=None, receipt=None, request=None):
        super().__init__(reason)
        self.detail = dict(
            reason=reason,
            source=source,
            close_ns=close_ns,
            request=request,
            variant=None if receipt is None else dict(receipt["parameters"]),
        )


def _check(ok, reason):
    if not ok:
        raise ValueError("SCHEDULED_FAMILY_" + reason)


FUNDING_MODEL = "HISTORY_EVENTS_LAGGED_RATE_SCENARIO_V1"
_MINUTE = 60_000_000_000


def funding_calendar(work, bars, native):
    """Read the recorded history independently of the as-of candle join. No interpolation."""
    from src.experiments.scheduled_core_learning_v1 import _utc
    from scripts.ops import scheduled_research_market_data_v1 as public

    folder = work / "market"
    file = folder / "source.json"
    _check(file.resolve() == file, "FUNDING_PATH")
    market = read_v1(file)
    venue = market["venue"]
    kind = products.slot(native).instrument_type
    _check(venue["instId"] == native and venue["instType"] == kind, "FUNDING_INSTRUMENT")
    known = _utc(market["known"]).value
    start, end = bars.index[0].value - _MINUTE, bars.index[-1].value
    _check(
        known >= end
        and start % _MINUTE == 0
        and all(t.value == start + i * _MINUTE for i, t in enumerate(bars.index, 1)),
        "FUNDING_CLOCK",
    )
    names = sorted(k for k in market["pages"] if k.startswith("funding_"))
    _check(
        names and names == [f"funding_p{i:04d}.json" for i in range(len(names))], "FUNDING_SOURCE"
    )
    cursor = int(market["pages"][names[0]]["params"]["after"])
    includes_end = cursor == end // 1_000_000 + 1
    _check(cursor == end // 1_000_000 or includes_end, "FUNDING_CUT")
    rows = {}
    last_received = end
    for name in names:
        ref = market["pages"][name]
        path = folder / name
        _check(
            path.resolve() == path
            and ref["endpoint"] == public.SERIES["funding"][0]
            and ref["params"] == dict(instId=native, limit="100", after=str(cursor)),
            "FUNDING_REQUEST",
        )
        raw = path.read_bytes()
        _check(sha256(raw).hexdigest() == ref["sha256"], "FUNDING_HASH")
        received = _utc(ref["received"]).value if "received" in ref else None
        _check(
            (received is not None or not includes_end)
            and last_received <= (received if received is not None else known) <= known,
            "FUNDING_RECEIPT",
        )
        last_received = received if received is not None else known
        page = json.loads(raw)
        _check(
            page["code"] == "0" and isinstance(page["data"], list) and page["data"], "FUNDING_PAGE"
        )
        for r in page["data"]:
            stamp = r["fundingTime"]
            _check(
                r["instId"] == native
                and r["instType"] == kind
                and isinstance(stamp, str)
                and re.fullmatch("[0-9]{13}", stamp)
                and int(stamp) < cursor
                and int(stamp) % 60000 == 0,
                "FUNDING_EVENT",
            )
            cursor = int(stamp)
            at = cursor * 1_000_000
            rate = r["fundingRate"]
            realized = r.get("realizedRate")
            for value in (rate,) if realized in (None, "") else (rate, realized):
                _check(
                    isinstance(value, str)
                    and re.fullmatch(r"-?[0-9]+(?:\.[0-9]+)?", value)
                    and math.isfinite(float(value))
                    and (float(value) != 0 or Decimal(value) == 0),
                    "FUNDING_RATE",
                )
            if start <= at <= end:
                rows[at] = dict(
                    at_ns=at,
                    rate=rate,
                    realized=realized or None,
                    received_ns=received,
                    published_ns=None,
                    page=ref["sha256"],
                )
    _check(start in rows and cursor * 1_000_000 <= start, "FUNDING_ANCHOR")
    # At close t the native candle belongs to opening t-1 minute.
    prior = rows[start]
    for close, rate in bars.funding_rate.items():
        _check(float(prior["rate"]) == rate, "FUNDING_ASOF")
        prior = rows.get(close.value, prior)
    return dict(
        model=FUNDING_MODEL,
        native=native,
        kind=kind,
        currency=venue["settleCcy"],
        unit="FRACTION_PER_EVENT",
        known_ns=known,
        includes_end=includes_end,
        manifest=digest(market),
        events=[rows[k] for k in sorted(rows)],
    )


def _calendar(work, bars, d):
    _check(d["funding_model"] == FUNDING_MODEL, "FUNDING_MODEL")
    try:
        calendar = funding_calendar(work, bars, d["native"])
        _check(calendar["includes_end"], "FUNDING_CUT")
        return calendar
    except (ValueError, KeyError, TypeError, OSError) as exc:
        raise StudyIssue("SCHEDULED_FAMILY_FUNDING_SOURCE", "funding") from exc


def _stress_frame(work, bars):
    """Only the liquidity stress consumes base volume. Preserve the native dataset bytes."""
    folder = work / "market"
    market = read_v1(folder / "source.json")
    venue = market["venue"]
    base, quote = venue["uly"].split("-")
    _check(
        venue["ctValCcy"] == base and venue["settleCcy"] == quote and venue["ctType"] == "linear",
        "UNIT",
    )
    rows = {}
    for name, source in market["pages"].items():
        if not name.startswith("ohlcv_"):
            continue
        path = folder / name
        _check(
            path.parent == folder
            and path.resolve() == path
            and source["params"]["instId"] == venue["instId"]
            and source["params"]["bar"] == "1m",
            "PAGE",
        )
        data = path.read_bytes()
        _check(sha256(data).hexdigest() == source["sha256"], "PAGE_HASH")
        page = json.loads(data)
        _check(page["code"] == "0" and isinstance(page["data"], list), "PAGE")
        for r in page["data"]:
            _check(isinstance(r, list) and len(r) == 9, "CANDLE")
            ts = int(r[0])
            _check(r[8] == "1" and ts not in rows and ts % 60000 == 0, "CANDLE")
            rows[ts] = r
    volumes = []
    _check("volume" in bars, "VOLUME_MISSING")
    for close, contracts in bars.volume.items():
        timestamp = close.value // 1_000_000 - 60000
        _check(timestamp in rows and close.value % 60_000_000_000 == 0, "CANDLE_MISSING")
        row = rows[timestamp]
        try:
            measured = products.base_volume(venue, row, "SCHEDULED_FAMILY_VOLUME")
        except ValueError as exc:
            raise StudyIssue(str(exc), "ohlcv", close_ns=close.value) from exc
        _check(contracts is not None, "VOLUME_MISSING")
        _check(
            type(contracts) in (float, int)
            and math.isfinite(contracts)
            and float(row[5]) == contracts
            and math.isfinite(float(measured))
            and (contracts == 0) == (measured == 0) == (float(measured) == 0),
            "VOLUME",
        )
        volumes.append(float(measured))
    return bars.assign(volume=volumes)


def binding(work, packet, run, config, market, bars):
    current = _active.get()
    if current is None:
        return None
    target, design, trusted, veto = current
    d = read(design, trusted)
    b = packet["binding"]
    venue = market["venue"]
    product = products.slot(b["native"])
    products.verify(product, d.get("xperp"), d["open_ns"], d["end_ns"], observed=venue)
    _check(
        veto() is False
        and target == work
        and b["run"] == run.identity()
        and (d["slot"], d["native"], d["instrument"], d["revision"])
        == (b["slot"], b["native"], b["instrument"], run.sha)
        and d["config"] == digest(config)
        and market["run"] == run.identity()
        and venue["instId"] == b["native"]
        and venue["instType"] == product.instrument_type
        and product.instrument_id == b["instrument"]
        and venue["ctType"] == "linear"
        and venue["uly"] == product.index_id
        and len(bars) == 1440
        and bars.index[0].value == d["open_ns"] + 60_000_000_000
        and bars.index[-1].value == d["end_ns"],
        "JOB",
    )
    return trusted


@dataclass(frozen=True)
class _Provider(native.NativeResearchExperimentProviderV1):
    grid: tuple = ()
    stress: dict | None = None
    stress_frame: object = None
    calendar: dict | None = None

    def __call__(self, candidate):
        current = _active.get()
        _check(current is not None and current[3]() is False, "STOP")
        # The real session still owns selection, measurement, failure memory and Meta.
        captures = []
        req = native.NativeResearchExperimentProviderV1.__call__(
            replace(self, measurement_observer=captures.append), candidate
        )
        (measured,) = captures
        receipt = native._plain(measured.receipt)
        (prior,) = [m for m in self.grid if m["experiment_id"] == receipt["experiment_id"]]
        _check(digest(prior) == digest(receipt), "MEASUREMENT")
        try:
            obs = observations(
                receipt,
                self.grid,
                self.stress_frame,
                self.base_cfg,
                self.stress,
                calendar=self.calendar,
            )
        except ValueError as exc:
            if str(exc) != "SCHEDULED_CORE_UNEXERCISED_STRESS":
                raise
            raise StudyIssue(str(exc), "stress", receipt=receipt) from exc
        _check(current[3]() is False, "STOP")
        if self.measurement_observer is not None:
            self.measurement_observer(measured)
        return replace(
            req,
            experiment_observations=replace(
                req.experiment_observations, robustness_observations=obs
            ),
        )


def prepare(provider, search, bound):
    """Measure fixed sensitivity controls without publishing searches or mutating memory."""
    current = _active.get()
    if current is None:
        return None
    work, design, trusted, veto = current
    d = read(design, trusted)
    _check(
        veto() is False
        and "scheduled_spread" in bound
        and bound["request"]["instrument_id"] == d["instrument"]
        and bound["request"]["next_axes"]["fast_window"] == d["family"],
        "SCOPE",
    )
    grid = []
    probe = replace(provider, measurement_observer=lambda m: grid.append(native._plain(m.receipt)))
    # No later feedback, no reads of future archive entries. Same already closed day.
    control = build_canonical_advanced_search_v1(
        replace(search, budget=len(d["family"]), created_at=provider.context.created_at)
    )
    for candidate in control["candidates"]:
        _check(veto() is False and candidate["status"] == "PROPOSED", "CONTROL")
        probe(candidate)
    grid.sort(key=lambda m: m["parameters"]["fast_window"])
    _check([m["parameters"]["fast_window"] for m in grid] == d["family"], "INCOMPLETE")
    frame = _stress_frame(work, provider.bars)
    # No partial publication or substitution if even one fixed control cannot trade.
    for receipt in [provider.context.champion_measurements.receipt, *grid]:
        try:
            check_execution_volume(receipt, frame)
        except ZeroExecution as exc:
            raise StudyIssue(str(exc), "ohlcv", close_ns=exc.close_ns, receipt=receipt) from exc
    return _Provider(
        **vars(provider),
        grid=tuple(grid),
        stress=d["stress"],
        stress_frame=frame,
        calendar=_calendar(work, frame, d),
    ), PREFIX + trusted


def verify(packets, job, completed):
    expected = job.get("family_design")
    _check(expected == completed.get("family_design"), "COMPLETION")
    for unit, _ in packets:
        ref = unit.evidence["provider_ref"]
        _check(ref == PREFIX + expected if expected else not ref.startswith(PREFIX), "VERSION")


def replay(work, packets, bars, config, trusted):
    """Rebuild the native inputs from every actual archive receipt and the source bars."""
    d = read(_active.get()[1], trusted)
    frame = _stress_frame(work, bars)
    grid = sorted((m for _, m in packets), key=lambda m: m["parameters"]["fast_window"])
    _check([m["parameters"]["fast_window"] for m in grid] == d["family"], "GRID")
    from src.learning import stunde_null_research_review_v1 as review

    calendar = _calendar(work, frame, d)
    states = {}
    for x, m in packets:
        rebuilt = observations(m, grid, frame, config["engine"], d["stress"], calendar=calendar)
        review.audit_funding(m, frame, d["stress"], rebuilt, calendar)
        states[m["experiment_id"]] = rebuilt["funding_evidence"]["status"]
        original = x.next_meta_input.research_loop_record["robustness_evidence"]
        _check(
            x.evidence["provider_ref"] == PREFIX + trusted
            and digest(native._plain(original["observations"])) == digest(rebuilt),
            "REPLAY",
        )
    return states
