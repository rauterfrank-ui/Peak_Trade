"""Audit only pinned captures and the two original Shadow forecast receipts."""

from pathlib import Path
import gzip
import json
from hashlib import sha256
from decimal import Decimal as D
import sqlite3
import sys
from scripts.ops import scheduled_shadow_forecast_v1 as fw
from scripts.ops.prepare_double_play_path_efficiency_v1 import stamp, study
from src.experiments import double_play_selection_evidence_v1 as audit
from src.experiments.double_play_comparison_lock_v1 import require, sealed
from src.ops.mf_membership_selector_and_rotation_runtime_contract_v1 import (
    EligibleCandidateV1,
    evaluate_policy_a_v1,
)

SOURCE = "2929c5bf4d15b596c15d0f245b2983532ac62cecd6ceabc911980e3ef3b409e1"
BUNDLES = [
    "7f07719e362425ba186fac3aadcfbe2e4b5cb2017b9af3754760d29bb2a3351f",
    "2261fa93195a39838b8a7e543fc24c88327e63ff601218be60ac62c88c5e2863",
]
OPENINGS = {
    2: "baf5c0b7e100d6f7aed945160f50e3ceaf91d5d923cac63e9093cc20092a0ede",
    5: "0c438f16883126b014ba54d4eaa5fab2177264d64d1f1f8b86f1391782c42b9e",
}
LINKS = {
    1: "4d75c9822960305543bf5744f22d42243452d2c7cc1871d5458f8eba8b8d979a",
    4: "264605829404372934157863c5a4b7dcd79e8011dc04eb3e5f244ad8fe62fba4",
}


def pinned(path, pin):
    require(path.resolve() == path and path.is_file(), "PATH")
    data = path.read_bytes()
    require(sha256(data).hexdigest() == pin, "PIN")
    return json.loads(gzip.decompress(data) if path.suffix == ".gz" else data)


