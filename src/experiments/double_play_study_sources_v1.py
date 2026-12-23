"""Read-only materialization of pinned Paper GET and funding WebSocket originals, including settlement marks."""

from datetime import datetime, timezone
from decimal import Decimal as D
from fractions import Fraction as Q
from hashlib import sha256
import errno
import json
import os
import stat
import re
from pathlib import Path
from urllib.parse import urlsplit, parse_qs
from src.experiments.double_play_comparison_lock_v1 import digest
from src.experiments import double_play_study_market_v2 as ranked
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


FULL_ROUTES = (*ROUTES, "adv", "trade-candles", "open-interest", "ticker", "index", "usdc-index")


def routes(ref):
    return FULL_ROUTES if ref.get("schema") == ranked.VERSION else ROUTES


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
    """Read the very descriptor checked. Never reuse a previous path or stat result."""
    check(path.is_absolute() and ".." not in path.parts and path.anchor == os.sep, "PATH")
    no_links = getattr(os, "O_NOFOLLOW_ANY", 0)
    if not no_links:
        check(path.resolve(strict=True) == path, "PATH")
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | (no_links or os.O_NOFOLLOW))
    except OSError as exc:
        if exc.errno == errno.ELOOP:
            raise ValueError("ORIGINAL_PATH") from exc
        raise
    try:
        info = os.fstat(fd)
        check(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, "PATH")
        with os.fdopen(fd, "rb", closefd=False) as stream:
            return stream.read()
    finally:
        os.close(fd)


def _utc(text):
    match = re.fullmatch(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.(\d{1,9}))?(?:Z|\+00:00)", text)
    check(match is not None, "UTC")
    time = datetime.fromisoformat(match[1] + "+00:00")
    delta = time - datetime(1970, 1, 1, tzinfo=timezone.utc)
    return (delta.days * 86400 + delta.seconds) * 10**9 + int((match[2] or "").ljust(9, "0"))


def _paths(receiver, session, capture):
    check(
        re.fullmatch(r"scheduled-[1-9][0-9]*-s[25]", session)
        and re.fullmatch("0|[a-f0-9]{32}", capture),
        "CAPTURE",
    )
    root = Path(receiver) / session
    folder = root.with_name(session + "-inputs") if capture == "0" else root / "public" / capture
    return root / "paper-profile.json", folder


def _previous(receiver, session, capture, proof):
    """Only the selected GET of this session may be reopened, never a path from the wire."""
    try:
        check(
            capture != "0" and set(proof) == {"funding_selection", "observed_unix"},
            "FUNDING_SELECTION",
        )
        old = proof["funding_selection"]["selected"]["request_id"].split(":")
        check(
            len(old) == 3 and old[0] == session and old[1] != capture and old[2] == "funding",
            "FUNDING_SCOPE",
        )
        _, folder = _paths(receiver, session, old[1])
        check(not os.path.lexists(folder / "blocked.json"), "FUNDING_BLOCKED")
        return folder, ":".join(old[:2]), raw(folder / "receipts.json")
    except (AttributeError, KeyError, TypeError, ValueError, OSError) as exc:
        raise ValueError("ORIGINAL_FUNDING_REFERENCE") from exc


def reference(receiver, session, capture, *, funding=None):
    """For the independent archive owner. A reference does not grant permission."""
    profile, folder = _paths(receiver, session, capture)
    config = raw(profile)
    ref = dict(
        session=session,
        capture=capture,
        profile=sha256(config).hexdigest(),
        receipts=sha256(raw(folder / "receipts.json")).hexdigest(),
    )
    if "ranked_config" in ranked.decode(config) and session.endswith("-s5"):
        ref.update(schema=ranked.VERSION, observation=ranked.pin(folder, raw))
        if os.path.lexists(folder / "stale-get"):
            ref["rejected"] = sha256(raw(folder / "stale-get" / "receipts.json")).hexdigest()
    if funding is not None:
        _, _, manifest = _previous(receiver, session, capture, funding)
        ref.update(funding=funding, selected_receipts=sha256(manifest).hexdigest())
    return ref


def _funding_get(folder, meta, label, body):
    from src.ops.opening_funding_ws_v1 import FundingPush, restore_receipt
    from src.ops.bounded_peaktrade_system_composition_v1.slot2_paper_funding_v1 import FundingGet

    path = folder / "funding.json"
    fields = dict(meta)
    check(
        fields.pop("file") == str(path)
        and fields["pretrade_decision_id"] == label + ":funding"
        and fields["data_safety_source_kind"] == "real"
        and fields["body_sha256"] == sha256(body).hexdigest(),
        "FUNDING_GET",
    )
    receipt = restore_receipt("funding", fields, body)
    check(not isinstance(receipt, FundingPush), "FUNDING_GET")
    return FundingGet(receipt, body)


