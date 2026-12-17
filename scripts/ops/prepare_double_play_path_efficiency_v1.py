"""Rebuild the three pinned initial rankings without publishing a selection."""

from dataclasses import asdict
from datetime import datetime
from decimal import Context, localcontext
import gzip
from hashlib import sha256
import json
from pathlib import Path

from src.experiments import double_play_path_efficiency_v1 as study
from src.experiments.double_play_path_efficiency_v1 import check, sealed
from src.ops.economic_md_input_producer_v1 import public_md_source_v1 as md
from src.ops.governed_futures_universe_producer_v1.persistence_v1 import (
    load_and_validate_universe_snapshot_v1,
)
from src.ops.governed_productive_account_equity_authority_producer_v1.current_productive_cap21_to_cap23_productive_persistence_v1 import (
    build_cap22_feature_production_snapshot_for_cap21_universe_only_v1 as rebuild,
)
from src.ops.productive_futures_ranking_producer_v1.persistence_v1 import (
    load_and_validate_ranking_snapshot_v1,
)
from src.ops.single_selected_future_policy_v1.persistence_v1 import load_and_validate_selection_v1

PINS = {
    "49335646858": "c31cfc222ffac0eb064ddf8337719132a744b24111af6364908f18ec35b9d197",
    "49590594194": "21c4c7ca6fa55ed6e794524ccb0190e70b52441a3be6506e4ba8a6ffa3eb4390",
    "8372691855028772": "22355f8ac40e1b5592d869aa9d445c5dcd7d19e75cb77a99aec9ad4546ec6972",
}


def stamp(value):
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    check(dt.tzinfo is not None, "UTC")
    return dt.timestamp()


def decode(r, start, finish):
    check(
        r["method"] == "GET"
        and r["status"] == 200
        and sha256(r["body"].encode()).hexdigest() == r["sha256"]
        and start <= stamp(r["started"]) <= stamp(r["received"]) <= finish,
        "RECEIPT",
    )
    body = json.loads(r["body"])
    check(body["code"] == "0", "RESPONSE")
    name = r["native_id"]
    if r["route"] == "/api/v5/market/history-mark-price-candles":
        return "marks", md.parse_okx_mark_candles_v1(
            body, venue_native_id=name, receive_or_capture_timestamp=r["received"]
        )
    check(
        r["route"] == "/api/v5/market/ticker"
        and len(body["data"]) == 1
        and body["data"][0]["instId"] == name
        and int(body["data"][0]["ts"]) <= stamp(r["received"]) * 1000,
        "TICKER",
    )
    return "ticker", md.parse_okx_ticker_v1(
        body, venue_native_id=name, capture_or_receive_timestamp=r["received"]
    )


def inputs(folder, cap, u):
    start = stamp(cap["started_at_utc"])
    finish = cap["final_observed_unix"]
    names = cap["final_cap21_native_ids"]
    check(
        len(set(names)) == len(names) == cap["final_cap21_eligible"]
        and not any(
            cap[k]
            for k in ("missing_collections", "private_gets", "orders_sent", "permits_created")
        ),
        "SCOPE",
    )
    parts = {name: {} for name in names}
    receipts = {name: {} for name in names}
    with gzip.open(folder / "public-get-receipts.jsonl.gz") as stream:
        for line in stream:
            r = json.loads(line)
            if r["kind"] == "universe":
                continue
            key, parsed = decode(r, start, finish)
            name = r["native_id"]
            check(r["kind"] == "economic" and name in parts and key not in parts[name], "DUPLICATE")
            parts[name][key] = parsed
            receipts[name][key] = dict(sha256=r["sha256"], received=r["received"])
    bundles = {
        name: md.InstrumentPublicMdBundleV1(venue_native_id=name, **pair)
        for name, pair in parts.items()
    }
    with gzip.open(folder / "economic-md-bundles.json.gz") as f:
        check(
            json.loads(json.dumps({k: asdict(v) for k, v in bundles.items()})) == json.load(f),
            "BUNDLES",
        )
    rebuilt = rebuild(
        universe_snapshot=u.to_dict(),
        public_md_source=md.InjectedEconomicMdPublicSourceV1(bundles),
        collection_started_at_unix=start,
        collection_completed_at_unix=finish,
    ).to_dict()
    features = json.loads((folder / "features.json").read_bytes())
    check(json.loads(json.dumps(rebuilt)) == features, "FEATURES")
    identities = {}
    data = {}
    evidence = {}
    for f in features["instruments"]:
        name = f["venue_native_id"]
        key = f["canonical_instrument_id"]
        check(f["feature_production_ready"] and key not in identities, "IDENTITY")
        identities[key] = name
        points = study.series(
            bundles[name].marks, stamp(receipts[name]["marks"]["received"]) * 1000
        )
        data[key] = points
        times = f["mark_window_provenance"]["event_timestamps"]
        check(list(map(int, times)) == sorted(points)[-study.movement.MARK_COUNT :], "WINDOW")
        evidence[key] = f
    original = study.rank(identities, data, {key: max(points) for key, points in data.items()})
    for row in original:
        f = evidence[row["canonical_instrument_id"]]
        check(
            [x["raw_value"] for x in f["raw_features"]]
            == [row["volatility_raw"], row["amplitude_raw"]],
            "RAW",
        )
    return identities, data, original, receipts, features["production_digest"]


