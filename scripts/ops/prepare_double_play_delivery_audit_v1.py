"""I03. Reconcile the historical receiver with its original sources, without dispatch."""

import argparse
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from scripts.ops import prepare_double_play_daily_report_v1 as history
from scripts.ops.scheduled_test_slots_v1.journal import SURFACES, require
from src.experiments.double_play_daily_report_v1 import (
    digest,
    instant,
    read,
    replay,
    sealed,
    seconds,
)

DAILY = "bc1ea446472f32a428c5d0c136e375ff80988578c9643568958160f893ba77db"
CLOCKS = "6afb1aa0775df612f3128b0691c1a180aaa8036c141b20db407860a6e238247e"
PAPER = set(
    "adv book funding funding-history index instrument mark mark-candles open-interest ticker tiers trade-candles usdc-index".split()
)
SHADOW = set("book funding index mark oi ticker".split())


def raw(path):
    require(not path.is_symlink() and path.is_file(), "SOURCE_PATH")
    return path.read_bytes()


def load(path):
    return json.loads(raw(path))


def clock(event, received, known, used):
    if not all(instant(t) for t in (event, received, known)):
        return "MISSING_CLOCK"
    if event > received:
        return "FUTURE_EVENT"
    if received > known:
        return "BEFORE_RECEIPT"
    if used is None:
        return "USE_UNPROVEN"
    if not instant(used) or used < known:
        return "BEFORE_KNOWLEDGE"
    return "ORDERED"


def candles(rows, received, period):
    # The timestamp is the opening instant. Only closed, confirmed rows count.
    final = []
    for row in rows:
        start = int(row[0])
        if row[-1] == "1":
            if start + period > received * 1000:
                return "PREMATURE_CLOSE"
            final.append(start)
        elif row[-1] != "0":
            return "UNKNOWN_FINALITY"
    if not final:
        return "NO_FINAL_CANDLE"
    if any(a - b != period for a, b in zip(final, final[1:])):
        return "CANDLE_GAP_OR_DUPLICATE"
    return "FINAL_SERIES"


def instrument(name, native):
    base, quote, _ = native.split("-", 2)
    quote = quote.split("_")[0]
    return {
        "index": f"{base}-{quote}",
        "usdc-index": f"USDC-{quote}",
        "card-fx": f"USDC-{quote}",
        "fx": f"USDC-{quote}",
    }.get(name, native)


def inspect_source(folder, name, receipt, native, session, used):
    shadow = "received_at_unix" in receipt
    path = folder / (name + ".json")
    data = raw(path)
    hashed = sha256(data).hexdigest()
    if shadow:
        received = receipt["received_at_unix"]
        query = receipt.get("query", {}).get("instId")
        if receipt.get("source") == "WEBSOCKET":
            proof = receipt["proof"]
            require(
                name == "funding"
                and proof["scope"]["session"] == session
                and proof["scope"]["native"] == native
                and proof["body_sha256"] == hashed
                and proof["received"] == received
                and proof["ack_at"] <= received <= proof["known"]
                and json.loads(proof["ack"])["id"] == proof["generation"],
                "WS_BINDING",
            )
        else:
            require(query is not None, "MISSING_QUERY")
        expected = receipt["sha256"]
    else:
        received = seconds(receipt["acquired_at_utc"])
        query = parse_qs(urlsplit(receipt["endpoint"]).query).get("instId", [None])[0]
        expected = receipt["body_sha256"]
        require(
            receipt["file"] == str(path)
            and receipt["pretrade_decision_id"].startswith((session + ":", session + "-opening-")),
            "RECEIPT_BINDING",
        )
        if receipt.get("schema") == "scheduled.funding.ws.v1":
            require(
                name == "funding"
                and receipt["scope"]["session"] == session
                and receipt["scope"]["native"] == native
                and json.loads(receipt["ack"])["id"] == receipt["generation"]
                and receipt["ack_at"] <= receipt["received"] <= receipt["known"],
                "WS_BINDING",
            )
            received = receipt["received"]
        else:
            require(
                receipt["method"] == "GET"
                and receipt["http_status"] == 200
                and receipt["historical_reuse"] is False,
                "GET_BINDING",
            )
    require(expected == hashed and instant(received), "BODY_OR_RECEIPT")
    body = json.loads(data)
    require(
        body.get(
            "code",
            "0"
            if receipt.get("schema") == "scheduled.funding.ws.v1"
            or receipt.get("source") == "WEBSOCKET"
            else None,
        )
        == "0"
        and body["data"],
        "EMPTY_BODY",
    )
    rows = body["data"]
    symbol = instrument(name, native)
    if query is not None:
        require(query == symbol, "FOREIGN_QUERY")
    if name in ("mark-candles", "trade-candles", "adv"):
        return [
            None,
            received,
            hashed,
            candles(rows, received, 86400000 if name == "adv" else 60000),
        ]
    row = rows[0]
    if name == "tiers":
        require(all(v["instFamily"] == native.rsplit("-", 1)[0] for v in rows), "FOREIGN_FAMILY")
        return [None, received, hashed, "REFERENCE_ONLY"]
    if name == "funding-history":
        times = [int(v["fundingTime"]) for v in rows]
        require(
            all(v["instId"] == native for v in rows)
            and times == sorted(set(times), reverse=True)
            and times[0] <= received * 1000,
            "FUNDING_HISTORY",
        )
        return [times[0] / 1000, received, hashed, "SETTLEMENT_HISTORY"]
    require(row.get("instId", symbol) == symbol, "FOREIGN_INSTRUMENT")
    if name in ("instrument", "inventory"):
        return [None, received, hashed, "REFERENCE_ONLY"]
    if name == "book" and (not row.get("bids") or not row.get("asks")):
        return [None, received, hashed, "MISSING_BOOK_SIDE"]
    # A future funding due date and instrument expiry are not market measurements.
    event = int(row["ts"]) / 1000 if row.get("ts") else None
    status = clock(event, received, receipt.get("proof", receipt).get("known", received), used)
    return [event, received, hashed, status]


