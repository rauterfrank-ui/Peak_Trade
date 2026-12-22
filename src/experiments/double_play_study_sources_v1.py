"""Read-only materialization of pinned Paper public GETs, including settlement marks."""

from datetime import datetime, timezone
from decimal import Decimal as D
from fractions import Fraction as Q
from hashlib import sha256
import json
import os
import stat
import re
from pathlib import Path
from urllib.parse import urlsplit, parse_qs
from src.experiments.double_play_comparison_lock_v1 import digest
from src.experiments.double_play_independent_effect_v1 import ns
from src.ops.productive_futures_accounting_runtime_binding_v1.models_v1 import ContractMetadataV1


ROUTES = {
    "instrument": "public/instruments",
    "book": "market/books",
    "tiers": "public/position-tiers",
    "mark": "public/mark-price",
    "funding": "public/funding-rate",
    "funding-history": "public/funding-rate-history",
    "mark-candles": "market/history-mark-price-candles",
}


def check(ok, why):
    if not ok:
        raise ValueError("ORIGINAL_" + why)


def metadata(spec):
    return ContractMetadataV1(
        **{
            k: v if k in ("symbol", "contract_type", "quote_currency") else D(v)
            for k, v in spec.items()
        }
    )


def raw(path):
    if path.resolve(strict=True) != path or not path.is_file() or path.stat().st_nlink != 1:
        raise ValueError("ORIGINAL_PATH")
    return path.read_bytes()


def _utc(text):
    time = datetime.fromisoformat(text.replace("Z", "+00:00"))
    delta = time - datetime(1970, 1, 1, tzinfo=timezone.utc)
    return ((delta.days * 86400 + delta.seconds) * 10**6 + delta.microseconds) * 1000


def _paths(receiver, session, capture):
    check(
        re.fullmatch(r"scheduled-[1-9][0-9]*-s[25]", session)
        and re.fullmatch("0|[a-f0-9]{32}", capture),
        "CAPTURE",
    )
    root = Path(receiver) / session
    folder = root.with_name(session + "-inputs") if capture == "0" else root / "public" / capture
    return root / "paper-profile.json", folder


def reference(receiver, session, capture):
    """For the independent archive owner. A reference does not grant permission."""
    profile, folder = _paths(receiver, session, capture)
    return dict(
        session=session,
        capture=capture,
        profile=sha256(raw(profile)).hexdigest(),
        receipts=sha256(raw(folder / "receipts.json")).hexdigest(),
    )


def capture(receiver, ref):
    session, cid = ref["session"], ref["capture"]
    profile, folder = _paths(receiver, session, cid)
    config, manifest = raw(profile), raw(folder / "receipts.json")
    check(
        sha256(config).hexdigest() == ref["profile"]
        and sha256(manifest).hexdigest() == ref["receipts"],
        "PIN",
    )
    p, m = json.loads(config), json.loads(manifest)
    a = p["contract"]
    s = a["symbol"]
    b = p["binding"]
    check(
        p["authority"] == "NONE"
        and b["session_id"] == session
        and b["venue_native_id"] == s
        and b["environment"] == "INTERNAL_SIMULATED_EXECUTION"
        and b["fee_rate"] == p["fee_rate"]
        and metadata(a).to_dict() == a,
        "PROFILE",
    )
    data = {}
    times = {}
    for name, route in ROUTES.items():
        meta = m[name]
        url = urlsplit(meta["endpoint"])
        args = parse_qs(url.query)
        file = folder / (name + ".json")
        payload = raw(file)
        check(
            meta["body_sha256"] == sha256(payload).hexdigest()
            and meta["auth_header_sent"] is False
            and meta["data_safety_source_kind"] == "real"
            and meta["http_status"] == 200
            and meta["pretrade_decision_id"] == f"{session}:{cid}:{name}"
            and meta["file"] == str(file)
            and meta["method"] == "GET"
            and meta["get_performed"] is True
            and meta["historical_reuse"] is False
            and not meta["error_class"]
            and not url.netloc
            and not url.scheme
            and url.path == "/api/v5/" + route
            and (
                args.get("instId") == [s]
                if name != "tiers"
                else args.get("instFamily") == [data["instrument"][0]["instFamily"]]
                and args.get("tdMode") == ["cross"]
            )
            and (name != "mark-candles" or args.get("bar") == ["1m"]),
            "RECEIPT",
        )
        times[name] = _utc(meta["acquired_at_utc"])
        obj = json.loads(payload)
        check(obj["code"] == "0", "RESPONSE")
        data[name] = obj["data"]
    (inst,), (mark,), (book,), (fund,) = map(data.get, ("instrument", "mark", "book", "funding"))
    (tier,) = [
        v for v in data["tiers"] if v["instFamily"] == inst["instFamily"] and v["tier"] == "1"
    ]
    check(
        inst["ctType"] == a["contract_type"] == "linear"
        and inst["state"] == "live"
        and inst["settleCcy"] == a["quote_currency"]
        and all(v["instId"] == s for v in (inst, mark, fund, *data["funding-history"])),
        "INSTRUMENT",
    )
    values = dict(
        contract_size=Q(inst["ctVal"]) * Q(inst["ctMult"]),
        min_qty=inst["lotSz"],
        tick_size=inst["tickSz"],
        initial_margin_rate=tier["imr"],
        maintenance_margin_rate=tier["mmr"],
        max_leverage=tier["maxLever"],
    )
    check(all(Q(v) == Q(a[k]) > 0 for k, v in values.items()), "SPEC")
    return dict(
        hashes={k: m[k]["body_sha256"] for k in ROUTES},
        spec=a,
        fee=p["fee_rate"],
        fee_model=p["fee_model"],
        revision=p["repository_sha"],
        first_ns=min(times.values()),
        known_ns=max(times.values()),
        times=times,
        raw=data,
    )


