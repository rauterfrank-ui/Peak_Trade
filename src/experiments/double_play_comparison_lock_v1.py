"""Step 24. A pure, pinned comparison loader. No scheduler, selection or account API."""

from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
import re
from time import time_ns

from src.experiments.double_play_challenger_v1 import ROLES, digest
from src.experiments import double_play_reopening_v1 as owner

VERSION = "double_play_comparison_lock.v1"
SLOTS = {
    1: ("SHADOW", "DEVELOPMENT"),
    4: ("SHADOW", "INDEPENDENT"),
    2: ("PAPER", "DEVELOPMENT"),
    5: ("PAPER", "INDEPENDENT"),
}


def require(ok, reason):
    if not ok:
        raise ValueError("COMPARISON_LOCK_" + reason)


def pin(x):
    return isinstance(x, str) and re.fullmatch("[a-f0-9]{64}", x)


def stamp(x):
    return type(x) is int and x > 0


def encode(data):
    return json.dumps(data, sort_keys=True, allow_nan=False, separators=(",", ":")).encode()


def sealed(body):
    return dict(body=body, sha256=digest(body))


def read(packet, anchor):
    body = json.loads(encode(packet["body"]))
    require(digest(body) == packet["sha256"] == anchor, "SEAL")
    return body


def policy_bytes(role):
    require(role in ROLES, "ROLE")
    return encode(dict(immediate_reopen=owner._BASE if role == "baseline" else owner._CANDIDATE))


def engine():
    return sha256(Path(owner.__file__).read_bytes()).hexdigest()


def validate_pair(pair):
    require(
        set(pair) == {"source17", "question", "revision", "engine", "arms", "compatibility"}
        and all(pin(pair[k]) for k in ("source17", "question", "engine"))
        and re.fullmatch("[0-9a-f]{40}", pair["revision"])
        and set(pair["arms"]) == set(ROLES),
        "PAIR",
    )
    for role, arm in pair["arms"].items():
        require(
            set(arm) == {"experiment", "parameters", "sha256"}
            and pin(arm["experiment"])
            and pin(arm["parameters"])
            and arm["sha256"] == sha256(policy_bytes(role)).hexdigest(),
            "ARM",
        )
    require(
        pair["arms"]["baseline"]["experiment"] != pair["arms"]["candidate"]["experiment"], "SAME"
    )
    c = pair["compatibility"]
    require(
        set(c)
        == {"instrument", "spec", "profile", "costs", "currency", "horizon_seconds", "version"}
        and all(pin(c[k]) for k in ("spec", "profile", "costs", "version"))
        and isinstance(c["instrument"], str)
        and c["instrument"].strip()
        and c["currency"] in ("USD", "USDT")
        and stamp(c["horizon_seconds"]),
        "COMPATIBILITY",
    )


def issue(pair, registration, *, trusted_pair, trusted_registration, previous=None):
    """External pins are supplied by the independent reviewer, never taken from an arm."""
    pair = json.loads(encode(pair))
    require(digest(pair) == trusted_pair, "SOURCE")
    validate_pair(pair)
    r = read(registration, trusted_registration)
    now = time_ns()
    require(
        set(r)
        == {
            "scope",
            "pair",
            "plan",
            "group",
            "slot",
            "mode",
            "role",
            "cutoff_ns",
            "completed_ns",
            "registered_ns",
            "expires_ns",
            "baseline",
            "predecessor",
            "approval",
            "data",
        }
        and r["scope"] == "ISOLATED_COMPARISON"
        and r["pair"] == trusted_pair
        and all(pin(r[k]) for k in ("plan", "approval", "data"))
        and r["baseline"] == digest(pair["arms"]["baseline"])
        and pair["engine"] == engine(),
        "REGISTRATION",
    )
    require(type(r["slot"]) is int and SLOTS.get(r["slot"]) == (r["mode"], r["role"]), "ROLE")
    require(
        isinstance(r["group"], list) and r["group"] == [pair["compatibility"]["instrument"]],
        "GROUP",
    )
    require(
        all(stamp(r[k]) for k in ("cutoff_ns", "completed_ns", "registered_ns", "expires_ns"))
        and r["cutoff_ns"] <= r["completed_ns"] <= r["registered_ns"] < now < r["expires_ns"],
        "TIME",
    )
    if previous is None:
        require(r["predecessor"] is None, "MISSING_PARENT")
    else:
        old = read(previous, r["predecessor"])
        before = old["registration"]
        require(
            old["version"] == VERSION
            and before["baseline"] == r["baseline"]
            and old["pair"]["question"] == pair["question"]
            and before["plan"] != r["plan"]
            and before["data"] != r["data"]
            and old["sealed_ns"] < r["cutoff_ns"]
            and before["expires_ns"] <= r["cutoff_ns"],
            "REVISION",
        )
    return sealed(
        dict(
            version=VERSION,
            pair=pair,
            registration=r,
            sealed_ns=now,
            registration_id=trusted_registration,
            authority="NONE",
            productive_apply_authorized=False,
        )
    )


