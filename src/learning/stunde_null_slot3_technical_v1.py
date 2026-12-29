"""07c. Closed Slot 3 technical observations, no execution or learning authority."""

import os
import time
from decimal import Decimal

from scripts.ops import offline_learning_returns_v1 as returns
from scripts.ops import review_slot3_scope_for_learning_v1 as owner
from scripts.ops.scheduled_test_slots_v1.journal import require
from src.experiments.double_play_comparison_lock_v1 import pin, read, sealed, stamp
from src.learning import stunde_null_slot3_public_v1 as public
from src.learning import stunde_null_v1 as start
from src.learning.stunde_null_attribution_v1 import _offline
from src.ops.slot3_testnet_diagnostics_v1 import archive, reaction
from src.ops.slot3_testnet_diagnostics_v1.sources import digest, number, token

VERSION = "stunde_null_slot3_technical.v1"
LIMITS = dict(
    **returns.LIMITS,
    start_allowed=False,
    learning_export=False,
    training_cases=0,
    validation_cases=0,
    can_mutate_safety=False,
)
ROLES = {**public._ROLES, 3: ("TECHNICAL_REVIEW", "DATA_QUALITY")}
TOPICS = (
    "L10_DECIMAL_CONTACT",
    "L10_OVERSHOOT_AND_RESET",
    "L10_DISTANCE_CHANGE",
    "L10_TO_BOOKING",
    "REVERSAL_TIMING_COVERAGE",
)


def plan(first, later, *, mode, instrument, native, frozen_ns):
    """Predeclare two distinct Slot 3 sessions and one technical comparison."""
    _offline()
    require(
        mode in ("TEST", "LEARNING")
        and stamp(frozen_ns)
        and token(first.sha, 40) == later.sha
        and first.id != later.id
        and all(stamp(r.id) for r in (first, later))
        and isinstance(native, str)
        and native.strip()
        and isinstance(instrument, str)
        and instrument.strip(),
        "C_PLAN",
    )
    views = [
        dict(slot=k, surface=surface, role=role, sessions=[r.session(k) for r in (first, later)])
        for k, (surface, role) in ROLES.items()
    ]
    return sealed(
        dict(
            schema=VERSION,
            mode=mode,
            instrument=instrument,
            native=native,
            revision=first.sha,
            runs=[first.identity(), later.identity()],
            views=views,
            frozen_ns=frozen_ns,
            expectation="RECHECK_EACH_FIRST_TECHNICAL_FINDING",
            **LIMITS,
        )
    )


def _rank(s, study):
    rank = s["rank"]
    require(
        s["canonical"] == study["instrument"]
        and s["identity"]["instrument"] == study["native"]
        and s["selection_mode"] == "RANKED"
        and type(rank) is int
        and 1 <= rank <= public.selection.CAP22_TOP20_LIMIT,
        "C_RANKED_CONTRACT",
    )
    return dict(
        rank=rank,
        top_five=rank <= 5,
        ranking=token(s["ranking_digest"]),
        topology=token(s["topology_digest"]),
        selection=token(s["identity"]["selection_digest"]),
    )


def _delivery(home, revision):
    host = home.parent / "slot3-einzelbetrieb"
    delivery = home / "delivery" / revision
    inbox = delivery / "inbox"
    reports = home / "reports" / revision
    require(
        not host.exists()
        and not host.is_symlink()
        and inbox.resolve() == inbox
        and reports.resolve() == reports
        and all(
            not (d.stat().st_mode & 0o222) and not os.access(d, os.W_OK)
            for d in (delivery, inbox, reports, *inbox.iterdir(), *reports.iterdir())
            if d.is_dir()
        ),
        "C_READER_NOT_ISOLATED",
    )
    rows, totals = owner._read_delivery(home, revision)
    require(owner.review_questions(rows, totals)["status"] == "REVIEW", "C_PENDING")
    return {r["session"]: r for r in rows}, archive.read(delivery / "ready.json")


def _ns(value):
    return int(returns._utc(value).value)