def forecast(base, db, source, slot):
    session = f"scheduled-{source['run']}-s{slot}"
    folder = base / "sessions" / session
    state, binding = db.execute(
        "SELECT state,binding FROM jobs WHERE session=? AND slot=?", (session, slot)
    ).fetchone()
    journal = json.loads(binding)
    (deadline,) = db.execute("SELECT deadline FROM runs WHERE id=?", (source["run"],)).fetchone()
    ((preparing,),) = db.execute(
        "SELECT at FROM events WHERE run=? AND slot=? AND state='PREPARING'", (source["run"], slot)
    ).fetchall()
    require(
        preparing
        <= stamp(journal["forecast"]["sealed_at"])
        <= journal["dispatch_at"]
        < deadline - 90
        and stamp(journal["forecast"]["sealed_at"]) - preparing <= 45,
        "RESERVE",
    )
    cfg = json.loads((folder / "selection.json").read_bytes())
    pin = journal["forecast"]
    pinned(folder / "link.json", LINKS[slot])
    link = fw.read_v1(folder / "link.json")
    plan = fw.read_v1(folder / "plan.json")
    scope = plan["scope"]
    selected = source["capture"]["clocks"][f"LANE_{slot}"]
    actual = source["chain"]["records"][str(slot)]["n5"]
    require(
        journal["config"] == cfg
        and cfg["native_instrument_id"]
        == scope["native"]
        == selected[5]
        == actual["venue_native_id"]
        and scope["slot"] == slot
        and scope["session"] == session
        and scope["selection"] == selected[4] == cfg["n5_source"]["selection_digest"]
        and pin["status"] == "FROZEN"
        and fw.digest_v1(link) == pin["digest"]
        and fw.digest_v1({k: v for k, v in plan.items() if k != "exact_content_digest"})
        == plan["exact_content_digest"]
        == link["plan"],
        "DISPATCH",
    )
    frozen = fw.recorded.read_frozen_market_forecast_v1(
        store_root=base / "evidence", job_key=link["job"]
    )
    request = fw.recorded.recorded_market_target_from_frozen_v1(frozen)["market_request"]
    evidence = frozen["forecast_evidence"]
    created = fw._utc(plan["forecast_at_utc"])
    target = fw._utc(request["horizon_start_time_utc"])
    opened = target - fw.timedelta(hours=3)
    require(
        frozen["exact_content_digest"] == link["forecast"]
        and request == plan["request"]
        and request["market_identity"]["instrument_ref"]
        == cfg["canonical_instrument_id"]
        == scope["instrument"]
        and request["market_identity"]["native_instrument_ref"] == scope["native"]
        and request["price_family"] == "MARK_PRICE"
        and request["o4_interval_id"] == "PT1H"
        and request["n_bars"] == 2
        and fw._utc(evidence["forecast_created_at_utc"]) == created
        and target == created.floor("h") + fw.timedelta(hours=1)
        and stamp(selected[0])
        <= created.timestamp()
        <= stamp(pin["sealed_at"])
        <= journal["dispatch_at"]
        < target.timestamp(),
        "CLOCK",
    )
    context = folder / "context"
    manifest = json.loads((context / "capture.json").read_bytes())
    with fw.ranked_shadow_observation_scope_v1(folder / "selection.json"):
        prior = fw.recorded.measure_recorded_market_horizon_v1(
            archive=fw.read_captured_mark_archive_v1(context),
            request=dict(request, horizon_start_time_utc=fw._z(opened), max_end_age_seconds=3600),
            evaluated_at_utc=plan["forecast_at_utc"],
        )
    closes = []
    for h in (1, 2):
        t = int((opened + fw.timedelta(hours=h)).timestamp() * 1000) - 60000
        (price,) = [
            bar[4]
            for file in sorted(context.glob("page-*.json"))
            for bar in json.loads(file.read_bytes())["data"]
            if int(bar[0]) == t and bar[5] == "1"
        ]
        closes.append(price)
    mean = link["mean"]
    require(
        manifest["exact_content_digest"] == plan["inputs"]["capture_manifest_digest"]
        and prior["exact_content_digest"] == plan["inputs"]["previous_measurement_digest"]
        and plan["model"] is None
        and plan["baseline"] == "COLD_START"
        and prior["measurement"]["log_return"]
        == plan["prior_hour"]
        == mean
        == evidence["probabilistic_payload"]["mean_return"]
        and evidence["provenance"]["successor_plan_digest"] == link["plan"]
        and fw.math.isclose(
            fw.math.log(float(closes[1]) / float(closes[0])), mean, rel_tol=0, abs_tol=1e-15
        ),
        "PERSISTENCE",
    )
    require(state == f"SHADOW{slot}_ABORT_VERIFIED", "TERMINAL")
    return dict(
        plan=plan,
        link=link,
        pin=pin,
        state=state,
        preparing=preparing,
        deadline=deadline,
        dispatch=journal["dispatch_at"],
        role="DEVELOPMENT" if slot == 1 else "VALIDATION",
        context_opens=fw._z(opened),
        closes=closes,
        target_end=fw._z(target + fw.timedelta(hours=2)),
        initial=selected,
        actual=actual,
        identical_selection=selected[4] == actual["selection_digest"],
        starter_consumption_proven=False,
        settled=None,
        absolute_error=None,
        profit=None,
    )