def _opening_funding(folder, cfg, slot, records, current, proof):
    """The market callback precedes initial-result.json. Replay the pinned inputs at use time."""
    from src.ops import opening_funding_ws_v1 as stream
    from src.ops.bounded_peaktrade_system_composition_v1 import slot5_paper_funding_v1 as five
    from src.ops.bounded_peaktrade_system_composition_v1 import slot5_paper_opening_v1 as initial

    session = cfg["session_id"]
    now, selected = proof["observed_unix"], proof.get("funding_selection")

    check(proof["current"] == current.reference(), "FUNDING_CURRENT")
    root = folder.parent / session
    if initial.PIN in cfg.get("paper_account_opening", {}):
        policy = initial.load_paper_liquidity_policy_v1(Path(__file__).resolve().parents[2])
        prepared = Path(cfg["paper_account_opening"]["market_dir"])
        check(
            not any(
                os.path.lexists(prepared / name) for name in ("incomplete.json", "blocked.json")
            ),
            "FUNDING_BLOCKED",
        )
        market, expected_proof = initial._replay(root, cfg, slot, policy, now)
        check(proof == expected_proof, "FUNDING_OPENING")
        choice = market.funding_selection
    else:
        check(
            "prepared" not in proof and not isinstance(current.receipt, stream.FundingPush),
            "FUNDING_PIN",
        )
        reader = five.Slot5FundingReader(session, slot)
        reader.prepare_initial(root, cfg)
        mark = stream.restore_receipt(
            "mark",
            {k: v for k, v in records["mark"].items() if k != "file"},
            raw(folder / "mark.json"),
        )
        choice = reader.choose(
            {"funding": current.receipt, "mark": mark}, {"funding": current.body}, now
        )
    check((choice.evidence() if choice else None) == selected, "FUNDING_SELECTION")
    used = choice.selected if choice else current
    check(proof["funding_sha256"] == used.receipt.body_sha256, "FUNDING_HASH")
    return used


def _funding(receiver, profile, folder, records, ref, body, latest):
    """Match the actual market owner's choice. Do not search later polls for substitutes."""
    from src.ops import opening_funding_ws_v1 as stream
    from src.ops.ranked_slot_run_source_v1 import read_recorded_paper_slot_v1
    from src.ops.bounded_peaktrade_system_composition_v1 import slot5_paper_funding_v1 as five

    session, cid = ref["session"], ref["capture"]
    label = session + ":" + cid
    cfg = profile["ranked_config"]
    slot = read_recorded_paper_slot_v1(profile)
    check(
        cfg["session_id"] == session
        and slot.native_id == profile["contract"]["symbol"]
        and cfg["n5_source"]["repository_sha"] == profile["repository_sha"],
        "FUNDING_SCOPE",
    )
    meta = records["funding"]
    opening = cid == "0" and session.endswith("-s5")
    proof = profile.get(five.PROOF) if opening else ref.get("funding")
    if opening:
        check(
            five.PIN in cfg.get("paper_account_opening", {})
            and proof
            and "slot2_initial_funding_v1" not in profile,
            "FUNDING_OPENING",
        )
    if "funding" in ref:
        check(cid != "0" and proof["funding_selection"], "FUNDING_SELECTION")
    now = proof["observed_unix"] if proof else latest / 10**9
    selected = proof.get("funding_selection") if proof else None
    if "schema" in meta:
        fields = dict(meta)
        check(
            fields.pop("file") == str(folder / "funding.json")
            and fields["schema"] == stream.SCHEMA,
            "FUNDING_TRANSPORT",
        )
        push = stream.restore_receipt("funding", fields, body)
        expected = stream.scope(cfg, slot.instrument_type)
        check(not selected and stream.check_paper(push, slot, session) == expected, "FUNDING_SCOPE")
        if not proof:
            now = max(now, push.known)
        push.validate(expected, label, body, now)
        check(now <= push.deadline, "FUNDING_EXPIRED")
        known = max(ns(push.known), _utc(push.acquired_at_utc))
        current = five.funding_reading(push, body)
    else:
        current = _funding_get(folder, meta, label, body)
        known = _utc(meta["acquired_at_utc"])
    used = current
    if opening:
        used = _opening_funding(folder, cfg, slot, records, current, proof)
    elif selected:
        # A non-opening selection always points to an earlier GET of the same session.
        previous, request, manifest = _previous(receiver, session, cid, proof)
        check(sha256(manifest).hexdigest() == ref["selected_receipts"], "FUNDING_PIN")
        prior = ranked.decode(manifest)
        check(not os.path.lexists(previous / "incomplete.json"), "FUNDING_BLOCKED")
        check(prior["mark"]["pretrade_decision_id"] == request + ":mark", "FUNDING_SCOPE")
        used = _funding_get(previous, prior["funding"], request, raw(previous / "funding.json"))
        choice = five.Slot5FundingSelection(session, slot.native_id, current, used)
        choice.validate(slot, now, records["mark"]["pretrade_decision_id"])
        check(choice.evidence() == selected, "FUNDING_SELECTION")
    check(known <= ns(now) and (not proof or latest <= ns(now)), "FUNDING_CLOCK")
    return used, max(known, ns(now) if proof else latest), proof