def _ledger(orders, known):
    """Read the actual fills of the confirmed chain. ACK alone is never a fill."""
    trades = set()
    position = Decimal(0)
    require(
        len(orders) >= 2
        and orders[0]["kind"] == "entry"
        and orders[-1]["kind"] == "close"
        and all(o["kind"] == "reversal" for o in orders[1:-1]),
        "C_ORDER_CHAIN",
    )
    for order in orders:
        require(order["confirmed"] is True and pin(order["fill_source"]), "C_BOOKING")
        fills = order["fills"]
        delta = number(order["contracts_delta"])
        sent = _ns(order["socket_boundary_utc"])
        done = order["transport_completed_utc"]
        require(
            sent
            <= _ns(order["reconciliation_utc"])
            <= number(order["booking_observed_unix"]) * 10**9
            <= known
            and (
                (done is None and order["kind"] == "entry")
                or (done is not None and sent <= _ns(done) <= _ns(order["reconciliation_utc"]))
            ),
            "C_TRANSPORT_CLOCK",
        )
        times = [f["ms"] for f in fills]
        require(
            times
            and all(stamp(t) for t in times)
            and times == sorted(times)
            and times[0] == order["first_fill_ms"]
            and times[-1] == order["full_fill_ms"]
            and times[-1] - times[0] == order["exchange_fill_span_ms"]
            and times[-1] * 10**6 <= known,
            "C_FILL_CLOCK",
        )
        total = Decimal(0)
        for f in fills:
            key = token(f["trade_id_digest"])
            require(
                key not in trades and number(f["price"]) > 0 and number(f["contracts"]) > 0,
                "C_FILL",
            )
            trades.add(key)
            total += number(f["contracts"])
        require(
            position == number(order["contracts_before"])
            and total == abs(delta)
            and delta != 0
            and position + delta == number(order["contracts_after"]),
            "C_QUANTITY",
        )
        position += delta
    require(position == 0, "C_CLOSE")


def _clock(mark, order, row):
    if not row:
        return None
    require(
        row["cycle"] == mark["cycle"]
        and row["event_ms"] == mark["event_ms"]
        and row["sequence"] == mark["sequence"]
        and row["envelope"] == mark["envelope"]
        and row["confirmed"] == (order is not None)
        and (not order or row["transport"] == order["transport"]),
        "C_REACTION",
    )
    points = [row[k] for k in ("received", "l10", "n1_ready", "http_call", "booking_readback")]
    for p in points:
        if p is not None:
            require(p == reaction.point(p["process_clock"], p["monotonic_ns"]), "C_POINT")
    continuous = all(points) and len({p["process_clock"] for p in points}) == 1
    require(row["continuous_clock"] is continuous, "C_CONTINUITY")
    if continuous:
        require(
            row["all_stages_observed"] is True
            and order
            and points[-1]
            == reaction.point(
                order["booking_process_clock"], order["booking_observed_monotonic_ns"]
            ),
            "C_READBACK",
        )
        for a, b in zip(points, points[1:]):
            reaction.elapsed_ms(a, b)
    elapsed = reaction.elapsed_ms(points[0], points[-1]) if continuous else None
    require(elapsed == row["receipt_to_booking_ms"], "C_CLOCK")
    return elapsed


