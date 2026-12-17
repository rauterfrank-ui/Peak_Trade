"""Bounded retrospective measurements. No strategy registration or optimization."""

from math import isfinite
from statistics import fmean
from decimal import Decimal
import pandas as pd

from src.experiments.double_play_comparison_lock_v1 import require, sealed
from src.strategies.el_karoui.el_karoui_vol_model_strategy import ElKarouiVolatilityStrategy
from src.strategies.gatheral_cont.vol_regime_overlay_strategy import VolRegimeOverlayStrategy
from src.strategies.ehlers.ehlers_cycle_filter_strategy import EhlersCycleFilterStrategy
from src.strategies.bouchaud.bouchaud_microstructure_strategy import BouchaudMicrostructureStrategy
from src.strategies.lopez_de_prado.meta_labeling_strategy import MetaLabelingStrategy
from src.strategies.ideas.rsi_keltner import RsiKeltnerStrategy
from src.strategies.bollinger import BollingerBandsStrategy
from src.strategies.breakout_donchian import DonchianBreakoutStrategy


def observe(points, known, at):
    """Only final closes from a single original packet. Retain the denominator."""
    require(
        len(points) >= 61
        and isfinite(at)
        and points[-1][0] + 60000 <= known * 1000 <= at * 1000
        and all(t % 60000 == 0 and isfinite(v) and v > 0 for t, v in points)
        and all(b[0] - a[0] == 60000 for a, b in zip(points, points[1:])),
        "WINDOW",
    )
    frame = pd.DataFrame(
        {"close": [v for _, v in points]},
        index=pd.to_datetime([t for t, _ in points], unit="ms", utc=True),
    )
    close = frame.close
    el = ElKarouiVolatilityStrategy()
    returns = close.pct_change()
    vol = el.vol_model.calculate_realized_vol(returns)
    win = vol.tail(el.lookback_window)
    lower = int((win < win.iloc[-1]).sum())
    pct = float(el.vol_model.calculate_vol_percentile(vol).iloc[-1])
    long = int(el.generate_signals(frame).iloc[-1])
    require(lower / len(win) == pct and long == int(pct <= el.high_threshold), "VOLATILITY")
    overlay = VolRegimeOverlayStrategy()
    rv, low, high, lb = overlay._realized_vol_and_quantiles(close)
    dd = 1 - close.iloc[-1] / close.max()
    high_vol = bool(rv.iloc[-1] > high.iloc[-1])
    breach = bool(dd > overlay.cfg.max_intraday_dd)
    mask = int(overlay.generate_signals(frame).iloc[-1])
    require(mask == int(not (high_vol or breach)), "OVERLAY")
    ehlers = EhlersCycleFilterStrategy().generate_signals(frame)
    events = BollingerBandsStrategy().generate_signals(frame)
    channel = DonchianBreakoutStrategy()
    state = channel.generate_signals(frame)
    last = 0
    for i in range(channel.lookback, len(points)):
        past = [p for _, p in points[i - channel.lookback : i]]
        price = points[i][1]
        change = int(price > max(past)) - int(price < min(past))
        last = change or last
        require(int(state.iloc[i]) == last, "CHANNEL")
    for stub in (MetaLabelingStrategy(), RsiKeltnerStrategy()):
        require((stub.generate_signals(frame) == 0).all(), "STUB_CHANGED")
    return dict(
        first=points[0][0],
        last=points[-1][0],
        known=known,
        at=at,
        close=points[-1][1],
        el=dict(
            vol=float(vol.iloc[-1]),
            lower=lower,
            denominator=len(win),
            valid=int(win.count()),
            percentile=pct,
            valid_only=lower / int(win.count()),
            regime=el.vol_model.regime_for_percentile(pct).value,
            position=long,
        ),
        gatheral=dict(
            window=lb,
            vol=float(rv.iloc[-1]),
            low=float(low.iloc[-1]),
            high=float(high.iloc[-1]),
            peak=float(close.max()),
            drawdown=float(dd),
            vol_block=high_vol,
            dd_block=breach,
            position=mask,
        ),
        ehlers=None if ehlers.attrs["insufficient_history"] else int(ehlers.iloc[-1]),
        bollinger=dict(
            event=int(events.iloc[-1]),
            exits=[t for (t, _), v in zip(points, events, strict=True) if v == -1],
            entries=[t for (t, _), v in zip(points, events, strict=True) if v == 1],
        ),
        donchian=dict(prior_low=min(past), prior_high=max(past), breakout=change, state=last),
        lopez=None,
        rsi_keltner=None,
    )