def validate(snapshot, rule, contract, at):
    spec = snapshot["spec"]
    i = snapshot["raw"]["instrument"][0]
    (t,) = [
        v
        for v in snapshot["raw"]["tiers"]
        if v["instFamily"] == i["instFamily"] and v["tier"] == "1"
    ]
    q = Q(rule["quantity"])
    check(
        digest(spec) == contract["spec"]
        and spec["symbol"] == contract["instrument"]
        and snapshot["revision"] == rule["revision"]
        and snapshot["fee_model"] == rule["fee_model"]
        and Q(snapshot["fee"]) == Q(contract["taker"])
        and snapshot["known_ns"] <= at
        and at - snapshot["first_ns"] <= rule["fresh_ns"]
        and (not i.get("expTime") or int(i["expTime"]) * 10**6 > rule["through_ns"]),
        "VALIDITY",
    )
    check(
        Q(i["minSz"]) <= q <= Q(t["maxSz"])
        and 2 * q <= Q(i["maxMktSz"])
        and q % Q(i["lotSz"]) == 0,
        "SIZE",
    )


def bind(request, spec, rule, authority, ref, now):
    snapshot = capture(authority.receiver, ref)
    contract = spec["contract"]
    economics = request["economics"]
    validate(snapshot, rule, contract, economics["known_ns"])
    check(
        snapshot["known_ns"] <= economics["known_ns"] <= now
        and Q(spec["terms"]["costs"]["taker"]) == Q(contract["taker"]),
        "COSTS",
    )
    proof = {
        k: rule[k]
        for k in ("through_ns", "duration_ns", "quantity", "max_exits", "low", "high", "max_mark")
    }
    proof.update(
        contract=contract,
        spec=snapshot["spec"],
        known_ns=max(snapshot["known_ns"], rule["known_ns"]),
        basis=digest([ref, rule]),
        funding_abs_sum=str(D(rule["max_rate"]) * rule["max_settlements"]),
    )
    check(
        Q(proof["funding_abs_sum"]) == Q(rule["max_rate"]) * rule["max_settlements"],
        "RATE_PRECISION",
    )
    economics.update(support_proof=proof, basis=digest(proof))


def recheck(p, plan, rule, authority, now):
    r = plan["body"]["request"]
    validate(
        capture(authority.receiver, p["archive"]),
        rule,
        p["development"]["body"]["spec"]["contract"],
        r["economics"]["known_ns"],
    )
    check(r["economics"]["support_proof"]["basis"] == digest([p["archive"], rule]), "DRIFT")