def _events(s, audit):
    """Resolve the owner's session-wide references to the individual triggering cycles."""
    orders = {o["cycle"]: o for o in s["execution"]["orders"] if o["kind"] == "reversal"}
    reactions = s["execution"].get("switch_reactions", [])
    clocks = {r["cycle"]: r for r in reactions}
    require(len(clocks) == len(reactions), "C_DUPLICATE_CLOCK")
    previous = None
    rows = []
    snapshot = digest(s)
    for mark in s["market"]["marks"]:
        rec = mark["recorded"]
        side = rec["regime_before"]
        prior = (
            previous["recorded"]["running_reference"]
            if previous
            else mark["reference_before_reset"]
        )
        geom = owner._geometry(side, prior, mark["mark"], mark["volatility"])
        topics = []
        if rec["switched"] != (geom["contact"] != "INSIDE"):
            topics.append(TOPICS[0])
        transition = "HOLD"
        outcome = None
        if rec["switched"]:
            transition = "UNOBSERVED" if previous else "NO_PREDECESSOR"
            if (
                previous
                and mark["generation"] == previous["generation"]
                and mark["sequence"] == previous["sequence"] + 1
            ):
                transition = "CONTIGUOUS"
                margin = number(previous["mark"]) - number(geom["boundary"])
                if side == "bear":
                    margin = -margin
                if margin <= 0:
                    topics.append(TOPICS[2])
                elif geom["contact"] == "BEYOND":
                    topics.append(TOPICS[1])
            order = orders.get(mark["cycle"])
            status = owner._position(mark, order)
            if status != "CONFIRMED":
                topics.append(TOPICS[3])
            elapsed = _clock(mark, order, clocks.pop(mark["cycle"], None))
            if elapsed is None:
                topics.append(TOPICS[4])
            outcome = dict(status=status, receipt_to_booking_ms=elapsed)
            if order:
                expected = mark["assessed"]
                require(
                    expected["client_digest"] == order["client_id_digest"]
                    and number(expected["delta"]) == number(order["contracts_delta"])
                    and mark["event_ms"] <= order["first_fill_ms"],
                    "C_EXPECTATION",
                )
                outcome.update(
                    transport=order["transport"],
                    transport_completed=order["transport_completed_utc"],
                    before=expected["current"],
                    target=expected["target"],
                    after=order["contracts_after"],
                    fills=len(order["fills"]),
                    first_ms=order["first_fill_ms"],
                    full_ms=order["full_fill_ms"],
                    reconciled=order["reconciliation_utc"],
                )
        refs = {topic: digest([snapshot, topic, mark["cycle"]]) for topic in topics}
        require(
            all(ref in audit["technical_references"][topic] for topic, ref in refs.items()),
            "C_TRIGGER",
        )
        rows.append(
            dict(
                cycle=digest(mark["cycle"]),
                sequence=mark["sequence"],
                event_ms=mark["event_ms"],
                generation=mark["generation"],
                transition=transition,
                trigger_refs=refs,
                side=side,
                mark=mark["mark"],
                geometry=geom,
                switched=rec["switched"],
                reset=rec["running_reference"],
                topics=topics,
                booking=outcome,
            )
        )
        previous = mark
    require(
        not clocks
        and sorted({t for r in rows for t in r["topics"]}) == audit["technical_questions"]
        and sum(TOPICS[4] in r["topics"] for r in rows)
        == audit["counts"].get("switches", 0) - audit["counts"]["continuous_clock"],
        "C_ATTRIBUTION",
    )
    return rows


def _one(home, study, session, receipt, rows):
    rev = study["revision"]
    session_id = digest([archive.BRANCH, archive.VERSION, "LANE_3", "TESTNET", session])
    require(session_id in rows, "C_SESSION")
    paths = sorted((home / "delivery" / rev / "inbox" / session_id).glob("*.json"))
    snap = archive.read(paths[-1])
    require(
        snap["identity"]["session"] == session
        and archive.validate(snap, rev) == session_id
        and snap["terminal"] == "CONFIRMED_CLOSED",
        "C_SESSION",
    )
    obs = returns.technical_observation(snap, rev, trusted=receipt["snapshot"])
    require(all(obs[k] == v for k, v in rows[session_id].items()), "C_ORIGINAL")
    known = receipt["known_ns"]
    begin = _ns(snap["started_at_utc"])
    require(
        stamp(known)
        and study["frozen_ns"]
        < begin
        <= obs["first_ms"] * 10**6
        <= obs["last_ms"] * 10**6
        <= _ns(snap["deadline_utc"])
        <= known,
        "C_SESSION_CLOCK",
    )
    _ledger(snap["execution"]["orders"], known)
    return obs, dict(
        begin_ns=begin,
        rank=_rank(snap, study),
        events=_events(snap, obs),
        registration=snap["identity"]["registration_digest"],
        known_ns=known,
        original=receipt["snapshot"],
    )