def workers(folder, session, receipts):
    receipts = {k: v for k, v in receipts.items() if v.get("source") != "WEBSOCKET"}
    items = load(folder / "request-timing.json")
    require(
        len(items) == len(receipts) and {r["source"] for r in items} == set(receipts),
        "TIMING_INVENTORY",
    )
    generations = set()
    for r in items:
        receipt = receipts[r["source"]]
        require(
            r["path"] == receipt["path"]
            and 0 < r["requested_at_unix"] <= r["received_at_unix"] <= receipt["received_at_unix"],
            "REQUEST_ORDER",
        )
        require(r["attempts"], "MISSING_ATTEMPT")
        for a in r["attempts"]:
            require(
                a.get("worker_session", session) == session
                and a.get("worker_lane", "LANE_" + session[-1]) == "LANE_" + session[-1]
                and 0 <= a["started_after_seconds"] <= a["ended_after_seconds"],
                "WORKER",
            )
            require(a.get("worker_generation"), "GENERATION_UNPROVEN")
            generations.add(a["worker_generation"])
    require(len(generations) == 1, "MIXED_GENERATIONS")
    return next(iter(generations))


def packet(folder, role, native, session, archived):
    issues = set()
    record = dict(role=role, folder=folder.name, sources={})
    path = folder / "receipts.json"
    if not path.exists():
        require(not archived, "LOST_RECEIPTS")
        return dict(record, reasons=["MISSING_RECEIPTS"])
    content = raw(path)
    receipts = json.loads(content)
    record["receipt"] = sha256(content).hexdigest()
    used = None
    if archived:
        require(
            record["receipt"] == archived.get("receipt_sha", archived.get("raw_receipts")),
            "CLOCK_BINDING",
        )
        used = archived.get("cycle_at", archived.get("at"))
        if used and archived.get("known") is not None and archived["known"] > used:
            issues.add("FUNDING_NOT_KNOWN")
        if archived.get("known") is not None:
            record["funding_known"] = archived["known"]
        if archived.get("blocker"):
            issues.add(archived["blocker"])
        if archived.get("clock") == "rejection" or archived.get("status") == "NO_RESULT":
            issues.add(archived["status"])
    if (folder / "blocked.json").exists():
        blocked = load(folder / "blocked.json")
        issues.add(blocked["reason"])
        used = blocked.get("observed_unix", used)
    if (folder / "funding-rejected.json").exists():
        rejected = load(folder / "funding-rejected.json")
        require(rejected["body_sha256"] == receipts["funding"]["body_sha256"], "FUNDING_REJECTION")
        used = rejected["checked_unix"]
        issues.add(rejected["reason"])
    if role == "scope":
        result = folder / "scope-observation.json"
        if result.exists():
            observation = load(result)
            if observation["status"] == "OBSERVED":
                record["scope_result"] = observation["observation"]
            else:
                issues.add(observation["reason"])
        elif not issues:
            issues.add("NO_RESULT")
    record["checked_at"] = used
    expected = {"paper": PAPER, "scope": {"mark", "index"}, "shadow": SHADOW}.get(role)
    if expected is not None and set(receipts) != expected:
        issues.add("INCOMPLETE_SERIES")
    if role == "shadow" and receipts:
        try:
            record["generation"] = workers(folder, session, receipts)
        except (ValueError, KeyError, OSError) as exc:
            issues.add(str(exc) if type(exc) is ValueError else "INCOMPLETE_TIMING")
    if role == "shadow" and (folder / "card-inputs.json").exists():
        card = load(folder / "card-inputs.json")
        require(
            card["session_id"] == session and card["mark_sha256"] == receipts["mark"]["sha256"],
            "CARD_SOURCE",
        )
        directory = folder.parent / card["window_directory"]
        require(
            directory.resolve().parent == folder.parent
            and directory.name == card["window_directory"],
            "WINDOW_PATH",
        )
        record["window"] = directory.name
        record["reviewed"] = card["reviewed_at_unix"]
        for name in ("mark-candles", "trade-candles", "card-fx"):
            r = card["fx"] if name == "card-fx" else card["windows"][name]
            where = folder if name == "card-fx" else directory
            fact = inspect_source(where, name, r, native, session, card["reviewed_at_unix"])
            record["sources"][name] = fact
            if fact[1] > card["reviewed_at_unix"] or fact[3] not in ("ORDERED", "FINAL_SERIES"):
                issues.add(name + ":WINDOW_UNPROVEN")
    for name, r in receipts.items():
        require(name.isascii() and name.replace("-", "").isalnum(), "SOURCE_NAME")
        try:
            fact = inspect_source(folder, name, r, native, session, used)
        except (ValueError, KeyError, OSError) as exc:
            issues.add(name + ":" + (str(exc) if type(exc) is ValueError else "INCOMPLETE_SOURCE"))
            continue
        record["sources"][name] = fact
        knowledge = r.get("proof", r).get("known")
        if knowledge is not None:
            record.setdefault("known", {})[name] = knowledge
        if fact[3] not in (
            "ORDERED",
            "FINAL_SERIES",
            "USE_UNPROVEN",
            "REFERENCE_ONLY",
            "SETTLEMENT_HISTORY",
        ):
            issues.add(name + ":" + fact[3])
    return dict(record, reasons=sorted(issues))


