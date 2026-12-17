"""I05. Reconcile archived flat entries and protected close quotes. JSON on stdout only."""

from collections import Counter
from decimal import Context, Decimal as D, localcontext
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys

from scripts.ops import individual_slot_sources_v1 as sources
from scripts.ops import prepare_double_play_individual_economics_v1 as frozen
from scripts.ops import prepare_double_play_profit_guard_v1 as owner
from scripts.ops.compare_slot_entry_economics_v1 import read_archived_card_v1
from src.experiments import double_play_individual_economics_v1 as trial
from src.experiments.double_play_comparison_lock_v1 import digest, read
from src.experiments.double_play_shadow_signal_v1 import ns
from src.ops.master_v2_card_precheck_v1 import review_entry_cards_v1

require = sources.require


def _card(case):
    path = Path(case["card"])
    root = Path(case["root"])
    require(
        root.resolve() == root
        and root.is_relative_to(Path.home() / ".local/state/peak_trade")
        and path.parents[4] == root
        and path.name == "decision.json",
        "PATH",
    )
    for name in ("market.json", "source-receipts.json", "decision.json"):
        file = path.with_name(name)
        require(
            sha256(sources.raw(file)).hexdigest() == case["files"][str(file.relative_to(root))],
            "CARD_BYTES",
        )
    card, now = read_archived_card_v1(path.parent)
    lane = case["assignment"]["lane_id"]
    review = review_entry_cards_v1({lane: card}, now=now)[lane]
    origin = case["original"]
    side = case["paper"]["fill"]["side"]
    require(
        review["instrument_id"] == case["assignment"]["canonical_instrument_id"]
        and review["venue_native_id"] == case["paper"]["fill"]["instrument_id"]
        and review["mark_digest"] == origin["source_hashes"]["mark"],
        "ORIGIN",
    )
    decision_ns = ns(owner.prior.stamp(origin["decision_time"]))
    return card, review, side, now, decision_ns


def _opening(case, session):
    root = Path(case["root"])
    card, review, side, now, decision_ns = _card(case)
    # The published card may trail the decision. Never backdate a comparison.
    lane = review["lane_id"]
    details = dict(
        session=root.name,
        native=review["venue_native_id"],
        side=side,
        original_decision_ns=decision_ns,
        card_ns=ns(now),
        delay_ns=ns(now) - decision_ns,
        original_card_in_time=ns(now) <= decision_ns,
    )
    (manifest,) = [
        m["sha256"] for m in case["manifests"] if Path(m["file"]) == root / "MANIFEST.sha256"
    ]
    if session is None:
        diagnostic = sources._paper_evidence(root, manifest, None)
        return dict(details, status="UNREGISTERED_SOURCE", diagnostic=diagnostic)
    turn = session["turns"][0]
    sample = sources.paper_opening(
        root, manifest=manifest, confirmation=digest(turn["confirmation"])
    )
    require(
        sample["session"] == session["session"]
        and sample["decision"] == case["original"]["decision"]
        and sample["identity"]["side"] == side
        and sample["episode"] == case["paper"]["fill"]["fill_id"]
        and sample["position_episode"] == turn["before"]
        and sample["closed_by"] == turn["fill"]["fill_id"]
        and decision_ns <= sample["open_ns"],
        "OPENING",
    )
    details.update(
        duration=sample, holding_seconds=str(D(sample["closed_ns"] - sample["open_ns"]) / 10**9)
    )
    if sample["role"] != "DEVELOPMENT":
        return dict(details, status="INDEPENDENT_EXCLUDED")
    # Reconstruct both possible comparisons. The eventual fill may not select a side or size.
    outcomes = {}
    for direction, terms in review["sides"].items():
        if not terms["eligible"]:
            outcomes[direction] = {"status": "CARD_INELIGIBLE"}
            continue
        request = dict(
            slot=sample["slot"],
            role="DEVELOPMENT",
            decision=digest([lane, case["original"]["cycle"], direction, review["mark_digest"]]),
            decision_unix=now,
            side=direction,
            quantity=terms["minimum_contracts"],
            book=review["book_digest"],
            mark=review["mark_digest"],
            selection=digest(review["binding"]),
            budget=review["budget_digest"],
        )
        outcomes[direction] = sources._compare_records(card, request, [sample])
    return dict(details, status="CARD_TIME_COMPARISON_ONLY", comparisons=outcomes)


