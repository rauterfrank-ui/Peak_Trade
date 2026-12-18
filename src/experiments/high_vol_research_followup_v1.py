"""Research-only, point-in-time admission for a recurring high-volatility gap."""

from dataclasses import replace
import math
import re
import hashlib
import json

import pandas as pd

from src.analytics.regimes import RegimeConfig, detect_regimes
from src.experiments.canonical_advanced_search_v1 import SearchAxisV1, SearchSpaceV1
from src.experiments.canonical_regime_aware_evaluation_v1 import FAMILY_VOLATILITY


def recurring_high_vol(meta):
    from src.experiments.canonical_meta_learning_v1 import validate_canonical_meta_learning_v1

    validate_canonical_meta_learning_v1(meta)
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
        # Several failure classes can yield the same INVESTIGATE proposal.
        # Only one matching SL07 finding may supply the cohort.
        proposal = proposals[0]
        if (
            any(p != proposal for p in proposals)
            or proposal not in meta["research_proposals"]
            or proposal["question_id"] != question["question_id"]
            or proposal["applies_to_champion"] is not False
        ):
            raise ValueError("REGIME_PROPOSAL_MISMATCH")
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
        cohorts = [c for c in meta["comparable_cohorts"] if c["cohort_id"] == finding["cohort_id"]]
        contributors = finding["experiment_ids"]
        count = finding["occurrence_count"]
        if (
            question["evidence_status"] != "COMPUTED"
            or finding["recurring"] is not True
            or len(cohorts) != 1
            or not contributors
            or len(set(contributors)) != len(contributors)
            or not set(contributors).issubset(cohorts[0]["experiment_ids"])
            or type(count) is not int
            or count < max(len(contributors), meta["evaluation_policy"]["min_recurrence_count"])
        ):
            raise ValueError("REGIME_PROPOSAL_EVIDENCE_MISMATCH")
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


def instant(value):
    """Admit only explicit UTC clocks, with at most nanosecond precision."""
    if not isinstance(value, str) or not re.fullmatch(
        r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,9})?(?:Z|\+00:00)",
        value,
    ):
        raise ValueError("REGIME_REFERENCE_INVALID_CLOCK")
    return pd.Timestamp(value)


def _unique(items):
    result = dict(items)
    if len(result) != len(items):
        raise ValueError("REGIME_REFERENCE_DUPLICATE_KEY")
    return result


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
    if manifest["schema"] == "github_scheduled_okx_research_v1" and (
        instrument != "inst-eth-usdt-perp"
        or source_class not in ("DECLARED_OFFLINE_DATA", "TEST_ONLY_SYNTHETIC")
    ):
        raise ValueError("REGIME_REFERENCE_WRONG_DELIVERY")
    end = instant(manifest["end"]) + pd.Timedelta(minutes=1)
    if end != end.floor("min") or instant(reference["end_close"]) != end:
        raise ValueError("REGIME_REFERENCE_END_MISMATCH")
    stamps = pd.date_range(end=end, periods=21, freq="min")
    values = {}
    received = []
    seen = set()
    for item in reference["pages"]:
        page, raw = item["page"], item["raw"]
        if (
            manifest["pages"].count(page) != 1
            or page["sha256"] in seen
            or page["path"] != "/api/v5/market/history-mark-price-candles"
            or page["params"]["instId"] != manifest["instrument"]
            or page["params"]["bar"] != "1m"
            or page["sha256"] != hashlib.sha256(raw.encode()).hexdigest()
        ):
            raise ValueError("REGIME_REFERENCE_PAGE_MISMATCH")
        seen.add(page["sha256"])
        requested, receipt = instant(page["requested"]), instant(page["received"])
        if receipt < requested:
            raise ValueError("REGIME_REFERENCE_RECEIPT_PRECEDES_CLOSE")
        payload = json.loads(raw, object_pairs_hook=_unique)
        if payload["code"] != "0":
            raise ValueError("REGIME_REFERENCE_SOURCE_ERROR")
        for row in payload["data"]:
            if (
                not isinstance(row, list)
                or len(row) != 6
                or not isinstance(row[0], str)
                or not re.fullmatch(r"[0-9]{1,15}", row[0])
            ):
                raise ValueError("REGIME_REFERENCE_INVALID_MARK")
            stamp = pd.Timestamp(int(row[0]), unit="ms", tz="UTC") + pd.Timedelta(minutes=1)
            if stamp in stamps:
                if not isinstance(row[4], str) or not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", row[4]):
                    raise ValueError("REGIME_REFERENCE_INVALID_MARK")
                price = float(row[4])
                if stamp in values or row[-1] != "1" or not math.isfinite(price) or price <= 0:
                    raise ValueError("REGIME_REFERENCE_INVALID_MARK")
                values[stamp] = price
                if receipt < stamp:
                    raise ValueError("REGIME_REFERENCE_RECEIPT_PRECEDES_CLOSE")
                received.append(receipt)
    if set(values) != set(stamps):
        raise ValueError("REGIME_REFERENCE_INCOMPLETE")
    prices = [values[t] for t in stamps]
    as_of = instant(decision_time)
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
    if not math.isfinite(row["volatility"]):
        raise ValueError("REGIME_REFERENCE_INVALID_VOLATILITY")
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
