"""An explicitly frozen SWAP or dated X-Perp family for the original scheduled native worker."""

from contextvars import ContextVar
from decimal import Decimal
from hashlib import sha256
import json
from dataclasses import dataclass, replace

from src.experiments import scheduled_contract_v1 as products
from src.experiments import canonical_native_research_measurements_v1 as native
from src.experiments.canonical_advanced_search_v1 import build_canonical_advanced_search_v1
from src.experiments.canonical_research_prepared_execution_v1 import digest_v1 as digest, read_v1
from src.experiments.double_play_comparison_lock_v1 import read
from scripts.ops.offline_trial_evidence_v1 import observations


PREFIX = "ScheduledFixedFamily.v1."
# Only the explicit copy receiver may bind a job. No process-wide mode switch.
_active = ContextVar("scheduled_fixed_family", default=None)


def _check(ok, reason):
    if not ok:
        raise ValueError("SCHEDULED_FAMILY_" + reason)


def _stress_frame(work, bars):
    """Only the liquidity stress consumes base volume. Preserve the native dataset bytes."""
    folder = work / "market"
    market = read_v1(folder / "source.json")
    venue = market["venue"]
    base, quote = venue["uly"].split("-")
    value, multiplier = Decimal(venue["ctVal"]), Decimal(venue["ctMult"])
    _check(
        venue["ctValCcy"] == base
        and venue["settleCcy"] == quote
        and value.is_finite()
        and multiplier.is_finite()
        and value > 0
        and multiplier > 0,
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
        for r in json.loads(data)["data"]:
            ts = int(r[0])
            _check(len(r) == 9 and r[8] == "1" and ts not in rows, "CANDLE")
            rows[ts] = r
    volumes = []
    for close, contracts in bars.volume.items():
        row = rows[close.value // 1_000_000 - 60000]
        amount = Decimal(row[5])
        measured = Decimal(row[6])
        _check(
            amount.is_finite()
            and measured.is_finite()
            and measured > 0
            and float(amount) == contracts
            and amount * value * multiplier == measured,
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
        obs = observations(receipt, self.grid, self.stress_frame, self.base_cfg, self.stress)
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
    return _Provider(
        **vars(provider),
        grid=tuple(grid),
        stress=d["stress"],
        stress_frame=_stress_frame(work, provider.bars),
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
    for x, m in packets:
        rebuilt = observations(m, grid, frame, config["engine"], d["stress"])
        original = x.next_meta_input.research_loop_record["robustness_evidence"]
        _check(
            x.evidence["provider_ref"] == PREFIX + trusted
            and digest(native._plain(original["observations"])) == digest(rebuilt),
            "REPLAY",
        )