def folders(root):
    for suffix, role in (("public", "paper"), ("scope-inputs", "scope")):
        for path in (root / suffix).glob("*"):
            if path.is_dir():
                yield path, role
    for extension, role in (("-entry", "opening"), ("-inputs", "paper")):
        for path in root.with_name(root.name + extension).rglob("receipts.json"):
            yield path.parent, role
    for path in root.glob("Vorstart-*/public-facts"):
        yield path, "preflight"
    base = root / "Zustand" / root.name if root.name.endswith("-s1") else root
    for path in (base / "sources/shadow" / root.name / "swap-public-facts" / root.name).glob("*"):
        if path.is_dir():
            yield path, "shadow"


def card_clocks(root, native):
    lane = "LANE_" + root.name[-1]
    result = {}
    for path in (root / "instrument-cards" / lane / "versions").glob("*/market.json"):
        row = load(path)
        v = row["body"]
        require(
            path.resolve() == path
            and digest(v) == row["sha256"]
            and v["version"] == path.parent.name
            and v["session_id"] == root.name
            and v["venue_native_id"] == native
            and v["lane_id"] == lane,
            "CARD_BINDING",
        )
        buy = v["budget_assessment"]["BUY"]["observed_unix"]
        require(
            buy == v["budget_assessment"]["SELL"]["observed_unix"] and buy <= v["observed_unix"],
            "CARD_CLOCK",
        )
        capture = v["source_capture_ids"]["mark"]
        require(
            capture.startswith(root.name + ":")
            and capture.endswith(":mark")
            and capture not in result,
            "CARD_CAPTURE",
        )
        result[capture] = dict(
            checked=buy,
            created=v["observed_unix"],
            version=v["version"],
            hashes={k: r["body_sha256"] for k, r in v["sources"].items()},
            funding=v["source_capture_ids"]["funding"],
        )
    return result