def compare(home, first, later, study, *, study_pin, receipts, receipts_pin, cutoff_ns):
    """Rebuild the diagnostic from a sealed reader view and independently pinned knowledge times."""
    _offline()
    body = read(study, study_pin)
    require(
        study
        == plan(
            first,
            later,
            mode=body["mode"],
            instrument=body["instrument"],
            native=body["native"],
            frozen_ns=body["frozen_ns"],
        ),
        "C_STUDY",
    )
    evidence = read(receipts, receipts_pin)
    require(
        evidence["study"] == study_pin and stamp(cutoff_ns) and cutoff_ns <= time.time_ns(),
        "C_CUTOFF",
    )
    rev = body["revision"]
    rows, manifest = _delivery(home, rev)
    a, left = _one(home, body, first.session(3), evidence["first"], rows)
    b, right = _one(home, body, later.session(3), evidence["later"], rows)
    require(
        left["registration"] != right["registration"]
        and left["known_ns"] < right["begin_ns"]
        and right["known_ns"] < cutoff_ns
        and manifest["observed"] * 10**9 <= cutoff_ns
        and _delivery(home, rev) == (rows, manifest),
        "C_CHRONOLOGY",
    )
    answer = returns.technical_return(a, b, trusted_first=digest(a), trusted_later=digest(b))
    item = dict(
        kind="technical",
        first=a,
        later=b,
        first_known_ns=left["known_ns"],
        known_ns=right["known_ns"],
    )
    scope = dict(
        study=study_pin, instrument=body["instrument"], native=body["native"], revision=rev
    )
    request = dict(scope=scope, previous=None, cutoff_ns=cutoff_ns, meta={}, observations=[item])
    routes = list(returns._routes(item, scope, right["known_ns"]))
    require(
        routes
        and [r[2] for r in routes] == [x["topic"] + "_" + x["action"] for x in answer["answers"]]
        and all(r[1] == "RISK" for r in routes),
        "C_ROUTES",
    )
    return sealed(
        dict(
            schema=VERSION,
            **LIMITS,
            study=body,
            receipts=receipts_pin,
            first=left,
            later=right,
            answer=answer,
            request=request,
        )
    )


def read_role(report, *, report_pin, slot, root, pointer, pointer_pin):
    """Verify the exact durable RISK tasks. A role sees no other session's account or raw fills."""
    _offline()
    b = read(report, report_pin)
    scope = b["request"]["scope"]
    require(
        type(slot) is int
        and slot in ROLES
        and b["schema"] == VERSION
        and all(b[k] == v for k, v in LIMITS.items())
        and b["study"]["mode"] in ("TEST", "LEARNING")
        and sealed(b["study"])["sha256"] == scope["study"]
        and returns.digest(pointer) == pointer_pin,
        "C_VIEW",
    )
    history = returns.reopen(root, pointer)
    require(history and history == returns._build(root, b["request"], None), "C_RECIPIENT")
    tasks = history["questions"]
    require(
        tasks
        and sorted(t["action"] for t in tasks.values())
        == sorted(x["topic"] + "_" + x["action"] for x in b["answer"]["answers"])
        and all(
            t["recipient"] == "PROTECTION_REVIEW"
            and t["purpose"] == "RISK"
            and all(t[k] == v for k, v in returns.LIMITS.items())
            for t in tasks.values()
        ),
        "C_TASKS",
    )
    (view,) = [v for v in b["study"]["views"] if v["slot"] == slot]
    require((view["surface"], view["role"]) == ROLES[slot], "C_ROLE")
    return sealed(
        dict(
            schema=VERSION,
            **LIMITS,
            consumer=view,
            case=report_pin,
            scope=scope,
            diagnostic=pointer_pin,
            actions=sorted(t["action"] for t in tasks.values()),
        )
    )


def project(raw, report, *, report_pin):
    body = read(report, report_pin)
    keys = ("originals", "events", "roles", "tests", "n1")
    require(
        set(body) == {"schema", "register", "authority", *keys}
        and body["schema"] == VERSION
        and body["register"] == start.REGISTER
        and body["authority"] == "NONE"
        and all(pin(body[k]) for k in keys)
        and len({body[k] for k in keys}) == len(keys),
        "REPORT",
    )
    return {
        k: dict(v, check=report_pin if v["first_case"] == "07c" else None)
        for k, v in start.routes(raw).items()
    }