def _get(folder, name, meta, ref, symbol, data):
    file = folder / (name + ".json")
    payload = raw(file)
    try:
        url = urlsplit(meta["endpoint"])
        args = parse_qs(url.query)
        check(
            meta["body_sha256"] == sha256(payload).hexdigest()
            and meta["auth_header_sent"] is False
            and meta["data_safety_source_kind"] == "real"
            and meta["http_status"] == 200
            and meta["pretrade_decision_id"] == f"{ref['session']}:{ref['capture']}:{name}"
            and meta["file"] == str(file)
            and meta["method"] == "GET"
            and meta["get_performed"] is True
            and meta["historical_reuse"] is False
            and not meta["error_class"]
            and not url.netloc
            and not url.scheme
            and url.path == "/api/v5/" + ROUTES[name]
            and (
                args.get("instId") == [symbol]
                if name != "tiers"
                else args.get("instFamily") == [data["instrument"][0]["instFamily"]]
                and args.get("tdMode") == ["cross"]
            )
            and (name != "mark-candles" or args.get("bar") == ["1m"]),
            "RECEIPT",
        )
        received = _utc(meta["acquired_at_utc"])
        obj = json.loads(payload)
        check(obj["code"] == "0", "RESPONSE")
        return received, obj["data"], payload
    except (KeyError, TypeError, AttributeError, IndexError) as exc:
        raise ValueError(
            "ORIGINAL_FUNDING_GET" if name == "funding" else "ORIGINAL_RECEIPT"
        ) from exc


def capture(receiver, ref):
    return _capture(receiver, ref, {})