def _observed(row, binding):
    amount = D(row["position"])
    side = "long" if amount > 0 else "short"
    unit = D(binding["contract"]["contract_size"])
    distance = D(row["distance"])
    price = row["price"]
    q = price["quote"]
    fee = D(q["turnover"]) * D(binding["fee"])
    signed = D(q["turnover"]) * (1 if amount > 0 else -1)
    net = D(q["gross"]) - D(price["opening_fee"]) - fee
    require(
        row["side"] == side
        and amount
        and price["status"] == "POSITIVE"
        and unit > 0
        and distance > 0
        and D(q["turnover"]) > 0
        and 0 <= D(binding["fee"]) < 1
        and D(price["opening_fee"]) >= 0
        and net > 0
        and q["side"] == ("SELL" if amount > 0 else "BUY")
        and row["liquidity"]["risk_admitted"] is True
        and not row["liquidity"]["reason_codes"]
        and row["liquidity"]["book_sha256"] == row["book"]
        and D(row["liquidity"]["quantity_contracts"]) == abs(amount)
        and (D(row["mark"]) - D(row["stop"])) * amount > 0
        and fee == D(price["closing_fee"])
        and net == D(price["net"])
        and signed - fee == D(price["cash"]),
        "COVERAGE",
    )
    return trial.guard.Observation(
        digest(binding),
        row["episode"],
        row["decision"],
        row["known_ns"],
        side,
        distance * unit * abs(amount),
        net,
        D(row["counter"]) / distance,
        signed - fee,
        row["original"],
    )


def _protection(case, seven, eight, session):
    """Fold in decision order. An end label is added only on its native close."""
    binding = session["binding"]
    require(
        seven["lane"] == "LANE_2" and binding["session"] == seven["session"] == eight["session"],
        "PROTECTION_SCOPE",
    )
    history = []
    pending = []
    turns = iter(eight["turns"])
    results = []
    for r, row in zip(seven["rows"], session["rows"], strict=True):
        require((r["decision"], r["episode"]) == (row["decision"], row["episode"]), "ORDER")
        if "forecast" in row:
            observation = _observed(row, binding)
            expected = row["forecast"]["body"]["source"]
            inp, receipts = owner.prior.read_card(case, r, False)
            # Verify receipt hashes, availability and the full fill at the decision clock again.
            book = owner.prior.inputs(Path(case["root"]), receipts, r, inp, binding["contract"])
            quote = owner.scope.close_quote(
                book,
                D(row["position"]),
                D(binding["contract"]["contract_size"]),
                D(str(r["entry_price"])),
                D(binding["fee"]),
            )
            book_ns = int(receipts["book"]["payload"]["data"][0]["ts"]) * 10**6
            book_received_ns = ns(owner.prior.stamp(receipts["book"]["acquired_at_utc"]))
            require(
                receipts["book"]["body_sha256"] == row["book"]
                and book_ns <= book_received_ns <= observation.known_ns
                and quote == row["price"]["quote"],
                "BOOK",
            )
            data = owner.scope.policy_input(inp, owner.scope.replay(inp))
            require(
                r["exit_input_digest"] == observation.consumer
                and ns(owner.prior.stamp(r["decision_time"])) == observation.known_ns
                and ns(r["mark_time"]) <= observation.known_ns
                and data.trading_epoch == r["epoch"]
                and inp.current_price == r["mark"]
                and inp.instrument_id == case["assignment"]["canonical_instrument_id"],
                "CLOCK_BINDING",
            )
            result = trial.protection_trial(
                data,
                inp.policies.entry_exit,
                observation,
                history,
                trusted_input=r["exit_input_digest"],
                trusted_observation=digest(expected),
                trusted_history=trial.confirmed_digest(history, observation.known_ns),
            )
            # The neutral copy has a different consumer digest. The estimates must agree.
            forecast = result["body"]["forecast"]["body"]
            require(
                {k: v for k, v in forecast.items() if k != "source"}
                == {k: v for k, v in row["forecast"]["body"].items() if k != "source"},
                "FORECAST",
            )
            results.append(
                dict(
                    decision=r["decision"],
                    card_ns=ns(r["card_time"]),
                    known_ns=observation.known_ns,
                    mark_event_ns=ns(r["mark_time"]),
                    mark_received_ns=ns(owner.prior.stamp(r["mark_received"])),
                    book_event_ns=book_ns,
                    book_received_ns=book_received_ns,
                    mark=r["mark_hash"],
                    liquidity=row["liquidity"],
                    stop=row["stop"],
                    price=row["price"],
                    book=row["book"],
                    trial=result,
                )
            )
            pending.append(observation)
        if r["outcome"] == "exit":
            turn = next(turns)
            require(turn["before"] == r["episode"] and turn["decision"] == r["decision"], "EXIT")
            if pending and row["status"] == "NATIVE_EXIT" and row["comparison"] == "SAME_FILL":
                ack = turn["confirmation"]
                require(
                    ack["session"] == binding["session"]
                    and ack["decision_id"] == r["decision"]
                    and ack["fill_id"] == turn["fill"]["fill_id"]
                    and ack["confirmed_ns"] >= ns(turn["fill"]["event_time_unix"]),
                    "ACK",
                )
                history.append(
                    trial.guard.Finished(
                        tuple(pending),
                        ack["confirmed_ns"],
                        D(turn["close"]["net"]),
                        ack["binding_digest"],
                    )
                )
            pending = []
    require(
        next(turns, None) is None and len(history) == session["confirmed_training_episodes"],
        "COVERAGE",
    )
    return dict(
        session=binding["session"],
        binding=binding,
        counts=session["counts"],
        confirmed=len(history),
        decisions=results,
        outcomes=Counter(r["trial"]["body"]["outcome"] for r in results),
    )


