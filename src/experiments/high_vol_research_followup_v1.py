"""Research-only, point-in-time admission for a recurring high-volatility gap."""

from dataclasses import replace
import math
import hashlib
import json

import pandas as pd

from src.analytics.regimes import RegimeConfig, detect_regimes
from src.experiments.canonical_advanced_search_v1 import SearchAxisV1, SearchSpaceV1
from src.experiments.canonical_regime_aware_evaluation_v1 import FAMILY_VOLATILITY


def recurring_high_vol(meta):
    for question in meta["questions"]:
        if question["question_id"] != "REGIME_RECURRING_FAILURE_MODES":
            continue
        proposals = [
            p
            for p in question["research_proposals"]
            if (
                p["kind"],
                p["target_kind"],
                p["target"],
                p["authority"],
                p["reason"],
                p["promotion_authority"],
            )
            == (
                "INVESTIGATE",
                "regime",
                "high_vol",
                "RESEARCH_ONLY",
                "RECURRING_FAILURE_MODE",
                "NONE",
            )
        ]
        if not proposals:
            return None
        (proposal,) = proposals
        matches = [
            f
            for f in question["findings"]
            if f["recurring"]
            and f["regime"] == proposal["target"]
            and f["failure_class"] == "REJECTED_REALITY_GAP"
        ]
        if len(matches) != 1:
            return None
        finding = matches[0]
        return dict(
            proposal_id=proposal["proposal_id"],
            meta_identity=meta["meta_learning_identity"],
            source_experiments=sorted(finding["experiment_ids"]),
            cohort=finding["cohort_id"],
            predicted_disposition=finding["failure_class"],
            metric="SL07.overall_disposition",
            horizon="one completed follow-up",
            policy="research.regime.recurrence.v1",
        )
    return None


def reference_for_start(reference, *, instrument, source_class, decision_time):
    """One independent regime observation at the start of the replay, never a window-wide label."""
    if reference is None:
        return None, "MISSING_MARK_REFERENCE"
    if (reference["instrument"], reference["source_class"]) != (instrument, source_class):
        raise ValueError("REGIME_REFERENCE_SOURCE_MISMATCH")
    manifest = reference["manifest"]
    if (
        manifest["schema"]
        not in {"github_scheduled_okx_research_v1", "eth_scheduled_opening_mark_v1"}
        or manifest["instrument"] != "ETH-USDT-SWAP"
    ):
        raise ValueError("REGIME_REFERENCE_WRONG_DELIVERY")
    if manifest["schema"] == "eth_scheduled_opening_mark_v1" and (
        instrument != "ETH-USDT-SWAP" or source_class != "RESEARCH_PUBLIC_OKX_MARK"
    ):
        raise ValueError("REGIME_REFERENCE_WRONG_DELIVERY")
    end = pd.Timestamp(manifest["end"]) + pd.Timedelta(minutes=1)
    if pd.Timestamp(reference["end_close"]) != end:
        raise ValueError("REGIME_REFERENCE_END_MISMATCH")
    stamps = pd.date_range(end=end, periods=21, freq="min")
    values = {}
    received = []
    for item in reference["pages"]:
        page, raw = item["page"], item["raw"]
        if (
            page not in manifest["pages"]
            or page["path"] != "/api/v5/market/history-mark-price-candles"
            or page["params"]["instId"] != manifest["instrument"]
            or page["params"]["bar"] != "1m"
            or page["sha256"] != hashlib.sha256(raw.encode()).hexdigest()
        ):
            raise ValueError("REGIME_REFERENCE_PAGE_MISMATCH")
        payload = json.loads(raw)
        if payload["code"] != "0":
            raise ValueError("REGIME_REFERENCE_SOURCE_ERROR")
        for row in payload["data"]:
            stamp = pd.Timestamp(int(row[0]), unit="ms", tz="UTC") + pd.Timedelta(minutes=1)
            if stamp in stamps:
                price = float(row[4])
                if stamp in values or row[-1] != "1" or not math.isfinite(price) or price <= 0:
                    raise ValueError("REGIME_REFERENCE_INVALID_MARK")
                values[stamp] = price
                receipt = pd.Timestamp(page["received"])
                if receipt < stamp or receipt < pd.Timestamp(page["requested"]):
                    raise ValueError("REGIME_REFERENCE_RECEIPT_PRECEDES_CLOSE")
                received.append(receipt)
    if set(values) != set(stamps):
        raise ValueError("REGIME_REFERENCE_INCOMPLETE")
    prices = [values[t] for t in stamps]
    as_of = pd.Timestamp(decision_time)
    known = max(received)
    if known < stamps[-1]:
        raise ValueError("REGIME_REFERENCE_RECEIPT_PRECEDES_CLOSE")
    if known > as_of or stamps[-1] > as_of:
        return None, "REFERENCE_KNOWN_AFTER_DECISION"
    if as_of - stamps[-1] > pd.Timedelta(minutes=1):
        return None, "REFERENCE_STALE_AT_DECISION"
    config = RegimeConfig(vol_annualization_factor=365 * 24 * 60)
    data = pd.DataFrame({"mark": prices}, index=stamps)
    row = detect_regimes(data, config, price_col="mark").iloc[-1]
    if row["vol_regime"] != "high_vol":
        return None, "OBSERVED_REGIME_OTHER"
    return dict(
        reference=reference,
        family=FAMILY_VOLATILITY,
        label="high",
        research_label="high_vol",
        decision_as_of=as_of.isoformat(),
        label_as_of=known.isoformat(),
        annualized_volatility=float(row["volatility"]),
        rule=config.to_dict(),
        mapping_version="eth.final-minute-mark.volatility.v1",
    ), None


def followup_request(request):
    return replace(
        request,
        regime="high_vol",
        search_space=SearchSpaceV1(
            request.search_space.search_space_id,
            (SearchAxisV1("fast_window", (10,)), SearchAxisV1("slow_window", (60, 90))),
        ),
    )