def _file_hash(folder, name):
    """Hash the opened regular file, without resolving any link in the capture."""
    fd = os.open(name + ".json", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
    try:
        info = os.fstat(fd)
        check(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, "PATH")
        h = sha256()
        while chunk := os.read(fd, 65536):
            h.update(chunk)
        return h.digest()
    finally:
        os.close(fd)


def _originals(receiver, session, refs):
    """Rehash every original byte in receipt order, including the shared profile."""
    root = Path(receiver)
    check(root.resolve(strict=True) == root, "PATH")
    profile = sha256(raw(root / session / "paper-profile.json")).hexdigest()
    public = root / session / "public"
    if any(ref["capture"] != "0" for ref in refs):
        check(public.resolve(strict=True) == public, "PATH")
    h = sha256()
    lanes = _readers(root, len(refs))
    if lanes == 1:
        for i in range(0, len(refs), _BATCH):
            h.update(_read_hashes(root, session, profile, refs[i : i + _BATCH]))
        return h
    from concurrent.futures import ThreadPoolExecutor
    from contextvars import copy_context

    def read(item):
        context, group = item
        return context.run(_read_hashes, root, session, profile, group)

    # Keep one bounded wave in flight. map yields capture order even when
    # later folders finish first. Every descriptor closes before returning.
    with ThreadPoolExecutor(max_workers=lanes) as pool:
        for i in range(0, len(refs), lanes * _BATCH):
            wave = refs[i : i + lanes * _BATCH]
            width = (len(wave) + lanes - 1) // lanes
            groups = (wave[j : j + width] for j in range(0, len(wave), width))
            for hashes in pool.map(read, ((copy_context(), group) for group in groups)):
                h.update(hashes)
    return h


_BATCH = 2048


def _readers(root, count):
    if count < 256:
        return 1
    from src.experiments import double_play_study_store_v1 as store

    capacity = store.capacity(root)
    if capacity["load_per_cpu"] is None:
        return 1
    available = max(1, (os.cpu_count() or 1) - 1)
    if capacity["status"] == "OK":
        return min(3, available)
    # A disk-only warning does not constrain a second bounded, read-only
    # verifier. Preserve the single reader on any other pressure or unknown.
    if (
        capacity["status"] == "WARN"
        and capacity.get("cpu_busy") is False
        and capacity.get("memory_pressure") == "NORMAL"
        and 0
        < capacity.get("reserve_bytes", 0)
        < capacity.get("free_bytes", 0)
        <= capacity.get("warning_bytes", 0)
    ):
        return min(2, available)
    return 1


def _read_hashes(root, session, profile, refs):
    from src.experiments.double_play_study_peer_v1 import check_time

    hashes = bytearray()
    for ref in refs:
        check_time()
        check(ref["session"] == session and ref["profile"] == profile, "PIN")
        _, folder = _paths(root, session, ref["capture"])
        fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            check(_file_hash(fd, "receipts").hex() == ref["receipts"], "PIN")
            for name in ROUTES:
                hashes.extend(_file_hash(fd, name))
        finally:
            os.close(fd)
    check_time()
    return hashes


def _prefix(events, refs, ctx, rule, receiver):
    return digest([str(receiver), events, refs, ctx["native"], ctx["selection"], rule])


def guard(events, refs, ctx, rule, authority, now, *, parent=None, attest=False):
    """Only reuse interpretation of an exact, independently witnessed prefix.

    Rehash all prior bytes on every extension. END and both final reviews
    always parse and validate every original again, even with a witness.
    """
    terms = ctx["native"]["body"]["test_terms"]
    due = terms["funding_due"]
    exits = 0
    settled = {}
    start = ctx["selection"]["body"]["start_ns"]
    check(events and len(events) == len(refs), "COVERAGE")
    h = sha256()
    offset = 0
    if parent is not None and len(events) > 1 and events[-1]["kind"] != "END":
        token = authority.get("witnesses", parent)
        proof = token["originals"]
        check(
            token["head"] == parent
            and token["at_ns"] <= now
            and proof["prefix"] == _prefix(events[:-1], refs[:-1], ctx, rule, authority.receiver),
            "PREFIX",
        )
        h = _originals(authority.receiver, ctx["selection"]["body"]["session"], refs[:-1])
        check(h.hexdigest() == proof["bodies"], "RECEIPT")
        # Carry limits and the calendar across the entire witnessed history.
        for e in events[:-1]:
            check(ns(e["known"]) <= now, "SESSION")
            exits += int(e["kind"] == "EXIT")
            payment = e["funding"]
            if payment is not None:
                settled[ns(payment["event"])] = Q(payment["realized_rate"])
                due = payment["next"]
        offset = len(events) - 1
    for e, ref in zip(events[offset:], refs[offset:], strict=True):
        check(
            ref["session"] == ctx["selection"]["body"]["session"] and ns(e["known"]) <= now,
            "SESSION",
        )
        snap = capture(authority.receiver, ref)
        for name in ROUTES:
            h.update(bytes.fromhex(snap["hashes"][name]))
        validate(snap, rule, ctx["native"]["body"]["spec"]["contract"], ns(e["known"]))
        d = snap["raw"]
        mark, book, f = (d[k][0] for k in ("mark", "book", "funding"))
        check(
            0 < Q(mark["markPx"]) == Q(e["mark"]) <= Q(rule["max_mark"])
            and int(mark["ts"]) * 10**6 == ns(e["mark_time"]) <= snap["times"]["mark"]
            and int(book["ts"]) * 10**6 == ns(e["book_time"]) <= snap["times"]["book"]
            and ns(e["known"]) - min(ns(e["book_time"]), ns(e["mark_time"])) <= rule["fresh_ns"],
            "MARK",
        )
        if e["kind"] == "END":
            check(
                ns(e["at"]) - min(ns(e["book_time"]), ns(e["mark_time"])) <= rule["fresh_ns"],
                "TERMINAL_AGE",
            )
        for side in ("bids", "asks"):
            levels = [row[:2] for row in book[side]]
            check(
                levels
                and levels == e["book"][side]
                and all(
                    Q(rule["low"]) <= Q(row[0]) <= Q(rule["high"])
                    and Q(row[0]) % Q(snap["spec"]["tick_size"]) == 0
                    and Q(row[1]) > 0
                    for row in levels
                ),
                "BOOK",
            )
        if e["kind"] in ("OPEN", "EXIT"):
            q = abs(Q(e["target"]))
            check(
                q == 0
                or Q(d["instrument"][0]["minSz"]) <= q <= Q(rule["quantity"])
                and q % Q(snap["spec"]["min_qty"]) == 0,
                "QUANTITY",
            )
        exits += int(e["kind"] == "EXIT")
        payment = e["funding"]
        if payment is not None:
            date = ns(due)
            (row,) = [v for v in d["funding-history"] if int(v["fundingTime"]) * 10**6 == date]
            (candle,) = [v for v in d["mark-candles"] if int(v[0]) * 10**6 == date - 60 * 10**9]
            check(
                ns(payment["event"]) == date == int(f["prevFundingTime"]) * 10**6
                and date <= min(snap["times"][k] for k in ("funding-history", "mark-candles"))
                and snap["known_ns"] <= ns(payment["known"]) <= ns(e["known"])
                and Q(row["realizedRate"]) == Q(payment["realized_rate"])
                and abs(Q(row["realizedRate"])) <= Q(rule["max_rate"])
                and candle[-1] == "1"
                and 0 < Q(candle[4]) == Q(payment["preceding_mark"]) <= Q(rule["max_mark"]),
                "SETTLEMENT",
            )
            check(date not in settled and start < date, "DUPLICATE_SETTLEMENT")
            settled[date] = Q(row["realizedRate"])
            due = payment["next"]
        # A revised calendar can introduce a settlement even if the next
        # announced deadline did not change. Check the original history too.
        history = [v for v in d["funding-history"] if int(v["fundingTime"]) * 10**6 > start]
        latest = int(f["prevFundingTime"]) * 10**6
        check(
            (latest == max(settled) if settled else latest <= start)
            and len(history) == len({int(v["fundingTime"]) for v in history})
            and all(
                int(v["fundingTime"]) * 10**6 in settled
                and Q(v["realizedRate"]) == settled[int(v["fundingTime"]) * 10**6]
                for v in history
            ),
            "FUNDING_HISTORY",
        )
        check(
            int(f["fundingTime"]) * 10**6 == ns(due) > ns(e["known"])
            and exits <= rule["max_exits"]
            and len(settled) <= rule["max_settlements"],
            "LIMIT",
        )
    if attest:
        check(events[-1]["kind"] != "END", "TERMINAL")
        return dict(
            prefix=_prefix(events, refs, ctx, rule, authority.receiver), bodies=h.hexdigest()
        )
