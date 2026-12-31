"""08c. Separate forward observations and synchronized research from the five reader roles."""

from copy import deepcopy
from decimal import Decimal
import math

import pandas as pd

from src.experiments import scheduled_contract_v1 as products
from src.experiments import canonical_regime_aware_evaluation_v1 as regimes
from src.experiments import double_play_synchronized_portfolio_v1 as portfolio
from src.experiments import scheduled_research_evaluation_v1 as panel
from src.experiments.double_play_comparison_lock_v1 import digest, pin, read, sealed
from src.learning import stunde_null_research_review_v1 as review
from src.learning import stunde_null_v1 as start
from src.learning.stunde_null_attribution_v1 import _offline

VERSION = "stunde_null_research_context.v1"
LIMITS = dict(review.LIMITS, allocation_applied=False, source_authenticated=False)
NS = 1_000_000_000
MINUTE = NS * 60
SLOTS = (3, 1, 4, 2, 5)
_at = review.plan._at


def _check(ok, reason):
    if not ok:
        raise ValueError("S4_CONTEXT_" + reason)


def _parent(result, orders, anchor, run):
    raw = read(result, anchor)
    views = [
        review.read_role(result, orders, result_pin=anchor, slot=i, run=run)["body"] for i in SLOTS
    ]
    roles = [v["role"] for v in views]
    _check(
        len({r["session"] for r in roles}) == 5
        and len({v["native"] for v in views}) == 1
        and len({digest(v["case"]) for v in views}) == 1,
        "ROLES",
    )
    (trial,) = [t for t in raw["trials"] if t["experiment"] == raw["primary"]]
    i = raw["questions"].index(trial["plan"])
    p, q, _ = orders[i]
    order = read(q, review.plan._open(p, trial["plan"])["order"])
    variant = order["variant"]
    _check(
        review.plan.sl02.derive_experiment_id_v1(review.plan._identity(variant)["identity_digest"])
        == raw["primary"],
        "PRIMARY",
    )
    return dict(
        result=anchor,
        primary=raw["primary"],
        native=views[0]["native"],
        **({"xperp": raw["xperp"]} if "xperp" in raw else {}),
        roles=roles,
        case=views[0]["case"],
        previous_end=order["horizon"]["end"],
        variant=variant,
        blockers=trial["blockers"],
    )


def freeze(result, orders, design, *, result_pin, design_pin, run):
    """The outside caller must retain the returned pin before the first future observation."""
    _offline()
    parent = _parent(result, orders, result_pin, run)
    return _freeze(parent, design, design_pin, start.time_ns())


def _freeze(parent, design, design_pin, now):
    """Same prospective contract for the ordinary and the scheduled parent."""
    d = read(design, design_pin)
    product = products.slot(d["native"])
    products.verify(product, d.get("xperp"), _at(d["start"]) - MINUTE, _at(d["end"]))
    _check(
        set(d)
        == {"native", "start", "end", "labels", "forecast", "reference", "execution", "portfolio"}
        | ({"xperp"} if product.instrument_type == "FUTURES" else set())
        and d["native"] == parent["native"]
        and d.get("xperp") == parent.get("xperp")
        and _at(parent["previous_end"]) + MINUTE <= now < _at(d["start"]) < _at(d["end"])
        and _at(d["start"]) % MINUTE == _at(d["end"]) % MINUTE == 0,
        "HORIZON",
    )
    _check(set(d["labels"]) == set(regimes.REQUIRED_REGIME_FAMILIES), "FAMILIES")
    for family, label in d["labels"].items():
        _check(
            set(label) == {"source", "event", "known", "value"}
            and pin(label["source"])
            and _at(label["event"]) <= _at(label["known"]) <= now,
            "LABEL",
        )
        regimes._require_family_label(family, label["value"])
    prediction = d["forecast"]
    _check(
        set(prediction) == {"source", "class", "known"}
        and prediction["class"] in ("bull", "bear")
        and _at(prediction["known"]) <= now
        and all(pin(v) for v in (prediction["source"], d["reference"], d["execution"]))
        and d["reference"]
        not in {
            prediction["source"],
            d["execution"],
            parent["result"],
            parent["primary"],
            *(x["source"] for x in d["labels"].values()),
        },
        "REFERENCE",
    )
    _check(d["portfolio"] is None or pin(d["portfolio"]), "PROFILE")
    return sealed(dict(schema=VERSION, **LIMITS, parent=parent, design=d, issued=now))


