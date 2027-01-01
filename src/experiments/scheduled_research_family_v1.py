"""An explicitly frozen SWAP or dated X-Perp family for the original scheduled native worker."""

from base64 import b64decode
from contextvars import ContextVar
from hashlib import sha256
import json
import math
import re
from decimal import Decimal
from dataclasses import dataclass, replace

from src.learning.market_intelligence_forecast_calibration_offline_stack_v1.integration_contracts_v1 import (
    strict_json_v1,
)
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


FUNDING_MODEL = "HISTORY_EVENTS_SINGLE_AND_BULK_LAGGED_RATE_V2"
_MINUTE = 60_000_000_000


def _rate(value):
    _check(
        isinstance(value, str)
        and re.fullmatch(r"-?[0-9]+(?:\.[0-9]+)?", value)
        and math.isfinite(float(value))
        and (float(value) != 0 or Decimal(value) == 0),
        "FUNDING_RATE",
    )
    return Decimal(value)


REJECTED_FUNDING = "s4-schedule/rejected-funding.json"
FUNDING_ERRORS = {
    "instId": "SCHEDULED_FAMILY_FUNDING_INSTRUMENT",
    "instType": "SCHEDULED_FAMILY_FUNDING_TYPE",
    "fundingRate": "SCHEDULED_FAMILY_FUNDING_RATE",
    "realizedRate": "SCHEDULED_FAMILY_FUNDING_RATE",
}


def funding_fault(rows, native):
    """Classify only an observed field error, before any minute or trial consumes it."""
    kind = products.slot(native).instrument_type
    for index, row in enumerate(rows):
        if row.get("instId") != native:
            field = "instId"
        elif row.get("instType") != kind:
            field = "instType"
        else:
            field = "fundingRate"
            try:
                _rate(row.get(field))
                field = "realizedRate"
                if row.get(field) not in (None, ""):
                    _rate(row[field])
            except ValueError:
                pass
            else:
                continue
        return dict(
            reason=FUNDING_ERRORS[field],
            field=field,
            row=index,
            expected_native=native,
            expected_type=kind,
            received_native=row.get("instId"),
            received_type=row.get("instType"),
        )
    return None


def rejection(record, design, origin):
    """Reconstruct the first offending page and its exact request from the isolated prefix."""
    from src.experiments.scheduled_core_learning_v1 import _utc
    from scripts.ops import scheduled_research_market_data_v1 as public

    d = read(design, record["design"])
    native = d["native"]
    limit = record["limit"]
    pages = record["pages"]
    _check(
        record["origin"] == digest(origin)
        and record["authority"] == "NONE"
        and d["funding_model"] == FUNDING_MODEL
        and limit in ("1", "100")
        and 0 < len(pages) <= (1441 if limit == "1" else 40),
        "REJECTION_SCOPE",
    )
    cursor = d["end_ns"] // 1_000_000 + 1
    last = d["end_ns"]
    for number, page in enumerate(pages):
        request = dict(
            endpoint=public.SERIES["funding"][0],
            params=dict(instId=native, limit=limit, after=str(cursor)),
        )
        requested = _utc(page["requested"]).value
        received = _utc(page["received"]).value
        raw = b64decode(page["payload"], validate=True)
        _check(
            cursor * 1_000_000 > d["open_ns"]
            and last <= requested <= received
            and request == page["request"]
            and sha256(raw).hexdigest() == page["sha256"],
            "REJECTION_PAGE",
        )
        doc = strict_json_v1(raw)
        rows = doc["data"]
        _check(
            doc["code"] == "0" and isinstance(rows, list) and 0 < len(rows) <= int(limit),
            "REJECTION_DATA",
        )
        fault = funding_fault(rows, native)
        if fault:
            _check(number == len(pages) - 1, "REJECTION_ORDER")
            return dict(
                **fault,
                request=digest(request),
                response=page["sha256"],
                archive=digest(record),
                limit=limit,
                page=number,
                requested_ns=requested,
                received_ns=received,
            )
        for row in rows:
            stamp = row["fundingTime"]
            _check(
                isinstance(stamp, str)
                and re.fullmatch("[0-9]{13}", stamp)
                and int(stamp) < cursor
                and int(stamp) % 60000 == 0,
                "REJECTION_CURSOR",
            )
            cursor = int(stamp)
        last = received
    raise ValueError("SCHEDULED_FAMILY_REJECTION_MISSING")