def bind(order, selection, *, trusted_order, trusted_selection):
    """The normal selector supplies a receipt after run creation. No fallback or reranking."""
    o = read(order, trusted_order)
    s = read(selection, trusted_selection)
    r = o["registration"]
    pair = o["pair"]
    validate_pair(pair)
    require(
        o["version"] == VERSION
        and o["authority"] == "NONE"
        and o["productive_apply_authorized"] is False
        and digest(r) == o["registration_id"]
        and r["pair"] == digest(pair),
        "ORDER",
    )
    require(
        set(s)
        == {
            "order",
            "session",
            "created_ns",
            "selected_ns",
            "slot",
            "role",
            "mode",
            "selector",
            "rotation",
            "compatibility",
            "data",
            "start_ns",
        }
        and s["order"] == trusted_order
        and all(pin(s[k]) for k in ("selector", "rotation", "data"))
        and isinstance(s["session"], str)
        and s["session"].strip()
        and all(stamp(s[k]) for k in ("created_ns", "selected_ns", "start_ns")),
        "RECEIPT",
    )
    require(
        o["sealed_ns"] < s["created_ns"] <= s["selected_ns"] <= s["start_ns"] <= time_ns(), "LATE"
    )
    reasons = [k for k in ("slot", "mode", "role", "data") if digest(s[k]) != digest(r[k])]
    if s["start_ns"] >= r["expires_ns"] or time_ns() >= r["expires_ns"]:
        reasons.append("expired")
    if set(pair["compatibility"]) != set(s["compatibility"]):
        reasons.append("schema")
    reasons.extend(
        k
        for k, v in pair["compatibility"].items()
        if digest(s["compatibility"].get(k)) != digest(v)
    )
    if engine() != pair["engine"]:
        reasons.append("engine")
    return sealed(
        dict(
            order=trusted_order,
            selection=trusted_selection,
            session=s["session"],
            start_ns=s["start_ns"],
            rotation=s["rotation"],
            selector=s["selector"],
            status="WAIT" if reasons else "BOUND",
            reasons=reasons,
            authority="NONE",
        )
    )