def _iso(ns):
    return pd.Timestamp(ns, unit="ns", tz="UTC").isoformat().replace("+00:00", "Z")


def forward_args(lock, bars, cfg, instrument):
    """Rebind only the new dataset and its dated split. Keep strategy and cost inputs."""
    base = lock["parent"]["variant"]
    local = deepcopy(cfg)
    local["economic_evaluation_v1"]["strategy_params"] = base["strategy_params"]
    raw = review.native.native_research_input_hashes_v1(bars, local)
    sources = review.native.native_research_identity_sources_v1(
        local, instrument_id=instrument, bars=bars, instrument_admission_mode=review._ADMISSION
    )
    _check(
        all(base[k] == v for k, v in sources.items() if k != "split_policy_digest")
        and raw["dataset_sha256"] != base["dataset_digest"],
        "MODEL",
    )
    return {**base, **sources, "dataset_digest": raw["dataset_sha256"]}


def _gross_turnover(full, bars):
    gross = 0.0
    for trade in full["closed_trade_intervals"]:
        for field in ("entry_time", "exit_time"):
            gross += abs(trade["quantity"]) * float(bars.close.loc[panel.core._utc(trade[field])])
    return gross


def _regime(lock, data, bars, cfg, cutoff):
    d = lock["design"]
    _check(
        bars is not None
        and cfg is not None
        and not bars.empty
        and bars.index[0].value == _at(d["start"])
        and bars.index[-1].value == _at(d["end"])
        and (len(bars) - 1) * MINUTE == _at(d["end"]) - _at(d["start"]),
        "WINDOW",
    )
    expected = pd.date_range(d["start"], d["end"], freq="min")
    _check(
        set(data) == {"receipt", "source", "instrument", "known", "reference", "failures"}
        and data["source"] == d["execution"]
        and data["instrument"] == d["native"]
        and bars.index.equals(expected)
        and bars.is_final.eq(True).all()
        and bars.bar_interval.eq("1m").all()
        and (bars.decision_time == expected).all()
        and expected[-1].value + MINUTE <= _at(data["known"]) < cutoff,
        "WINDOW",
    )
    ref = data["reference"]
    _check(
        set(ref) == {"source", "instrument", "start", "end", "known", "first_mark", "last_mark"}
        and all(ref[k] == d[k] for k in ("start", "end"))
        and ref["source"] == d["reference"]
        and ref["instrument"] == d["native"]
        and expected[-1].value + MINUTE <= _at(ref["known"]) < cutoff
        and all(
            type(v) in (float, int) and math.isfinite(v) and v > 0
            for v in (ref["first_mark"], ref["last_mark"])
        ),
        "MARKS",
    )
    row = data["receipt"]
    instrument = row["instrument_id"]
    symbol = d["native"]
    _check(
        instrument == products.slot(symbol).instrument_id,
        "INSTRUMENT",
    )
    args = forward_args(lock, bars, cfg, instrument)
    score = review._receipt(
        row,
        args,
        dict(instrument=instrument, horizon=dict(start=d["start"], end=d["end"])),
        bars,
        cfg,
    )
    full = panel._splits(row)[0]["full"]
    values = [v["value"] for v in full["equity"]]
    # _receipt binds both signed quantity records and the exact split clocks.
    gross = _gross_turnover(full, bars)
    _check(
        type(data["failures"]) is list
        and len(data["failures"]) == len(expected)
        and all(type(x) is bool for x in data["failures"]),
        "FAILURE_GRID",
    )
    turnover = gross / values[0]
    cost = cfg["backtest"]["economic_research_execution_cost"]
    metrics = dict(
        return_value=values[-1] / values[0] - 1,
        sharpe=score,
        drawdown=review._drawdown(values),
        turnover=turnover,
        fee_drag=turnover * cost["fee_bps"] / 10000,
        slippage=turnover * cost["slippage_bps"] / 10000,
        failure_rate=sum(data["failures"]) / len(expected),
        sample_size=len(expected),
    )
    if ref["first_mark"] == ref["last_mark"]:
        return dict(status="FLAT_MARK_WINDOW")
    decision = _iso(lock["issued"])
    known = max([data["known"], ref["known"]], key=_at)
    sl = regimes
    direction = sl.evaluate_direction_forecast_v1(
        d["forecast"]["class"],
        "bull" if ref["last_mark"] > ref["first_mark"] else "bear",
        decision,
        d["forecast"]["known"],
        ref["known"],
    )
    eid = row["experiment_id"]
    record = sl.build_canonical_regime_aware_evaluation_v1(
        sl.CanonicalRegimeAwareEvaluationRequestV1(
            experiment_identity=review.plan._identity(args),
            experiment_id=eid,
            mapping_contract=panel.core.MAPPING,
            regime_slices=[
                sl.RegimeSliceV1(k, v["value"], decision, v["known"], **metrics)
                for k, v in d["labels"].items()
            ],
            core_logic_attribution=[
                sl.CoreLogicAttributionV1(k, sl.ATTRIBUTION_NOT_ATTRIBUTABLE, 1, decision, decision)
                for k in sl.REQUIRED_ATTRIBUTION_STAGES
            ],
            bull_bear_decision_quality=[sl.BullBearDecisionQualityV1(**direction)],
            evidence_refs=[
                dict(
                    kind="EXPERIMENT_RECORD",
                    ref=eid,
                    digest=digest(dict(lock=digest(lock), observation=data)),
                )
            ],
            created_at=known,
        )
    )
    sl.validate_canonical_regime_aware_evaluation_v1(record)
    return dict(
        status="OFFLINE_REVIEW",
        record=sl.canonical_record_payload(record),
        direction=direction,
        metrics=metrics,
        experiment=eid,
        known=known,
        windows=1,
    )