def liquidity(rows):
    """Snapshots of summed visible depth are not trades or consecutive exchange ticks."""
    strategy = BouchaudMicrostructureStrategy()
    n = strategy.cfg.lookback_ticks
    data = []
    for r in rows:
        flow = r["windows"]["1"]["flow"]
        require(flow == dict(status="NO_TAPE", pressure=None), "FLOW_CHANGED")
        b, a = (float(r["depth"][k + "_contracts"]) for k in ("bid", "ask"))
        require(isfinite(b + a) and b > 0 and a > 0, "DEPTH")
        data.append(
            dict(
                decision=r["decision"],
                known=r["known"],
                trade_hash=r["trade_hash"],
                book=r["clocks"]["book"],
                bid_size=b,
                ask_size=a,
                close=float(r["mark"]),
                imbalance=(b - a) / (b + a),
                flow=None,
            )
        )
    require(
        len({r["decision"] for r in data}) == len(data)
        and len(data) >= n
        and all(r["known"] < s["known"] for r, s in zip(data, data[1:])),
        "ORDER",
    )
    result = strategy.generate_signals(pd.DataFrame(data))
    for j, item in enumerate(data):
        mean = None
        if j + 1 >= n:
            mean = fmean(v["imbalance"] for v in data[j + 1 - n : j + 1])
            require(int(result.iloc[j]) == int(mean > strategy.cfg.imbalance_threshold), "BOOK")
        item.update(
            start_ms=data[j + 1 - n]["book"]["event_ms"] if mean is not None else None,
            mean=mean,
            signal=None if mean is None else int(result.iloc[j]),
        )
    return data


def keys(obs):
    return dict(
        book_at_trigger=obs.get("book_signal"),
        el=obs["el"]["position"],
        gatheral_vol=obs["gatheral"]["vol_block"],
        drawdown=obs["gatheral"]["dd_block"],
        ehlers=obs["ehlers"],
        bollinger=obs["bollinger"]["event"],
        donchian=obs["donchian"]["state"],
    )


def compare(records):
    """Leave every unresolved label out. Each feature competes on matched cases."""
    require(len({r["decision"] for r in records}) == len(records), "DUPLICATE")
    history = []
    results = []
    pairs = {}
    for row in records:
        obs = row["observation"]
        features = keys(obs)
        require(not history or history[-1]["observation"]["at"] < obs["at"], "CHRONOLOGY")
        predictions = {}
        for purge in (False, True):
            prefix = "separate" if purge else "overlap"
            pool = [
                h
                for h in history
                if h["side"] == row["side"]
                and h["cash"]
                and h["cash"]["resolved"] < obs["at"]
                and (not purge or h["cash"]["resolved"] * 1000 < obs["first"])
            ]
            for name, value in features.items():
                if value is None:
                    continue
                controls = [
                    h
                    for h in pool
                    if keys(h["observation"])[name] is not None
                    and (
                        name not in ("gatheral_vol", "drawdown")
                        or keys(h["observation"])["el"] == features["el"]
                    )
                    and (
                        not purge
                        or name != "book_at_trigger"
                        or h["cash"]["resolved"] * 1000 < obs["book_start"]
                    )
                ]
                subset = [h for h in controls if keys(h["observation"])[name] == value]
                if not subset:
                    continue

                def estimate(group):
                    return (1 + sum(Decimal(t["cash"]["net"]) > 0 for t in group)) / (
                        2 + len(group)
                    )

                predictions[prefix + "_" + name] = dict(
                    control=estimate(controls),
                    candidate=estimate(subset),
                    baseline_ids=[h["decision"] for h in controls],
                    ids=[h["decision"] for h in subset],
                )
        freeze = sealed(
            dict(
                decision=row["decision"],
                features=features,
                side=row["side"],
                at=obs["at"],
                predictions=predictions,
            )
        )
        cash = row["cash"]
        if cash:
            require(cash["resolved"] > obs["at"] and isfinite(float(cash["net"])), "LABEL")
            y = int(Decimal(cash["net"]) > 0)
            for k, v in predictions.items():
                pairs.setdefault(k, []).append(((v["control"] - y) ** 2, (v["candidate"] - y) ** 2))
        results.append(freeze)
        history.append(row)
    summary = {
        k: dict(n=len(p), baseline=fmean(a for a, _ in p), candidate=fmean(b for _, b in p))
        for k, p in pairs.items()
    }
    return dict(frozen=results, summary=summary, independent_increment=None)


def review(packet, anchor):
    """Provide questions only. No write to the SL11 stores."""
    from src.experiments.double_play_comparison_lock_v1 import read
    from src.experiments.double_play_meta_questions_v1 import READERS

    body = read(packet, anchor)
    return dict(
        source=anchor,
        authority="NONE",
        training_allowed=False,
        closed=[k for k, v in body["history"].items() if v["status"]],
        independent_test_allowed=False,
        questions=[
            dict(
                reader=READERS["B"],
                topic="ADDED_NET_INFORMATION_BEYOND_SIDE",
                status="NO_UNSEEN_SESSION",
            ),
            dict(
                reader=READERS["C"],
                topic="VOLATILITY_DENOMINATOR_AND_OVERLAP",
                status="DESCRIPTIVE_ONLY",
            ),
        ],
        meta="NO_PROMOTION",
        apply=False,
    )