def _settlements(folder, market, start, end, first_requested, rows):
    """Reconstruct the independent request chain without any dates from the bulk response."""
    from src.experiments.scheduled_core_learning_v1 import _utc
    from scripts.ops import scheduled_research_market_data_v1 as public

    names = sorted(n for n in market["pages"] if n.startswith("settlement_"))
    if not names:
        return dict(status="CALENDAR_UNVERIFIED", observations=[])
    venue = market["venue"]
    cursor = end // 1_000_000 + 1
    previous = end
    expected = {}
    for i, name in enumerate(names):
        _check(name == f"settlement_{i:04d}.json" and cursor * 1_000_000 > start, "FUNDING_CHAIN")
        ref = market["pages"][name]
        file = folder / name
        _check(
            file.resolve() == file
            and ref["endpoint"] == public.SERIES["funding"][0]
            and ref["params"] == dict(instId=venue["instId"], limit="1", after=str(cursor)),
            "FUNDING_REQUEST",
        )
        requested, received = (_utc(ref[k]).value for k in ("requested", "received"))
        _check(previous <= requested <= received <= first_requested, "FUNDING_RECEIPT")
        previous = received
        raw = file.read_bytes()
        _check(sha256(raw).hexdigest() == ref["sha256"], "FUNDING_HASH")
        page = strict_json_v1(raw)
        _check(
            page["code"] == "0" and type(page["data"]) is list and len(page["data"]) == 1,
            "FUNDING_PAGE",
        )
        [r] = page["data"]
        stamp = r["fundingTime"]
        _check(
            r["instId"] == venue["instId"]
            and r["instType"] == venue["instType"]
            and isinstance(stamp, str)
            and re.fullmatch("[0-9]{13}", stamp)
            and int(stamp) < cursor
            and int(stamp) % 60000 == 0,
            "FUNDING_EVENT",
        )
        cursor = int(stamp)
        at = cursor * 1_000_000
        _rate(r["fundingRate"])
        realized = r.get("realizedRate")
        if realized not in ("", None):
            _rate(realized)
        expected[at] = dict(
            at_ns=at,
            rate=r["fundingRate"],
            realized=realized or None,
            requested_ns=requested,
            received_ns=received,
            page=ref["sha256"],
        )
    _check(cursor * 1_000_000 <= start, "FUNDING_CHAIN")
    expected = {t: r for t, r in expected.items() if t >= start}
    missing = sorted(expected.keys() - rows.keys())
    extra = sorted(rows.keys() - expected.keys())
    conflicts = sorted(
        t
        for t in expected.keys() & rows.keys()
        if any(
            (None if expected[t][k] is None else _rate(expected[t][k]))
            != (None if rows[t][k] is None else _rate(rows[t][k]))
            for k in ("rate", "realized")
        )
    )
    return dict(
        status="CALENDAR_MISMATCH" if missing or extra or conflicts else "MATCHED",
        observations=[expected[t] for t in sorted(expected)],
        missing_ns=missing,
        unexpected_ns=extra,
        conflicting_ns=conflicts,
    )


def _funding_sources(folder, native, start, end):
    """Read the recorded history independently of the as-of candle join. No interpolation."""
    from src.experiments.scheduled_core_learning_v1 import _utc
    from scripts.ops import scheduled_research_market_data_v1 as public

    file = folder / "source.json"
    _check(file.resolve() == file, "FUNDING_PATH")
    market = read_v1(file)
    venue = market["venue"]
    kind = products.slot(native).instrument_type
    _check(venue["instId"] == native and venue["instType"] == kind, "FUNDING_INSTRUMENT")
    known = _utc(market["known"]).value
    _check(known >= end > start and start % _MINUTE == end % _MINUTE == 0, "FUNDING_CLOCK")
    names = sorted(k for k in market["pages"] if k.startswith("funding_"))
    _check(
        names and names == [f"funding_p{i:04d}.json" for i in range(len(names))], "FUNDING_SOURCE"
    )
    cursor = int(market["pages"][names[0]]["params"]["after"])
    includes_end = cursor == end // 1_000_000 + 1
    _check(cursor == end // 1_000_000 or includes_end, "FUNDING_CUT")
    rows = {}
    last_received = end
    first_requested = None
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
        if "requested" in ref:
            requested = _utc(ref["requested"]).value
            _check(
                received is not None and last_received <= requested <= received, "FUNDING_RECEIPT"
            )
            if name == names[0]:
                first_requested = requested
        else:
            _check(not any(n.startswith("settlement_") for n in market["pages"]), "FUNDING_RECEIPT")
        last_received = received if received is not None else known

        page = strict_json_v1(raw)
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
                _rate(value)
            if start <= at <= end:
                rows[at] = dict(
                    at_ns=at,
                    rate=rate,
                    realized=realized or None,
                    received_ns=received,
                    published_ns=None,
                    page=ref["sha256"],
                )
    _check(cursor * 1_000_000 <= start, "FUNDING_CHAIN")
    return dict(
        model=FUNDING_MODEL,
        reconciliation=_settlements(folder, market, start, end, first_requested, rows),
        native=native,
        kind=kind,
        currency=venue["settleCcy"],
        unit="FRACTION_PER_EVENT",
        known_ns=known,
        includes_end=includes_end,
        manifest=digest(market),
        events=[rows[k] for k in sorted(rows)],
    )


def funding_calendar(work, bars, native):
    start, end = bars.index[0].value - _MINUTE, bars.index[-1].value
    _check(
        all(t.value == start + i * _MINUTE for i, t in enumerate(bars.index, 1)), "FUNDING_CLOCK"
    )
    calendar = _funding_sources(work / "market", native, start, end)
    rows = {r["at_ns"]: r for r in calendar["events"]}
    _check(start in rows, "FUNDING_ANCHOR")
    # At close t the native candle belongs to opening t-1 minute.
    prior = rows[start]
    for close, rate in bars.funding_rate.items():
        _check(float(prior["rate"]) == rate, "FUNDING_ASOF")
        prior = rows.get(close.value, prior)
    return calendar


def early_funding_issue(folder, native, start, end):
    """Only original pages can substantiate a calendar failure before a job exists."""
    calendar = _funding_sources(folder, native, start, end)
    _check(calendar["includes_end"], "FUNDING_CUT")
    if not calendar["events"] or calendar["events"][0]["at_ns"] != start:
        return "SCHEDULED_FAMILY_FUNDING_ANCHOR", calendar
    if calendar["reconciliation"]["status"] == "CALENDAR_MISMATCH":
        return "SCHEDULED_FAMILY_FUNDING_CALENDAR", calendar
    return None, calendar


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