def _portfolio(lock, data, cutoff):
    spec = data["spec"]
    d = lock["design"]
    symbol = d["native"]
    profile = spec["profile"]
    reg = spec["protocol"]
    keys = set(profile["instruments"])
    if "xperp" in d:
        venue = d["xperp"]
        contract = portfolio._contracts(profile)[symbol]
        _check(
            contract.contract_size == Decimal(venue["ctVal"]) * Decimal(venue["ctMult"])
            and contract.tick_size == Decimal(venue["tickSz"])
            and contract.min_qty == Decimal(venue["minSz"]) == Decimal(venue["lotSz"]),
            "CONTRACT_UNITS",
        )
    _check(
        set(data) == {"spec", "tapes", "statements", "known"}
        and portfolio.digest(spec) == d["portfolio"]
        and set(profile["instruments"].values()) == {symbol}
        and profile["currency"] == products.slot(symbol).settlement_currency
        and not keys.intersection({v["session"] for v in lock["parent"]["roles"]})
        and set(data["statements"]) == set(data["tapes"]) == set(spec["plans"])
        and reg["issued"] * NS <= lock["issued"] < data["known"] * NS < cutoff,
        "PROTOCOL",
    )
    _check(
        set(reg["single_receipts"]) == keys
        and len({m["strategy"] for m in reg["single_receipts"].values()}) == 2,
        "STRATEGIES",
    )
    windows = []
    for name, p in spec["plans"].items():
        stop = p["start"] + (p["count"] - 1) * p["stride"]
        _check(
            p["issued"] * NS <= lock["issued"] < p["phase_known"] * NS < p["start"] * NS
            and _at(d["start"]) <= p["start"] * NS <= stop * NS <= _at(d["end"])
            and p["session"] not in {v["session"] for v in lock["parent"]["roles"]}
            and p["rule"] == "FIXED_CASH_NET_V1",
            "PHASE",
        )
        windows.append((p["start"], stop))
    windows.sort()
    _check(all(a[1] < b[0] for a, b in zip(windows, windows[1:])), "OVERLAP")
    replay = portfolio.evaluate(
        spec,
        data["tapes"],
        data["statements"],
        trusted_spec=d["portfolio"],
        trusted_observations=portfolio.digest(data["tapes"]),
        trusted_statements=portfolio.digest(data["statements"]),
        known=data["known"],
    )
    b = replay["body"]
    phases = {}
    for name, ledger in b["ledgers"].items():
        part = b["portfolio"][name]
        rows = []
        for frame, tick in zip(ledger["frames"], data["tapes"][name], strict=True):
            members = frame["arms"]["all"]["members"]
            losses = {k: Decimal(m["loss"]) for k, m in members.items()}
            total = sum(losses.values())
            price = Decimal(tick["quotes"][symbol]["mark"])
            unit = Decimal(profile["contracts"][symbol]["contract_size"])
            _check(all(m["finalized"] is True for m in members.values()), "OPEN_BOOKING")
            notionals = {
                k: Decimal(m["account"]["position"]) * price * unit for k, m in members.items()
            }
            rows.append(
                dict(
                    at=frame["time"],
                    reserved=frame["arms"]["all"]["reserved"],
                    net_notional=str(sum(notionals.values())),
                    gross_notional=str(sum(map(abs, notionals.values()))),
                    loss=str(total),
                    largest_loss_share=str(max(losses.values()) / total) if total else None,
                    held={k: m["held"] for k, m in members.items()},
                )
            )
        phases[name] = dict(
            path=rows,
            record=part["record"] if part else None,
            paired=b["measured"]["body"]["results"][name]["paired"]["body"],
        )
    return dict(status=b["status"], phases=phases, known=data["known"], proof=replay["sha256"])