def bind_scope(root, native, index):
    # A decision may reuse older candle windows. Join each source independently.
    folders = {
        ("0" if r["folder"].endswith("-inputs") else r["folder"]): r
        for r in index.values()
        if r["role"] in ("scope", "paper")
    }
    base = root / f"slot{root.name[-1]}-scope"
    for chain in base.glob("*"):
        if chain.name == "reviews":
            continue
        links = {}
        for path in chain.glob("*.json"):
            value = load(path)
            body = value["body"]
            context = body["context"]
            require(
                value["sha256"] == digest(body)
                and body["previous"] == path.stem
                and context["session"] == root.name
                and context["instrument"] == native,
                "SCOPE_BINDING",
            )
            links[path.stem] = value["sha256"]
            require(
                set(body["captures"]) == {"mark", "index", "mark-candles", "trade-candles"},
                "SCOPE_SOURCES",
            )
            for name, capture_id in body["captures"].items():
                session, key, kind = capture_id.split(":")
                require(session == root.name and kind == name and key in folders, "SCOPE_CAPTURE")
                packet = folders[key]
                fact = packet["sources"][name]
                require(fact[2] == body["hashes"][name] and fact[1] <= body["known"], "SCOPE_CLOCK")
                if name == "mark":
                    require(fact[0] == body["event"] and "scope" not in packet, "SCOPE_EVENT")
                    packet["scope"] = dict(
                        observation=value["sha256"], known=body["known"], previous=path.stem
                    )
                    if packet.get("scope_result"):
                        require(packet["scope_result"] == value["sha256"], "SCOPE_RESULT")
                if name in ("mark", "index") and fact[3] == "USE_UNPROVEN":
                    fact[3] = "ORDERED"
            require(body["c1"] + 60 <= body["known"], "SCOPE_FINALITY")
        pointer = chain.name
        while pointer in links:
            pointer = links.pop(pointer)
        require(not links, "SCOPE_CHAIN")
    require(all("scope" in p for p in folders.values() if p.get("scope_result")), "MISSING_SCOPE")


def scan(root, native, clocks):
    index = {}
    expected = {}
    if root.name.startswith("scheduled-" + str(clocks["run"]) + "-"):
        slot = root.name[-1]
        source = clocks["slots"][slot]
        require(source["instrument"] == native, "CLOCK_SYMBOL")
        role = "shadow" if slot in "14" else "paper"
        for row in source["rows"]:
            expected[role, row["folder"]] = row
        if slot == "2":
            for row in clocks["scope"]["rows"]:
                expected["scope", row["folder"]] = row
    cards = card_clocks(root, native)
    for folder, role in sorted(folders(root)):
        require(folder.resolve() == folder, "FOREIGN_FOLDER")
        key = "0" if folder.name.endswith("-inputs") else folder.name
        item = packet(folder, role, native, root.name, expected.pop((role, key), None))
        card = cards.pop(f"{root.name}:{key}:mark", None) if role == "paper" else None
        if card:
            require(item["checked_at"] in (None, card["checked"]), "CONFLICTING_MARKET_TIME")
            item["checked_at"] = card["checked"]
            item["card"] = card
            for name, pin in card["hashes"].items():
                if name == "funding":
                    continue
                fact = item["sources"].get(name)
                require(fact and fact[2] == pin, "CARD_HASH")
                if fact[1] > card["checked"]:
                    item["reasons"].append(name + ":BEFORE_RECEIPT")
                elif fact[3] == "USE_UNPROVEN":
                    fact[3] = "ORDERED"
        ref = str(folder.relative_to(root.parent))
        require(ref not in index, "DUPLICATE_PACKET")
        index[ref] = item
    require(not cards, "ORPHAN_CARD")
    require(not expected, "LOST_PACKET")
    if root.name[-1] in "25":
        by_name = {
            ("0" if r["folder"].endswith("-inputs") else r["folder"]): r
            for r in index.values()
            if r["role"] == "paper"
        }
        for current in by_name.values():
            if "card" not in current:
                continue
            card = current["card"]
            name, key, source = card["funding"].split(":")
            require(
                name == root.name and source == "funding" and key in by_name, "SELECTED_FUNDING"
            )
            event, received, body, _ = by_name[key]["sources"]["funding"]
            require(body == card["hashes"]["funding"], "SELECTED_FUNDING_HASH")
            current["selected_funding"] = body
            # Reconstruct FundingSelection.deadline for the historical consumer only.
            if not event <= received <= card["checked"] <= min(received + 15, event + 180):
                current["reasons"].append("SELECTED_FUNDING_EXPIRED")
    bind_scope(root, native, index)
    return index