def load_pair(order, binding, artifacts, *, trusted_order, trusted_binding):
    """Load both data-only policies before returning either. No executable input."""
    o = read(order, trusted_order)
    b = read(binding, trusted_binding)
    r = o["registration"]
    pair = o["pair"]
    validate_pair(pair)
    now = time_ns()
    require(
        b["order"] == trusted_order
        and b["status"] == "BOUND"
        and not b["reasons"]
        and o["sealed_ns"] < b["start_ns"] <= now < r["expires_ns"]
        and o["version"] == VERSION
        and engine() == pair["engine"]
        and set(artifacts) == set(ROLES),
        "LOAD",
    )
    views = {}
    for role in ROLES:
        raw = artifacts[role]
        arm = pair["arms"][role]
        require(
            type(raw) is bytes
            and sha256(raw).hexdigest() == arm["sha256"]
            and raw == policy_bytes(role),
            "BYTES",
        )
        views[role] = encode(dict(policy=json.loads(raw), experiment=arm["experiment"]))
    receipt = sealed(
        dict(
            order=trusted_order,
            binding=trusted_binding,
            session=b["session"],
            loaded_ns=now,
            candidate=pair["arms"]["candidate"]["experiment"],
            expires_ns=r["expires_ns"],
            compatibility=pair["compatibility"],
            engine=pair["engine"],
            loaded={k: sha256(v).hexdigest() for k, v in views.items()},
            selection=b["selection"],
            authority="NONE",
        )
    )
    return views, receipt


def decide(view, receipt, role, case, forecast, *, trusted_receipt, trusted_input):
    """Only frozen pre-fill inputs and the arm's own estimate enter the choice owner."""
    loaded = read(receipt, trusted_receipt)
    require(
        role in ROLES
        and type(view) is bytes
        and sha256(view).hexdigest() == loaded["loaded"][role]
        and loaded["engine"] == engine()
        and encode(json.loads(view)["policy"]) == policy_bytes(role),
        "VIEW",
    )
    c = loaded["compatibility"]
    packet = case["packet"]
    require(
        digest(dict(case=case, forecast=forecast, receipt=trusted_receipt)) == trusted_input
        and set(case) == {"status", "divergence", "packet", "fill_cutoff"}
        and set(packet)
        == {"session", "instrument", "observed", "currency", "funding_deadline", "decision"}
        and packet["session"] == loaded["session"]
        and packet["currency"] == c["currency"]
        and packet["instrument"] == c["instrument"]
        and isinstance(packet["decision"], str)
        and packet["decision"]
        and all(
            type(t) in (float, int) and Decimal(str(t)).is_finite()
            for t in (packet["observed"], packet["funding_deadline"], case["fill_cutoff"])
        )
        and loaded["loaded_ns"] <= Decimal(str(packet["observed"])) * 10**9
        and Decimal(str(case["fill_cutoff"])) * 10**9 < loaded["expires_ns"],
        "INPUT",
    )
    require(role == "candidate" or forecast is None, "SEPARATION")
    if forecast is not None:
        require(
            set(forecast)
            == {
                "packet",
                "training_known_at",
                "frozen_at",
                "currency",
                "expected_net_quote",
                "horizon_seconds",
                "candidate",
            }
            and forecast["candidate"] == loaded["candidate"]
            and type(forecast["horizon_seconds"]) is int
            and forecast["horizon_seconds"] == c["horizon_seconds"],
            "FORECAST",
        )
        forecast = {k: v for k, v in forecast.items() if k not in ("horizon_seconds", "candidate")}
    return owner.compare_choice(case, forecast=forecast if role == "candidate" else None)[role]


def compare_event(views, receipt, case, forecast, *, trusted_receipt, trusted_event):
    """Observe a common pre-fill event once, without returning the other arm's inputs."""
    event = json.loads(encode(dict(case=case, forecast=forecast, receipt=trusted_receipt)))
    require(digest(event) == trusted_event and set(views) == set(ROLES), "EVENT")
    snapshot = event["case"]
    choices = {}
    for role in ROLES:
        estimate = event["forecast"] if role == "candidate" else None
        payload = dict(case=snapshot, forecast=estimate, receipt=trusted_receipt)
        choices[role] = decide(
            views[role],
            receipt,
            role,
            snapshot,
            estimate,
            trusted_receipt=trusted_receipt,
            trusted_input=digest(payload),
        )
    return sealed(
        dict(
            receipt=trusted_receipt,
            packet=owner.digest(snapshot["packet"]),
            event=trusted_event,
            choices=choices,
            authority="NONE",
            productive_apply_authorized=False,
        )
    )