def run(root, run_id, pin):
    directory = root / run_id
    raw = (directory / "generation.json").read_bytes()
    check(sha256(raw).hexdigest() == pin, "GENERATION")
    gen = json.loads(raw)
    folder = directory / gen["folder"]
    check(folder.resolve() == folder and folder.parent == directory, "PATH")
    cap = json.loads((folder / "market-capture.json").read_bytes())
    identity = json.loads(gen["identity"])
    revision = identity[6]
    check(
        str(identity[5]) == run_id
        and cap["revision"] == revision
        and cap["final_cap21_round"] == gen["round"],
        "CAPTURE",
    )
    universe = load_and_validate_universe_snapshot_v1(
        folder / f"cap21-{gen['round']}", expected_repository_sha=revision
    )
    ranking = load_and_validate_ranking_snapshot_v1(
        folder / "ranking", expected_repository_sha=revision
    )
    check(universe.ok and ranking.ok, "MANIFEST")
    u, rank = universe.snapshot, ranking.snapshot
    check(
        rank.integrity_digest == gen["ranking"]
        and (rank.universe_snapshot_id, rank.universe_source_digest, rank.universe_payload_digest)
        == (u.snapshot_id, u.source_digest, u.payload_digest),
        "REFERENCES",
    )
    ids, data, original, receipts, production = inputs(folder, cap, u)
    check(
        len(original) == rank.eligible_candidate_count
        and len(rank.ranked_candidates) == study.LIMIT,
        "SIZE",
    )
    for x, y in zip(original[: study.LIMIT], rank.ranked_candidates, strict=True):
        check(
            (
                x["rank"],
                x["canonical_instrument_id"],
                x["venue_native_id"],
                x["balanced_movement_score"],
            )
            == (y.rank, y.canonical_instrument_id, y.venue_native_id, y.total_score),
            "RANK",
        )
    selections = {}
    for lane, anchor in gen["selections"].items():
        loaded = load_and_validate_selection_v1(
            folder / "topology" / lane, expected_repository_sha=revision
        )
        check(loaded.ok, "SELECTION")
        s = loaded.selection
        check(
            s.integrity_digest == anchor
            and s.ranking_integrity_digest == gen["ranking"]
            and s.ranking_snapshot_id == rank.ranking_snapshot_id
            and 1 <= s.selected_rank <= study.LIMIT,
            "BINDING",
        )
        chosen = original[s.selected_rank - 1]
        check(
            s.instrument_id == chosen["canonical_instrument_id"]
            and s.venue_native_id == chosen["venue_native_id"],
            "PICK",
        )
        selections[lane] = dict(rank=s.selected_rank, native=s.venue_native_id, digest=anchor)
    return dict(
        run=run_id,
        revision=revision,
        generation=pin,
        ranking=gen["ranking"],
        production=production,
        observed=cap["final_observed_unix"],
        receipts=receipts,
        selections=selections,
        original=original,
        **study.synchronize(ids, data, original),
    )


def prepare(root):
    with localcontext(Context()):
        return sealed(
            dict(
                schema="double_play_path_efficiency.v1",
                scope="RETROSPECTIVE_MARK_ONLY",
                authority="NONE",
                productive_apply_authorized=False,
                independent_test_allowed=False,
                runs=[run(root, k, v) for k, v in PINS.items()],
            )
        )


if __name__ == "__main__":
    print(
        json.dumps(
            prepare(Path.home() / ".local/state/peak_trade/scheduled-test-slots-v1/inputs"),
            sort_keys=True,
            allow_nan=False,
            separators=(",", ":"),
        )
    )