def capture(folder, revision, refresh=False):
    """Count all inputs, including candidates outside the persisted top 20."""
    ranking = folder / ("slot1-global-ranking" if refresh else "ranking")
    snapshot = load(ranking / "productive_futures_ranking_snapshot_v1.json")
    # CAP22 stores whole seconds but receives the original fractional capture cutoff.
    capture_info = load(folder / "market-capture.json")
    produced = capture_info["final_observed_unix"]
    start = seconds(capture_info["started_at_utc"])
    require(
        capture_info["revision"] == revision
        and int(produced) == seconds(snapshot["produced_at_wall_time"])
        and start <= produced <= seconds(capture_info["completed_at_utc"]),
        "CAPTURE_TIME",
    )
    require(
        snapshot["repository_sha"] == revision and seconds(snapshot["event_time"]) <= produced,
        "RANK_TIME",
    )
    observations = {}
    inventory = []
    for line in gzip.decompress(raw(folder / "public-get-receipts.jsonl.gz")).splitlines():
        item = json.loads(line)
        if item["kind"] == "universe":
            begin, end = seconds(item["request_started_at"]), seconds(item["received_at"])
            require(
                start <= begin <= end <= produced and item["response"]["http_status"] == 200,
                "UNIVERSE",
            )
            inventory.append([begin, end, sha256(line).hexdigest()])
            continue
        name = item["native_id"]
        route = item["route"].split("/")[-1]
        begin, end = seconds(item["started"]), seconds(item["received"])
        require(
            item["kind"] == "economic"
            and item["status"] == 200
            and start <= begin <= end <= produced
            and sha256(item["body"].encode()).hexdigest() == item["sha256"],
            "CAPTURE",
        )
        data = json.loads(item["body"])["data"]
        target = observations.setdefault(name, {})
        require(route not in target, "DUPLICATE_CAPTURE")
        if route == "ticker":
            (ticker,) = data
            require(ticker["instId"] == name, "TICKER")
            event = int(ticker["ts"]) / 1000
            status = clock(event, end, end, produced)
            target["both_sides"] = bool(ticker["askPx"] and ticker["bidPx"])
        else:
            require(route == "history-mark-price-candles", "CAPTURE_ROUTE")
            event = None
            status = candles(data, end, 60000)
        target[route] = [event, begin, end, item["sha256"], status]
    require(
        inventory
        and set(observations) == set(capture_info["final_cap21_native_ids"])
        and len(inventory) + 2 * len(observations) == sum(capture_info["public_gets"].values())
        and len(observations) == snapshot["candidate_count_total"]
        and all(len(row) == 3 for row in observations.values()),
        "RANK_INVENTORY",
    )
    ranking = snapshot["ranked_candidates"]
    for rank, row in enumerate(ranking, 1):
        require(row["rank"] == rank and row["venue_native_id"] in observations, "RANK")
    return dict(
        inventory=inventory,
        inputs=observations,
        ranked=ranking,
        produced=produced,
        ranking=snapshot["integrity_digest"],
    )


def assignment(folder, frame, slot, revision):
    choice = load(folder / "topology" / f"LANE_{slot}" / "single_selected_future_selection_v1.json")
    selected = seconds(choice["selected_at_wall_time"])
    rank = choice["selected_rank"]
    native = choice["venue_native_id"]
    require(
        choice["repository_sha"] == revision
        and choice["ranking_integrity_digest"] == frame["ranking"]
        and frame["produced"] <= selected
        and rank == slot
        and frame["ranked"][rank - 1]["venue_native_id"] == native,
        "SELECTION",
    )
    alternative = next(
        (x for x in frame["ranked"] if x["rank"] > rank and x["eligibility_status"] == "ELIGIBLE"),
        None,
    )
    return dict(
        native=native,
        rank=rank,
        selected=selected,
        selection=choice["integrity_digest"],
        alternative=alternative,
        alternative_has_both_sides=frame["inputs"][alternative["venue_native_id"]]["both_sides"]
        if alternative
        else None,
        alternative_assigned_lane=alternative["rank"]
        if alternative and alternative["rank"] in SURFACES
        else None,
        alternative_execution=None,
    )