def evaluate(lock, observation, *, lock_pin, observation_pin, cutoff, bars=None, cfg=None):
    """No slot positions or parameter alternatives are treated as portfolio members."""
    _offline()
    lease = read(lock, lock_pin)
    body = read(observation, observation_pin)
    stop = _at(cutoff)
    _check(
        lease["schema"] == VERSION
        and all(lease[k] == v for k, v in LIMITS.items())
        and lease["issued"] < stop <= start.time_ns()
        and set(body) == {"lock", "regime", "portfolio"}
        and body["lock"] == lock_pin,
        "CONTEXT",
    )
    sl08 = (
        dict(status="INSUFFICIENT_EVIDENCE")
        if body["regime"] is None
        else _regime(lease, body["regime"], bars, cfg, stop)
    )
    sl09 = (
        panel.portfolio_review([], None, cutoff)
        if body["portfolio"] is None
        else _portfolio(lease, body["portfolio"], stop)
    )
    return sealed(
        dict(
            schema=VERSION,
            **LIMITS,
            lock=lock_pin,
            parent=lease["parent"],
            observation=observation_pin,
            cutoff=cutoff,
            regime=sl08,
            portfolio=sl09,
        )
    )


def read_role(out, result, orders, *, result_pin, out_pin, slot, run):
    _offline()
    raw = read(out, out_pin)
    _check(
        raw["schema"] == VERSION
        and all(raw[k] == v for k, v in LIMITS.items())
        and _at(raw["cutoff"]) <= start.time_ns()
        and raw["parent"] == _parent(result, orders, result_pin, run)
        and type(slot) is int
        and slot in SLOTS,
        "READ",
    )
    return sealed(
        dict(
            schema=VERSION,
            **LIMITS,
            result=out_pin,
            primary=raw["parent"]["primary"],
            native=raw["parent"]["native"],
            role=raw["parent"]["roles"][SLOTS.index(slot)],
            regime=raw["regime"]["status"],
            portfolio=raw["portfolio"]["status"],
        )
    )


def project(raw, report, *, report_pin):
    body = read(report, report_pin)
    keys = ("context", "archive", "roles", "tests", "n1")
    _check(
        set(body) == {"schema", "register", "authority", *keys}
        and body["schema"] == VERSION
        and body["register"] == start.REGISTER
        and body["authority"] == "NONE"
        and all(pin(body[k]) for k in keys)
        and len({body[k] for k in keys}) == len(keys),
        "REPORT",
    )
    return {
        k: dict(v, check=report_pin if v["first_case"] == "08c" else None)
        for k, v in start.routes(raw).items()
    }