def prepare(root):
    def file(n):
        (p,) = root.glob(f"Schritt-{n}-*.json*")
        require(p.resolve() == p, "ARCHIVE_PATH")
        return p

    verified = read(json.loads(gzip.decompress(sources.raw(file("31a")))), frozen.PIN)
    study = owner.prior.report(file("31"), verified["source"])
    cycle = owner.prior.report(file("30"), study["source"])
    nine = owner.prior.load(file("09"), cycle["archive"])
    seven = owner.prior.load(file("07"), nine["sources"][0])
    eight = owner.prior.load(file("08"), nine["sources"][2])
    six = owner.prior.load(file("06"), seven["evidence06"], plain=True)
    require(nine["sources"][2] == frozen.EIGHT and eight["base"] == nine["sources"][0], "LINEAGE")
    by_name = {s["session"]: s for s in eight["sessions"]}
    openings = []
    protections = []
    references = []
    with localcontext(Context()):
        for case in six["cases"]:
            openings.append(_opening(case, by_name.get(Path(case["root"]).name)))
        policy = owner.paths.pc.load_paper_liquidity_policy_v1(owner.ROOT)
        for group in zip(
            seven["sessions"],
            eight["sessions"],
            nine["sessions"],
            study["sessions"],
            verified["sessions"],
            strict=True,
        ):
            s, t, n, ref, original = group
            (case,) = [c for c in six["cases"] if c["root"] == s["root"]]
            # Reprice from raw books and original accounting before passing any observations on.
            rebuilt = owner.session(case, s, t, n, ref, policy)
            require(rebuilt == original, "REPRICE")
            if s["lane"] == "LANE_2":
                protections.append(_protection(case, s, t, rebuilt))
            else:
                require(s["lane"] == "LANE_5", "LANE")
                references.append(
                    dict(
                        session=s["session"], role="INDEPENDENT_EXCLUDED", counts=rebuilt["counts"]
                    )
                )
    receiver = Path.home() / ".local/state/peak_trade/scheduled-test-slots-v1/receiver"
    shadow = []
    for folder in sorted(receiver.glob("scheduled-*-s[14]")):
        report = sources.inspect(folder, ())
        item = dict(
            session=folder.name,
            role=report["role"],
            native=report["instrument"],
            profile=report["profile_sha256"],
            source=report.get("manifest", report.get("source")),
            protection="NO_VERIFIED_CLOSE_COVERAGE",
            status=report["status"],
        )
        if report["slot"] == 1 and report["status"] == "HISTORICAL_ONLY":
            item["episodes"] = sources.shadow_openings(
                folder, manifest=report["manifest"], expected_profile=report["profile_sha256"]
            )
        shadow.append(item)
    return trial.result(
        "HISTORICAL_DIAGNOSTIC_ONLY",
        source=frozen.PIN,
        openings=openings,
        shadow=shadow,
        protection=protections,
        references=references,
        independent_test_allowed=False,
    )


if __name__ == "__main__":
    print(
        json.dumps(
            prepare(Path(sys.argv[1])), sort_keys=True, allow_nan=False, separators=(",", ":")
        )
    )