def pushes(root, native):
    from scripts.ops import slot2_funding_ws_v1, slot5_funding_ws_v1

    owner = slot2_funding_ws_v1 if root.name.endswith("-s2") else slot5_funding_ws_v1
    frames = {}
    comparisons = []
    for folder in sorted(root.with_name(root.name + "-funding-ws").glob("*")):
        for path in sorted(folder.glob("event-*.json")):
            data = raw(path)
            item = json.loads(data)
            body = json.loads(item["raw"])
            key = sha256(data).hexdigest()
            require(
                item["generation"] == folder.name
                and body["arg"]["instId"] == native
                and int(body["data"][0]["ts"]) == item["event_ms"]
                and item["event_ms"] * 1000000 <= item["received_ns"],
                "PUSH",
            )
            require(frames.setdefault(key, item) == item, "CONFLICTING_PUSH")
        for path in sorted(folder.glob("comparison-*.json")):
            row = load(path)
            hint = row["hint"]
            require(
                row["scope"]["session"] == root.name
                and row["scope"]["native"] == native
                and row["generation"] == folder.name
                and hint["frame"] in frames,
                "PUSH_GENERATION",
            )
            owner._verify_hint(folder, row["scope"], hint, row["compared_ns"])
            comparisons.append(
                dict(
                    frame=hint["frame"],
                    known_ns=hint["known_ns"],
                    compared_ns=row["compared_ns"],
                    expires_ns=hint["expires_ns"],
                    comparison=row["comparison"],
                )
            )
    return dict(events=len(frames), source=digest(frames), comparisons=comparisons)


def delivery(run, slot, job, log, cutoff):
    session = f"scheduled-{run['id']}-s{slot}"
    key = digest([run["origin"], run["id"], run["revision"], slot])
    events = job["events"] if job else []
    previous = run["created"]
    for e in events:
        require(previous <= e["at"] < cutoff, "EVENT_TIME")
        previous = e["at"]
    row = dict(
        session=session,
        identity=key,
        origin=run["origin"],
        revision=run["revision"],
        created=run["created"],
        remote_updated=run["remote_end"],
        deadline=run["deadline"],
        events=events,
        authority="NONE",
        training_allowed=False,
        measurement=None,
    )
    if job is None:
        expired = run["deadline"] <= cutoff
        after = next(
            (
                x["at"]
                for x in log
                if x["state"] == "POLL_OK" and run["deadline"] <= x["at"] < cutoff
            ),
            None,
        )
        return dict(
            row,
            reason="NO_JOURNAL_BEFORE_DEADLINE" if expired else "PENDING",
            next_visible_success=after,
        )
    require(
        events
        and json.loads(job["source"])[4:]
        == [run["origin"], run["id"], run["revision"], run["created"]],
        "JOB_SOURCE",
    )
    reason = job["result"]["kind"] if job["result"] else events[-1]["reason"] or events[-1]["state"]
    return dict(row, reason=reason, result=job["result"])


def reconcile(sources, cutoff):
    checkpoints = replay(sources["receipts"], cutoff=cutoff)
    sessions = {}
    seen = {}
    for run in sources["runs"]:
        if run["id"] in seen:
            require(seen[run["id"]] == run, "CONFLICTING_RUN")
            continue
        seen[run["id"]] = run
        require(
            run["created"] < cutoff and run["deadline"] == run["created"] + sources["max_age"],
            "DEADLINE",
        )
        for slot in SURFACES:
            session = f"scheduled-{run['id']}-s{slot}"
            job = sources["jobs"].get(session)
            row = delivery(run, slot, job, sources["log"], cutoff)
            require(sessions.setdefault(session, row) == row, "CONFLICTING_SLOT")
    require(sources["jobs"].keys() <= sessions.keys(), "ORPHAN_JOB")
    for item in checkpoints["body"]["index"].values():
        require(item["KNOWN"]["session"] in sources["jobs"], "ORPHAN_LEARNING")
    return sessions, checkpoints