def population(source, index, openings):
    cap = source["capture"]
    snapshot = source["ranking"][index]
    names = snapshot["records"]
    at = snapshot["cut"]
    data = pinned(
        Path(cap["refreshed" if index else "path"]) / "economic-md-bundles.json.gz", BUNDLES[index]
    )
    require(set(data) == set(names) == set(cap["scopes"]), "INVENTORY")
    ids = {cap["scopes"][n][0]: n for n in names}
    prices = {}
    for key, n in ids.items():
        row = names[n]
        t = data[n]["ticker"]
        require(
            t["venue_native_id"] == n
            and int(t["ticker_event_timestamp"]) == row[15]
            and [t["bid_px"] or "", t["ask_px"] or ""] == row[17:19]
            and stamp(t["capture_or_receive_timestamp"]) == row[16],
            "QUOTE",
        )
        points = {}
        for m in data[n]["marks"]:
            if m["confirm"] == "1":
                ms = int(m["ts_ms"])
                require(
                    m["venue_native_id"] == n
                    and ms not in points
                    and ms + 60000 <= stamp(m["receive_or_capture_timestamp"]) * 1000
                    and D(m["mark_px"]) > 0,
                    "FINAL",
                )
                points[ms] = m["mark_px"]
        prices[key] = points
    common = study.rank(ids, prices, dict.fromkeys(ids, at))
    original = study.rank(ids, prices, {k: max(v) for k, v in prices.items()})
    rows = []
    for ranks, offset in ((original, 2), (common, 8)):
        for rank in ranks:
            row = names[rank["venue_native_id"]]
            require(
                rank["rank"] == row[offset] and rank["balanced_movement_score"] == row[offset + 5],
                "SCORE",
            )
    for item in common:
        n = item["venue_native_id"]
        row = names[n]
        spec, scope = cap["spec"][n], cap["scopes"][n]
        budget = openings[scope[3]]
        size = audit.capacity(
            spec,
            scope,
            prices[scope[0]][at],
            budget["portfolio"]["initial_equity"],
            row[17:19],
            cap["sizes"][index][n],
        )
        rows.append(
            dict(
                native=n,
                rank=row[2],
                common=item,
                quote_ms=row[15],
                received=row[16],
                mark_received=row[1],
                size=size,
            )
        )
    return dict(cut=at, rows=rows)


