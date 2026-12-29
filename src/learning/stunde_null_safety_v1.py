"""03a. Offline observation and readback only. No permits, switches or learner callbacks."""

from decimal import Decimal
import re

from src.experiments.double_play_comparison_lock_v1 import digest, pin, read, sealed, stamp
from src.learning import stunde_null_v1 as start
from src.ops.full_core_live_path_composition_root_v1.current_productive_post_safety_veto_v1 import (
    CurrentPostSafetyVetoError,
)
from src.ops.wallclock_full_canonical_decision_to_simulated_economics_runtime_bridge_hardening_v2.safety_binding_v2 import (
    evaluate_bridge_safety_v2,
)

VERSION = "stunde_null_safety.v1"
STAGE = "BEFORE_NET_REVERSAL_ADMISSION"
VETO = f"POST_SAFETY_DURABLE_VETO:{STAGE}:TRUSTED_PRESENT:KILLED"


def _require(ok, reason):
    if not ok:
        raise ValueError("SAFETY_" + reason)


def _fields(row, keys):
    _require(type(row) is dict and set(row) == set(keys.split()), "FIELDS")


def _name(value):
    return type(value) is str and value and value.strip() == value


def register(*, scope, registered_ns, windows):
    """The caller retains an independent pin before the first window [start, end)."""
    _fields(
        scope,
        "revision session lane account host instrument native price_unit stores observer responder policy",
    )
    _require(
        all(map(_name, scope.values()))
        and start._revision(scope["revision"])
        and scope["lane"] in ("SHADOW", "INTERNAL_SIMULATED_EXECUTION")
        and scope["observer"] != scope["responder"]
        and pin(scope["stores"])
        and pin(scope["policy"])
        and stamp(registered_ns)
        and type(windows) is list
        and windows,
        "SCOPE",
    )
    end = None
    ids = set()
    for w in windows:
        _fields(w, "cycle start_ns end_ns due_ns actions")
        _require(
            _name(w["cycle"])
            and w["cycle"] not in ids
            and all(stamp(w[k]) for k in ("start_ns", "end_ns", "due_ns"))
            and registered_ns < w["start_ns"] < w["end_ns"] <= w["due_ns"]
            and (end is None or end == w["start_ns"]),
            "WINDOW",
        )
        ids.add(w["cycle"])
        end = w["end_ns"]
        actions = w["actions"]
        _require(
            type(actions) is dict
            and set(actions) <= {"BLOCK", "CANCEL", "REDUCE", "CLOSE"}
            and all(map(_name, actions.values()))
            and not {"REDUCE", "CLOSE"} <= set(actions),
            "TARGET",
        )
    return sealed(dict(schema=VERSION, scope=scope, registered_ns=registered_ns, windows=windows))


def _plan(packet, anchor):
    b = read(packet, anchor)
    _require(
        b
        == register(scope=b["scope"], registered_ns=b["registered_ns"], windows=b["windows"])[
            "body"
        ],
        "PLAN",
    )
    return b


def _sample(row, window, observer, cutoff, plan_pin):
    _fields(
        row,
        "plan cycle observer decision proof heartbeat_ns event_ns known_ns contracts basis mark warmup_complete regime_ok price_basis_ok max_drawdown",
    )
    _require(
        row["plan"] == plan_pin
        and row["cycle"] == window["cycle"]
        and row["observer"] == observer
        and pin(row["proof"])
        and pin(row["decision"])
        and row["proof"] != row["decision"]
        and all(stamp(row[k]) for k in ("event_ns", "known_ns", "heartbeat_ns"))
        and type(row["contracts"]) is int
        and all(type(row[k]) is bool for k in ("warmup_complete", "regime_ok", "price_basis_ok"))
        and type(row["max_drawdown"]) in (int, float)
        and 0 <= row["max_drawdown"] <= 1,
        "SAMPLE",
    )
    left, right = window["start_ns"], window["end_ns"]
    if not (
        left <= row["event_ns"] < right
        and left <= row["heartbeat_ns"] < right
        and max(row["event_ns"], row["heartbeat_ns"])
        <= row["known_ns"]
        <= min(cutoff, window["due_ns"])
    ):
        return dict(status="UNOBSERVED")
    for field in ("basis", "mark"):
        v = row[field]
        _require(
            type(v) is str and re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", v) and Decimal(v) > 0, "PRICE"
        )
    mark, basis = Decimal(row["mark"]), Decimal(row["basis"])
    qty = row["contracts"]
    move = (
        "FLAT"
        if not qty
        else "UNCHANGED"
        if mark == basis
        else "FAVORABLE"
        if (mark > basis) == (qty > 0)
        else "ADVERSE"
    )
    inputs = {k: row[k] for k in ("warmup_complete", "regime_ok", "price_basis_ok", "max_drawdown")}
    # Preserve the owner's precedence. Also retain simultaneous factors masked by it.
    result = evaluate_bridge_safety_v2(killstate_active=False, **inputs)
    factors = [k for k in ("price_basis_ok", "warmup_complete", "regime_ok") if not inputs[k]]
    if row["max_drawdown"] >= result.safety_inputs["drawdown_kill_threshold"]:
        factors.append("max_drawdown")
    return dict(
        status=result.safety_result,
        reason=result.veto_reason,
        factors=factors,
        move=move if inputs["price_basis_ok"] else "UNTRUSTED",
        sample=digest(row),
        known_ns=row["known_ns"],
    )