def audit(archive):
    # Rebuild from read-only SQLite, GitHub extract and the original sealed receipts.
    args = argparse.Namespace(
        archive=archive,
        runs=archive / "Schritt-29-GitHub-Laeufe-2026-12-14-bis-16.json",
        trusted_runs="e7e36cfef0ce89a34cab9dcb91f4af3601de6d3a95623c5bf61efd27df077fdb",
        trusted_reference="f1d98e12a491759ea2abb05b5859145565c6f0ce443dd99efd15032bc51ed824",
    )
    original = read(history.build(args), DAILY)
    clocks = raw(archive.parent / "Schritt-04-Zeitbelege-2026-12-16.json.gz")
    require(sha256(clocks).hexdigest() == CLOCKS, "CLOCK_FILE")
    clocks = json.loads(gzip.decompress(clocks))
    sessions, checkpoint = reconcile(original["sources"], history.END)
    frames = {}
    for session, row in sessions.items():
        if not row["events"]:
            continue
        _, key, lane = session.split("-")
        base = history.HOST / "inputs" / key
        generation = load(base / "generation.json")
        require(
            generation["identity"] == original["sources"]["jobs"][session]["source"], "GENERATION"
        )
        folder = base / generation["folder"]
        require(folder.resolve().parent == base, "CAPTURE_PATH")
        if key not in frames:
            frames[key] = capture(folder, row["revision"])
        frame = frames[key]
        choice = assignment(folder, frame, int(lane[1]), row["revision"])
        require(
            frame["ranking"] == generation["ranking"]
            and choice["selection"] == generation["selections"]["LANE_" + lane[1]],
            "GENERATION_SELECTION",
        )
        root = history.ROOT / session
        if lane == "s1":
            (refresh,) = root.glob("Markt-*")
            newer = capture(refresh, row["revision"], True)
            selected = load(refresh / "topology/LANE_1/single_selected_future_selection_v1.json")
            require(
                selected["venue_native_id"]
                == choice["native"]
                == load(root / "LANE_1/slot.json")["native_instrument_id"],
                "REFRESH_BINDING",
            )
            choice["refresh_rank"] = next(
                (r["rank"] for r in newer["ranked"] if r["venue_native_id"] == choice["native"]),
                None,
            )
            choice["refresh_selection_rank"] = selected["selected_rank"]
            frames[session] = newer
        packets = scan(root, choice["native"], clocks)
        reasons = Counter(reason for p in packets.values() for reason in p["reasons"])
        row.update(
            assignment=choice,
            packets=packets,
            issues=dict(reasons),
            ws=pushes(root, choice["native"]),
        )
    return sealed(
        dict(
            schema="double_play_delivery_audit.v1",
            source=DAILY,
            clocks=CLOCKS,
            learning_path="A",
            sessions=sessions,
            frames=frames,
            checkpoint=checkpoint,
            authority="NONE",
            training_allowed=False,
        )
    )


def path_a(packets, trusted):
    """Fold verified retries into one diagnostic per delivery, never a return sample."""
    index = {}
    for packet in packets:
        report = read(packet, trusted)
        require(
            report["schema"] == "double_play_delivery_audit.v1"
            and report["source"] == DAILY
            and report["clocks"] == CLOCKS
            and report["learning_path"] == "A"
            and report["authority"] == "NONE"
            and report["training_allowed"] is False,
            "DIAGNOSTIC_SCOPE",
        )
        for session, row in report["sessions"].items():
            require(
                row["session"] == session
                and row["measurement"] is None
                and row["training_allowed"] is False
                and row["authority"] == "NONE",
                "DIAGNOSTIC_ROW",
            )
            issues = Counter(
                reason for p in row.get("packets", {}).values() for reason in p["reasons"]
            )
            require(dict(issues) == row.get("issues", {}), "ISSUE_READBACK")
            entry = dict(
                session=session,
                reason=row["reason"],
                issues=dict(issues),
                source=digest(row),
                measurement=None,
            )
            require(index.setdefault(row["identity"], entry) == entry, "CONFLICTING_DELIVERY")
    require(index, "NO_DELIVERIES")
    return sealed(
        dict(
            learning_path="A",
            source=trusted,
            diagnostics=index,
            training_allowed=False,
            authority="NONE",
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument(
        "--trusted-audit", help="Recompute and return only verified path A diagnostics"
    )
    args = parser.parse_args()
    report = audit(args.archive)
    if args.trusted_audit:
        report = path_a([report], args.trusted_audit)
    print(json.dumps(report, sort_keys=True, allow_nan=False))