def _capture(receiver, ref, assignments):
    session, cid = ref["session"], ref["capture"]
    profile, folder = _paths(receiver, session, cid)
    check(not os.path.lexists(folder / "blocked.json"), "BLOCKED")
    config, manifest = raw(profile), raw(folder / "receipts.json")
    check(
        sha256(config).hexdigest() == ref["profile"]
        and sha256(manifest).hexdigest() == ref["receipts"],
        "PIN",
    )
    check(("funding" in ref) == ("selected_receipts" in ref), "FUNDING_REFERENCE")
    p, m = ranked.decode(config), ranked.decode(manifest)
    full = "ranked_config" in p and session.endswith("-s5")
    check(ref.get("schema") == ranked.VERSION if full else "schema" not in ref, "VERSION")
    check(not os.path.lexists(folder / "incomplete.json"), "INCOMPLETE")
    if full:
        check(
            set(ref)
            == {"session", "capture", "profile", "receipts", "schema", "observation"}
            | ({"funding", "selected_receipts"} if "funding" in ref else set())
            | ({"rejected"} if "rejected" in ref else set()),
            "REFERENCE",
        )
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
    check(isinstance(m, dict) and set(routes(ref)) <= m.keys(), "INCOMPLETE")
    if session.endswith("-s5"):
        check(set(m) == set(routes(ref)), "INCOMPLETE")
    used = None
    data = {}
    times = {}
    hashes = {}
    funding_proof = None
    initial_digest = None
    funding_body = None
    for name in ROUTES:
        meta = m[name]
        check(isinstance(meta, dict), "RECEIPT")
        if name == "funding" and "schema" in meta:
            funding_body = raw(folder / "funding.json")
            continue
        times[name], data[name], body = _get(folder, name, meta, ref, s, data)
        if name == "funding":
            funding_body = body
        hashes[name] = meta["body_sha256"]
    known = max(times.values())
    first = min(times.values())
    opening = cid == "0" and session.endswith("-s5")
    pointer = (p.get("ranked_config") or {}).get("paper_account_opening") or {}
    if (
        "funding" not in data
        or "funding" in ref
        or (
            opening
            and (
                "slot5_initial_funding_v1" in p
                or "slot5_funding_receipts_sha256" in pointer
                or "slot5_prepared_funding_v1" in pointer
            )
        )
    ):
        try:
            used, known, funding_proof = _funding(receiver, p, folder, m, ref, funding_body, known)
            if opening and "prepared" in funding_proof:
                from src.ops.exit_policy_producer_binding_v1.models_v1 import canonical_digest_v1

                initial_digest = canonical_digest_v1(funding_proof)
            data["funding"] = [used.row]
            hashes["funding"] = used.receipt.body_sha256
            times["funding"] = _utc(used.receipt.acquired_at_utc)
            first = min(first, times["funding"])
        except (
            ValueError,
            KeyError,
            TypeError,
            IndexError,
            AttributeError,
            ArithmeticError,
            OSError,
        ) as exc:
            if isinstance(exc, ValueError) and str(exc).startswith("ORIGINAL_"):
                raise
            raise ValueError(
                "ORIGINAL_FUNDING_" + ("WS" if "schema" in m["funding"] else "GET")
            ) from exc
    extra = {}
    if full:
        try:
            extra = ranked.replay(
                receiver,
                folder,
                ref,
                p,
                m,
                used,
                funding_proof,
                known,
                times,
                data,
                hashes,
                assignments=assignments,
            )
            first = min(first, min(times.values()))
            known = max(known, max(times.values()), ns(extra["observed"]))
        except (
            ValueError,
            TypeError,
            KeyError,
            AttributeError,
            ArithmeticError,
            IndexError,
        ) as exc:
            if isinstance(exc, ValueError) and str(exc).startswith("ORIGINAL_"):
                raise
            raise ValueError("ORIGINAL_MARKET") from exc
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
        hashes=hashes,
        funding_selection=funding_proof.get("funding_selection") if funding_proof else None,
        funding_observed=funding_proof["observed_unix"] if funding_proof else None,
        initial_digest=initial_digest,
        spec=a,
        fee=p["fee_rate"],
        fee_model=p["fee_model"],
        revision=p["repository_sha"],
        first_ns=first,
        known_ns=known,
        times=times,
        raw=data,
        **extra,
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
    config = raw(root / session / "paper-profile.json")
    profile = sha256(config).hexdigest()
    full = session.endswith("-s5") and "ranked_config" in ranked.decode(config)
    check(
        all((r.get("schema") == ranked.VERSION if full else "schema" not in r) for r in refs),
        "VERSION",
    )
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
        special = ref["capture"] == "0" or "funding" in ref or "rejected" in ref
        if not special and "schema" in ref:
            check(
                not os.path.lexists(folder / "incomplete.json")
                and not os.path.lexists(folder / "stale-get"),
                "INCOMPLETE",
            )
            # A witnessed ordinary GET/WS prefix can reuse interpretation.
            # Rollover, earlier funding or a rejected auxiliary attempt cannot.
            if ref["observation"] is not None:
                saved = raw(folder / "observation.json")
                check(sha256(saved).hexdigest() == ref["observation"], "OBSERVATION")
                special = ranked.decode(saved)["previous"] is not None
            else:
                special = True
        if special:
            # Hash the effective body, but also reopen both inputs of any selection.
            snapshot = capture(root, ref)
            for name in routes(ref):
                hashes.extend(bytes.fromhex(snapshot["hashes"][name]))
            continue
        check(not os.path.lexists(folder / "blocked.json"), "BLOCKED")
        fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            check(_file_hash(fd, "receipts").hex() == ref["receipts"], "PIN")
            for name in routes(ref):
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
    assignments = {}
    for e, ref in zip(events[offset:], refs[offset:], strict=True):
        check(
            ref["session"] == ctx["selection"]["body"]["session"] and ns(e["known"]) <= now,
            "SESSION",
        )
        # Final validation still parses every receipt and rebuilds every market.
        snap = (
            _capture(authority.receiver, ref, assignments)
            if ref.get("schema") == ranked.VERSION and events[-1]["kind"] == "END"
            else capture(authority.receiver, ref)
        )
        for name in routes(ref):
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