def paper_cards(receiver, source, slot, opening):
    session = opening["session"]
    root = receiver / session
    verified = []
    for row in source["paper"][str(slot)]["records"]:
        key, at, result_pin, book_pin, spread, *_ = row
        folder = root / "public" / key
        first = key == session
        result = pinned(
            root / "initial-result.json" if first else folder / "result.json", result_pin
        )
        book = pinned(
            (receiver / (session + "-inputs") if first else folder) / "book.json", book_pin
        )["data"][0]
        card = result["entry_review"]
        fx = pinned(
            (receiver / (session + "-inputs") if first else folder) / "usdc-index.json",
            result["source_hashes"]["usdc-index"],
        )["data"][0]
        require(
            result["source_hashes"]["book"] == book_pin
            and result["observed_unix"] == at <= card["observed_unix"]
            and D(card["available_usdc"])
            == D(opening["portfolio"]["initial_equity"]) / D(fx["idxPx"])
            and card["venue_native_id"] == opening["native_id"]
            and card["binding"]["selection_integrity_digest"] == opening["n5_selection_digest"],
            "CARD",
        )
        folder = receiver / (session + "-inputs") if first else folder
        mark, contract = [
            pinned(folder / (k + ".json"), result["source_hashes"][k])["data"][0]
            for k in ("mark", "instrument")
        ]
        require(
            mark["instId"] == contract["instId"] == card["venue_native_id"]
            and fx["instId"] == "USDC-" + opening["quote"],
            "UNITS",
        )
        lot = D(contract["lotSz"])
        maximum = D(contract["maxMktSz"])
        raw = D(opening["portfolio"]["initial_equity"]) / (
            D(mark["markPx"]) * D(contract["ctVal"]) * D(contract["ctMult"])
        )
        quantity = (min(raw, maximum) // lot) * lot
        bid, ask = D(book["bids"][0][0]), D(book["asks"][0][0])
        require(float(20000 * (ask - bid) / (ask + bid)) == spread, "SPREAD")
        for i, side in enumerate(("BUY", "SELL")):
            s = card["sides"][side]
            require(
                D(s["capacity_contracts"]) == quantity
                and D(s["minimum_contracts"]) == D(contract["minSz"])
                and s["capacity_contracts"] == row[5 + i]
                and s["reasons"] == row[7 + i]
                and s["capacity_reasons"] == row[9 + i]
                and s["capacity_admitted"] is False
                and s["eligible"] is False
                and s["capacity_reasons"]
                and s["reasons"],
                "REASONS",
            )
        verified.append(
            dict(
                at=at,
                mark=mark,
                quantity=str(quantity),
                card_at=card["observed_unix"],
                available_usdc=card["available_usdc"],
                fx=fx,
                book_ms=int(book["ts"]),
                native=opening["native_id"],
                result_pin=result_pin,
                card=card["card_version"],
                status=result["status"],
            )
        )
    return verified


def prepare(archive, state):
    source = pinned(archive.parent / "Schritt-03-Einzelbelege-2026-12-16.json", SOURCE)
    receiver = state / "scheduled-test-slots-v1/receiver"
    base = state / "scheduled-learning-v1/market-research-v1"
    openings = {}
    for slot, pin in OPENINGS.items():
        session = f"scheduled-{source['run']}-s{slot}"
        o = pinned(receiver / (session + "-entry") / session / "paper-opening.json", pin)
        q = o["quote"]
        require(
            o["session"] == session
            and o["n5_selection_digest"] == source["capture"]["clocks"][o["lane"]][4]
            and D(o["allocation_usdc"]) * D(o[q.lower() + "_per_usdc"])
            == D(o["portfolio"]["initial_equity"]),
            "FX",
        )
        openings[q] = o
    (budget,) = {o["allocation_usdc"] for o in openings.values()}
    cards = [
        c for o in openings.values() for c in paper_cards(receiver, source, int(o["lane"][-1]), o)
    ]
    frames = [population(source, i, openings) for i in range(2)]
    prior = ()
    for f in frames:
        ranked = sorted(f["rows"], key=lambda x: x["rank"])
        eligible = [
            EligibleCandidateV1(x["common"]["canonical_instrument_id"], x["rank"])
            for x in ranked[: study.LIMIT]
        ]
        prior, trace = evaluate_policy_a_v1(
            eligible=eligible, prior_membership=prior, holding_ages=dict.fromkeys(prior, 1)
        )
        f["membership"] = prior
        f["trace"] = trace
        clock = source["capture"]["clocks"]["LANE_1" if f is frames[0] else "SHADOW1"]
        at = stamp(clock[0])
        require(
            ranked[0]["native"] == clock[5]
            and max(max(x["received"], x["mark_received"]) for x in ranked) <= at,
            "AS_OF",
        )
        # No validity extension from an individual card observation to a later selection.
        contemporaries = {
            c["native"]: dict(
                instrument=c["native"],
                observed=c["at"],
                known=c["card_at"],
                expires=c["card_at"],
                admitted=False,
                budget_usdc=c["available_usdc"],
            )
            for c in cards
            if c["card_at"] == at
        }
        f["screen"] = audit.selection(
            [x["native"] for x in ranked], contemporaries, at=at, budget=budget, original=clock[5]
        )
    rotation = dict(
        removed=sorted(set(frames[0]["membership"]) - set(prior)),
        added=sorted(set(prior) - set(frames[0]["membership"])),
        custody_released=False,
    )
    require(not rotation["added"] and not rotation["removed"], "UNEXPECTED_REPLACEMENT")
    from contextlib import closing

    with closing(sqlite3.connect((receiver / "jobs.sqlite").as_uri() + "?mode=ro", uri=True)) as db:
        forecasts = [forecast(base, db, source, i) for i in LINKS]
    return sealed(
        dict(
            schema="double_play_selection_evidence.v1",
            authority="NONE",
            productive_apply_authorized=False,
            source=SOURCE,
            bundles=BUNDLES,
            openings=openings,
            frames=frames,
            forecasts=forecasts,
            chain=source["chain"]["records"],
            rotation=rotation,
            verified_cards=cards,
            paper=source["paper"],
            changed_selection_net=None,
            rotation_net=None,
        )
    )


if __name__ == "__main__":
    print(
        json.dumps(
            prepare(Path(sys.argv[1]), Path.home() / ".local/state/peak_trade"),
            sort_keys=True,
            allow_nan=False,
            separators=(",", ":"),
        )
    )