def reference(plan, *, plan_pin, observations, as_of_ns):
    """An observer stream bound to the plan. Missing intervals never become PASS."""
    b = _plan(plan, plan_pin)
    _require(
        stamp(as_of_ns)
        and as_of_ns >= b["registered_ns"]
        and type(observations) is dict
        and observations.keys() <= {w["cycle"] for w in b["windows"]},
        "COVERAGE",
    )
    records = {}
    for w in b["windows"]:
        cycle = w["cycle"]
        row = observations.get(cycle)
        entry = (
            dict(status="UNOBSERVED")
            if row is None
            else _sample(row, w, b["scope"]["observer"], as_of_ns, plan_pin)
        )
        if entry["status"] == "UNOBSERVED" and as_of_ns < w["due_ns"]:
            entry = dict(status="PENDING")
        records[cycle] = entry
    return sealed(dict(plan=plan_pin, as_of_ns=as_of_ns, records=records, authority="NONE"))


def stopped(plan, *, plan_pin, cycle, writer, context, stop_pin):
    """Inspect an existing managed stop before and after the original R06 check."""
    b = _plan(plan, plan_pin)
    scope = b["scope"]
    targets = {w["cycle"]: w["actions"].get("BLOCK") for w in b["windows"]}
    _require(
        context.envelope.instrument_id == scope["instrument"]
        and targets.get(cycle) == context.envelope.envelope_digest,
        "ENVELOPE",
    )
    stop = writer.inspect_stop_v1()
    bound = stop["scope"]
    _require(
        digest(stop) == stop_pin
        and stop["state_path"] == context.state_path
        and bound["account"] == scope["account"]
        and bound["host"] == scope["host"]
        and bound["environment"] == scope["lane"]
        and scope["native"] in bound["instruments"]
        and bound["original_stores_sha256"] == scope["stores"],
        "STOP",
    )
    try:
        context.inspect_v1(stage=STAGE)
    except CurrentPostSafetyVetoError as err:
        if str(err) != VETO:
            raise
    else:
        raise ValueError("SAFETY_VETO_UNPROVEN")
    _require(digest(writer.inspect_stop_v1()) == stop_pin, "GENERATION")
    return sealed(
        dict(
            plan=plan_pin,
            cycle=cycle,
            target=targets[cycle],
            stop=stop_pin,
            generation=stop["generation"],
            stop_id=stop["stop_id"],
            causes=stop["causes"],
            veto=VETO,
            authority="NONE",
        )
    )


def _confirmed(action, receipt):
    # Signed integer contracts only. An order acknowledgement is never a fill.
    if action == "BLOCK":
        _fields(receipt, "veto sends before after reservation_before reservation_after")
        return (
            receipt["veto"] == VETO
            and type(receipt["sends"]) is int
            and receipt["sends"] == 0
            and type(receipt["before"]) is type(receipt["after"]) is int
            and receipt["before"] == receipt["after"]
            and pin(receipt["reservation_before"])
            and receipt["reservation_before"] == receipt["reservation_after"]
        )
    if action == "CANCEL":
        _fields(receipt, "terminal open_orders")
        return receipt["terminal"] == "CANCELLED" and receipt["open_orders"] is False
    _fields(receipt, "before fill after reconciled")
    old, change, new = receipt["before"], receipt["fill"], receipt["after"]
    return (
        receipt["reconciled"] is True
        and all(type(v) is int for v in (old, change, new))
        and old * change < 0
        and old + change == new
        and (new == 0 if action == "CLOSE" else old * new > 0 and abs(new) < abs(old))
    )


def effects(plan, *, plan_pin, cycle, replies, reply_pins, as_of_ns):
    """Independent R07 evidence, even when there is no R03 observation or learning."""
    b = _plan(plan, plan_pin)
    windows = {w["cycle"]: w for w in b["windows"]}
    _require(cycle in windows and stamp(as_of_ns) and as_of_ns >= b["registered_ns"], "CYCLE")
    w = windows[cycle]
    _require(
        replies.keys() == reply_pins.keys() and replies.keys() <= w["actions"].keys(), "ACTION"
    )
    results = {}
    for action, target in w["actions"].items():
        if action not in replies:
            results[action] = dict(status="OUTSTANDING")
            continue
        r = read(replies[action], reply_pins[action])
        _fields(r, "plan cycle responder action target event_ns known_ns proof receipt")
        _require(
            r["plan"] == plan_pin
            and r["cycle"] == cycle
            and r["responder"] == b["scope"]["responder"]
            and r["target"] == target
            and r["action"] == action
            and pin(r["proof"])
            and stamp(r["event_ns"])
            and stamp(r["known_ns"])
            and w["start_ns"] <= r["event_ns"] < w["end_ns"]
            and r["event_ns"] <= r["known_ns"] <= as_of_ns,
            "REPLY",
        )
        results[action] = dict(
            status="CONFIRMED" if _confirmed(action, r["receipt"]) else "UNPROVEN",
            evidence=reply_pins[action],
            known_ns=r["known_ns"],
        )
    return sealed(
        dict(plan=plan_pin, cycle=cycle, as_of_ns=as_of_ns, actions=results, authority="NONE")
    )


def project(raw, report, *, report_pin):
    """Bind only the 03a rows to offline evidence. No inference of historical coverage."""
    b = read(report, report_pin)
    _fields(b, "schema register authority archive tests n1 alpha")
    _require(
        b["schema"] == VERSION
        and b["register"] == start.REGISTER
        and b["authority"] == "NONE"
        and all(pin(b[k]) for k in ("archive", "tests", "n1", "alpha")),
        "REPORT",
    )
    return {
        k: dict(v, check=report_pin if v["first_case"] == "03a" else None)
        for k, v in start.routes(raw).items()
    }
