"""Recompute the signed, non-executing Paper comparison from pre-fill originals."""

from decimal import Context, Decimal as D, localcontext
from fractions import Fraction as Q
from hashlib import sha256
from functools import lru_cache
from pathlib import Path
from math import ceil
from threading import TIMEOUT_MAX

from . import double_play_comparison_lock_v1 as lock
from . import double_play_preregistration_v1 as registration
from . import double_play_study_market_v2 as market
from . import double_play_study_provenance_v3 as provenance
from . import double_play_study_sources_v1 as sources
from . import double_play_training_evidence_v1 as training
from .double_play_comparison_lock_v1 import digest, encode, pin, read, sealed, stamp
from .double_play_shadow_signal_v1 import ns

VERSION = provenance.PAPER_VERSION
METHOD = "SLOT2_FROZEN_MEAN_TURN_MINUS_CLOSE_FRACTIONS_V1"
NS = 10**9


def check(ok, reason):
    if not ok:
        raise ValueError("PAPER5_STUDY_" + reason)


def active(p):
    return isinstance(p.get("originals"), dict) and p["originals"].get("schema") == VERSION


def transport_ns(timeout):
    check(type(timeout) in (int, float) and 0 < timeout <= TIMEOUT_MAX, "FINISH_BUDGET")
    return ceil(Q(str(timeout)) * NS)


def finish_reserve(program, slot, timeout):
    """Leave room for the entire V4 END exchange without extending either deadline."""
    policy = program.get("originals", {})
    reserve = policy.get("finish_ns", 0)
    if active(program) and (slot == 5 or "timing" in policy):
        check(stamp(reserve), "FINISH_BUDGET")
        return max(reserve, transport_ns(timeout))
    return reserve


def _unix(t):
    """Refuse a precision loss at the legacy Paper seconds boundary."""
    value = t / NS
    check(ns(value) == t, "CLOCK_PRECISION")
    return value


def prepare(program, episodes, spec, prior, *, delay_ms):
    """Mandate boundary. No method search, no independent outcomes and no mutable weights."""
    dev = read(program["development"], program["development"]["sha256"])
    contract = dev["spec"]["contract"]
    window = program["train"]
    cutoff = dev["spec"]["trained_ns"]
    prior_body = read(prior, dev["completed"]["2"]["result"])
    check(
        prior_body["slot"] == 2
        and prior_body["status"] == "PAIRED"
        and prior_body["session"] == "scheduled-" + str(dev["completed"]["2"]["run"]) + "-s2"
        and prior_body["pair"] == digest(dev["spec"]["pair"])
        and prior_body["shadow"] == dev["completed"]["1"]["result"]
        and prior_body["training_allowed"] is False
        and prior_body["authority"] == "NONE"
        and prior_body["productive_apply_authorized"] is False,
        "DEVELOPMENT",
    )
    check(
        stamp(delay_ms)
        and stamp(cutoff)
        and window["start_ns"] < cutoff <= window["end_ns"]
        and window["end_ns"] + program["request"]["embargo_ns"]
        < dev["spec"]["windows"]["1"]["start_ns"],
        "TRAIN_CUTOFF",
    )
    model = training.prepare(episodes, contract, spec, cutoff)
    body = model["body"]
    horizon = body["horizon"]
    check(
        horizon == dev["spec"]["pair"]["compatibility"]["horizon_seconds"]
        and not set(body["runs"]).intersection(str(x["run"]) for x in dev["completed"].values())
        and set(body["groups"]) <= set(window["groups"]),
        "TRAIN_SCOPE",
    )
    streams = {}
    seen = set()
    for episode in episodes:
        packets = episode["packets"]
        for label in episode["targets"]:
            check(
                max(ns(label["fill"]), ns(label.get("known_at", label["fill"]))) < cutoff,
                "TRAIN_CUTOFF",
            )
        for packet in packets:
            key = (packet["session"], packet["decision"])
            check(
                key not in seen
                and min(ns(packet[k]) for k in ("book_time", "trigger", "observed"))
                >= window["start_ns"],
                "TRAIN_SOURCE",
            )
            seen.add(key)
        replay = training.replay.replay(packets, episode["sources"], episode["targets"], horizon)
        for side, head in replay["heads"].items():
            for sample in replay["versions"][head]["body"]["samples"]:
                check(
                    ns(sample["known"]) < cutoff and D(sample["net_fraction"]).is_finite(),
                    "TRAIN_CUTOFF",
                )
                streams.setdefault(side, []).append(sample)
    check(streams and set(streams) == set(body["versions"]), "TRAIN_SIDE")
    return sealed(
        dict(
            schema=METHOD,
            contract=digest(contract),
            unit=spec["contract_size"],
            instrument=contract["instrument"],
            currency=contract["currency"],
            horizon=horizon,
            cutoff_ns=cutoff,
            window=digest(window),
            model=model["sha256"],
            episodes=episodes,
            spec=spec,
            prior=prior,
            delay_ms=delay_ms,
            streams=streams,
            revision=dev["spec"]["pair"]["revision"],
            regimes=program["request"]["regimes"],
            authority="NONE",
        )
    )


def policy(p):
    packet = p["originals"]["paper"]
    return read(packet, packet["sha256"])


def validate(p, rule):
    b = policy(p)
    check(len(encode(p["originals"]["paper"])) <= p["originals"]["packet_bytes"], "MODEL_SIZE")
    expected = prepare(p, b["episodes"], b["spec"], b["prior"], delay_ms=b["delay_ms"])
    check(
        encode(expected) == encode(p["originals"]["paper"])
        and b["delay_ms"] * 10**6 <= rule["fresh_ns"]
        and rule["contract"] == b["contract"] == p["request"]["contract"]
        and b["revision"] == rule["revision"]
        and b["instrument"] == p["request"]["instrument"]
        and b["currency"] == p["request"]["currency"],
        "MODEL",
    )
    return b


def authorization(p, order, regime, *, actions):
    """Assessor's prospective role-specific action limits. Never a trading permission."""
    return dict(
        paper=p["originals"]["paper"]["sha256"],
        rule=p["rule"],
        order=order["sha256"],
        risk=p["request"]["risk_policy"],
        regime=regime,
        actions=actions,
        authority="NONE",
    )


def mandate(p, basis):
    check(
        isinstance(basis.get("protection"), dict)
        and isinstance(basis["protection"].get("actions"), dict),
        "PROTECTION_SOURCE",
    )
    auth = basis["protection"]
    actions = auth["actions"]
    check(
        set(actions) == set(lock.ROLES)
        and all(
            type(row) is list
            and len(set(row)) == len(row)
            and set(row) <= {"OPEN", "HOLD", "CLOSE", "TURN"}
            for row in actions.values()
        )
        and basis["regime"] in p["request"]["regimes"]
        and encode(auth)
        == encode(authorization(p, basis["order"], basis["regime"], actions=actions)),
        "PROTECTION_SOURCE",
    )
    return auth


def _publish(path, data):
    from .double_play_study_peer_v1 import publish_bytes

    publish_bytes(path, data)


def _load_path(root, study):
    check(pin(study), "STUDY")
    return root.parent / ("study-load-" + digest([study, root.name]) + ".json")


def load(d, p, task, ctx, *, create=False):
    """Load both actual policy views before the first observation. First bytes win."""
    basis = provenance.fetch(d, p, task, "basis")
    mandate(p, basis)
    order = basis["order"]
    selection = ctx["selection"]
    root = d.receiver / selection["body"]["session"]
    file = _load_path(root, digest(p))
    if create and not file.exists():
        binding = lock.bind(
            order, selection, trusted_order=order["sha256"], trusted_selection=selection["sha256"]
        )
        _, loaded = lock.load_pair(
            order,
            binding,
            {k: lock.policy_bytes(k) for k in lock.ROLES},
            trusted_order=order["sha256"],
            trusted_binding=binding["sha256"],
        )
        packet = dict(
            binding=binding,
            load=loaded,
            paper=p["originals"]["paper"]["sha256"],
            basis=digest(basis),
        )
        check(len(encode(packet)) <= p["originals"]["packet_bytes"], "LOAD_SIZE")
        _publish(file, encode(packet))
    return _loaded(root, p, selection, basis, registration.time_ns())


def _loaded(root, p, selection, basis, before):
    data = market.decode(
        provenance.bounded(_load_path(root, digest(p)), p["originals"]["packet_bytes"])
    )
    order = basis["order"]
    sel = read(selection, selection["sha256"])
    o = read(order, sel["order"])
    receipt = data["load"]
    b = read(receipt, receipt["sha256"])
    binding = sealed(
        dict(
            order=order["sha256"],
            selection=selection["sha256"],
            session=sel["session"],
            start_ns=sel["start_ns"],
            rotation=sel["rotation"],
            selector=sel["selector"],
            status="BOUND",
            reasons=[],
            authority="NONE",
        )
    )
    pair = o["pair"]
    lock.validate_pair(pair)
    expected = dict(
        order=order["sha256"],
        binding=binding["sha256"],
        session=sel["session"],
        loaded_ns=b["loaded_ns"],
        candidate=pair["arms"]["candidate"]["experiment"],
        expires_ns=o["registration"]["expires_ns"],
        compatibility=pair["compatibility"],
        engine=lock.engine(),
        loaded={
            k: sha256(
                encode(
                    dict(
                        policy=market.decode(lock.policy_bytes(k)),
                        experiment=pair["arms"][k]["experiment"],
                    )
                )
            ).hexdigest()
            for k in lock.ROLES
        },
        selection=selection["sha256"],
        authority="NONE",
    )
    check(
        stamp(b["loaded_ns"])
        and sel["start_ns"] <= b["loaded_ns"] <= before
        and b["loaded_ns"] < o["registration"]["expires_ns"]
        and b["loaded_ns"] >= basis["published_ns"]
        and encode(data)
        == encode(
            dict(
                binding=binding,
                load=sealed(expected),
                paper=p["originals"]["paper"]["sha256"],
                basis=digest(basis),
            )
        ),
        "LOAD",
    )
    return receipt


def _intent_path(receiver, ref):
    _, folder = sources._paths(receiver, ref["session"], ref["capture"])
    return folder / "pre-fill.json"


def require_before_fill(receiver, ref, kind):
    from . import double_play_study_paper_v1 as paper

    if kind in ("OPEN", "EXIT"):
        result = paper._path(receiver, ref)
        check(not result.exists() and not result.is_symlink(), "LATE_INTENT")


def intent(root, ref, kind, decision, target):
    """Regular Paper writer called inside its existing before-fill hook."""
    check(
        ref["session"] == root.name
        and kind in ("OPEN", "EXIT")
        and type(decision) is str
        and decision
        and type(target) is str
        and Q(target),
        "INTENT",
    )
    require_before_fill(root.parent, ref, kind)
    packet = dict(ref=ref, kind=kind, decision=decision, target=target, authority="NONE")
    _publish(_intent_path(root.parent, ref), encode(packet))


def _event_path(root, key, head):
    check(pin(head) and pin(key), "HEAD")
    return root / ("study-event-" + digest([VERSION, key, head]) + ".json")


def reserve(root, ref, result):
    """Only a WAIT observed before the fixed end is eligible for terminal valuation."""
    from . import double_play_study_paper_v1 as paper

    check(result["status"] == "WAIT", "TERMINAL")
    path = paper._path(root.parent, ref).with_name("terminal-wait.json")
    data = dict(ref=ref, result=digest(result), at_ns=registration.time_ns())
    _publish(path, encode(data))


def observe(session, kind, decision, target, ref):
    """Persist the cursor independently of the producer mailbox, before requesting a frame."""
    require_before_fill(session.directory.receiver, ref, kind)
    check(
        len(session.ack["context"].get("prefix", [])) < session.p["originals"]["events"],
        "EVENT_SEQUENCE",
    )
    root = session.directory.receiver / session.session
    path = _event_path(root, session.key, session.head)
    claim = dict(
        study=session.key,
        head=session.head,
        selection=session.ack["context"]["selection"]["sha256"],
        ref=ref,
        kind=kind,
        decision=decision,
        target=target,
    )
    if path.exists():
        saved = market.decode(provenance.bounded(path, session.p["originals"]["packet_bytes"]))
        check(saved["claim"] == claim, "EVENT_CONFLICT")
    else:
        raw = encode(dict(claim=claim, seen_ns=registration.time_ns()))
        check(len(raw) <= session.p["originals"]["packet_bytes"], "EVENT_SIZE")
        _publish(path, raw)
    return claim


def forecast(b, kind, old, decision, target, snap, known, due, load):
    """Frozen mean of admitted, same-side net fractions including zeros."""
    check(kind == "EXIT" and Q(target) * Q(old) < 0, "EXIT")
    side = "LONG" if Q(target) > 0 else "SHORT"
    samples = b["streams"].get(side, [])
    check(samples, "NO_SIDE_HISTORY")
    with localcontext(Context()):
        nominal = abs(D(target)) * D(b["unit"]) * D(snap["raw"]["mark"][0]["markPx"])
        mean = sum(D(s["net_fraction"]) for s in samples) / len(samples)
        quote = mean * nominal
    check(quote.is_finite() and nominal > 0 and b["cutoff_ns"] < ns(known), "ESTIMATE")
    packet = dict(
        session=load["body"]["session"],
        instrument=b["instrument"],
        currency=b["currency"],
        decision=decision,
        observed=known,
        funding_deadline=due,
    )
    return dict(
        packet=digest(packet),
        currency=b["currency"],
        training_known_at=_unix(b["cutoff_ns"]),
        frozen_at=known,
        expected_net_quote=str(quote),
        horizon_seconds=b["horizon"],
        candidate=load["body"]["candidate"],
    )


def _guards(auth, rule, model, snap, old, paused):
    """Apply the independent signed assessment to each actually active study arm."""
    kind = model["kind"]
    if kind == "END":
        return {}
    guards = {}
    q = snap["quantities"]
    for role in lock.ROLES:
        if role == "candidate" and paused:
            continue
        action = kind
        target = old if kind == "HOLD" else model["target"]
        if kind == "EXIT":
            action = "TURN"
            if role == "candidate" and D(model["forecast"]["expected_net_quote"]) <= 0:
                target, action = "0", "CLOSE"
        check(action in auth["actions"][role], "PROTECTION_VETO")
        change = Q(target) - Q(old)
        check(
            abs(Q(target)) <= Q(rule["quantity"])
            and (
                not Q(target)
                or (abs(Q(target)) >= Q(q["minimum"]) and abs(Q(target)) % Q(q["lot"]) == 0)
            ),
            "PROTECTION_SIZE",
        )
        if change:
            book = snap["raw"]["book"][0]["asks" if change > 0 else "bids"]
            check(
                Q(q["minimum"]) <= abs(change) <= Q(q["maximum"])
                and abs(change) % Q(q["lot"]) == 0
                and sum(Q(row[1]) for row in book) >= abs(change),
                "PROTECTION_DEPTH",
            )
        evidence = dict(
            policy=digest(auth),
            role=role,
            action=action,
            market=model["source"],
            old=old,
            target=target,
            decision=model["decision"],
            rule=digest(rule),
        )
        guards[role] = dict(
            source=digest(evidence),
            decision=model["decision"],
            position=old,
            target=target,
            known=model["known"],
            expires=model["expires"],
            allowed=True,
        )
    return guards


def _decision(root, ref, claim, seen, end, limit, observed):
    from . import double_play_study_paper_v1 as paper

    kind = claim["kind"]
    decision = claim["decision"]
    target = claim["target"]
    check(isinstance(decision, str) and decision, "DECISION")
    if kind in ("OPEN", "EXIT"):
        raw = market.decode(provenance.bounded(_intent_path(root.parent, ref), limit))
        check(
            raw == dict(ref=ref, kind=kind, decision=decision, target=target, authority="NONE")
            and type(target) is str
            and Q(target),
            "INTENT",
        )
        return digest(raw)
    path = paper._path(root.parent, ref)
    result = market.decode(provenance.bounded(path, limit))
    check(kind in ("HOLD", "END") and target is None and result["status"] == "WAIT", "WAIT")
    if kind == "END":
        reserved = market.decode(provenance.bounded(path.with_name("terminal-wait.json"), limit))
        check(
            decision == "END"
            and reserved == dict(ref=ref, result=digest(result), at_ns=reserved["at_ns"])
            and stamp(reserved["at_ns"])
            and observed <= reserved["at_ns"] < ns(end) <= seen,
            "TERMINAL",
        )
        return digest(reserved)
    check(result["decision_id"] == decision, "HOLD")
    return digest(result)


@lru_cache(maxsize=64)
def _ordinary(receiver, reference, policy, bodies):
    """Pure interpretation cache for simple polls only. No mutable snapshot escapes."""
    ref = market.decode(reference)
    snap = sources.capture(receiver, ref)
    slot = snap.pop("slot")
    check(
        market.load_paper_liquidity_policy_v1(Path(__file__).resolve().parents[2]) == policy,
        "POLICY",
    )
    check(snap["hashes"] == dict(zip(sources.FULL_ROUTES, bodies, strict=True)), "ORIGINALS")
    encoded = encode(snap)
    # Large captures remain admissible under their registered limit but
    # cannot occupy an unbounded share of resident replay memory.
    return (slot, encoded) if len(encoded) <= 512 * 1024 else None


class Replay:
    """One audit only. Reopen current N5 authority, policy and original bytes on every pass."""

    def __init__(self, program=None, directory=None):
        self.program = program
        self.key = digest(program) if program is not None else None
        self.sessions = {}
        self.assignments = {}
        self.loads = {}
        self.bases = {}
        self.rules = {}
        # The model belongs to the sealed program, not to an individual frame.
        self.model = (
            validate(program, self.rule(directory, program)) if program is not None else None
        )

    def study(self, p):
        check(p is self.program and self.key is not None, "PROGRAM")
        return self.key

    def rule(self, d, p):
        key = p["rule"]
        if key not in self.rules:
            self.rules[key] = read(d.get("rules", key), key)
        return self.rules[key]

    def basis(self, d, p, task):
        key = (self.study(p), task["block"], task["slot"], digest(task["window"]))
        if key not in self.bases:
            self.bases[key] = provenance.fetch(d, p, task, "basis")
        return self.bases[key]

    def loaded(self, root, p, selection, basis, observed):
        # The selection, load and basis are shared by all events of this
        # session. Timing and the historical book are specific to each event.
        key = (root, digest(selection), digest(basis))
        if key not in self.loads:
            self.loads[key] = _loaded(root, p, selection, basis, observed)
        receipt = self.loads[key]
        check(receipt["body"]["loaded_ns"] <= observed, "LOAD")
        return receipt

    def assignment(self, config, session, slot, revision, selected):
        from .double_play_study_originals_v2 import assignment

        key = encode([config, session, slot, revision, selected])
        if key not in self.assignments:
            self.assignments[key] = assignment(config, session, slot, revision, selected)
        return self.assignments[key]

    def capture(self, receiver, ref):
        session, cid = ref["session"], ref["capture"]
        if (
            cid == "0"
            or "funding" in ref
            or "rejected" in ref
            or ref.get("schema") != market.VERSION
            or not ref.get("observation")
        ):
            return sources.capture(receiver, ref)
        profile, folder = sources._paths(receiver, session, cid)
        saved = sources.raw(folder / "observation.json")
        check(sha256(saved).hexdigest() == ref["observation"], "OBSERVATION")
        if market.decode(saved)["previous"] is not None:
            return sources.capture(receiver, ref)
        if profile not in self.sessions:
            config = sources.raw(profile)
            slot = market._assignment(market.decode(config), None, False)
            policy = market.load_paper_liquidity_policy_v1(Path(__file__).resolve().parents[2])
            self.sessions[profile] = sha256(config).hexdigest(), slot, policy
        pin_profile, slot, policy = self.sessions[profile]
        hashes = sources._read_hashes(receiver, session, pin_profile, [ref])
        bodies = tuple(hashes[i : i + 32].hex() for i in range(0, len(hashes), 32))
        reference = encode(ref)
        prior = _ordinary(receiver, reference, policy, bodies) if len(reference) <= 4096 else None
        if prior is None:
            return sources.capture(receiver, ref)
        original, snapshot = prior
        check(slot == original, "N5")
        return dict(market.decode(snapshot), slot=slot)


def derive(d, p, task, ctx, head, now, *, snapshot=None, replay=None):
    """No proposal or mailbox field supplies a decision, guard, amount or timestamp."""
    from . import double_play_study_originals_v2 as originals
    from . import double_play_study_paper_v1 as paper
    from . import double_play_model_selection_v1 as selection

    key = digest(p) if replay is None else replay.study(p)
    check(active(p) and task["slot"] == 5 and task["step"] == "PAPER_EVENT", "STAGE")
    basis = provenance.fetch(d, p, task, "basis") if replay is None else replay.basis(d, p, task)
    auth = mandate(p, basis)
    b = policy(p) if replay is None else replay.model
    rule = read(d.get("rules", p["rule"]), p["rule"]) if replay is None else replay.rule(d, p)
    limit = p["originals"]["packet_bytes"]
    session = ctx["selection"]["body"]["session"]
    root = d.receiver / session
    record = market.decode(provenance.bounded(_event_path(root, key, head), limit))
    claim = record["claim"]
    seen = record["seen_ns"]
    kind = claim["kind"]
    ref = claim["ref"]
    target = claim["target"]
    decision = claim["decision"]
    check(
        ref["session"] == session
        and claim
        == dict(
            study=key,
            head=head,
            selection=ctx["selection"]["sha256"],
            ref=ref,
            kind=kind,
            decision=decision,
            target=target,
        )
        and ctx["regime"] == basis["regime"]
        and stamp(seen)
        and task["start_ns"] <= seen <= now < task["end_ns"],
        "EVENT_SCOPE",
    )
    check(
        sources.reference(d.receiver, session, ref["capture"], funding=ref.get("funding")) == ref,
        "REFERENCE",
    )
    snap = sources.capture(d.receiver, ref) if snapshot is None else snapshot
    originals.require_market(snap, ref, ctx["original_selection"])
    known = snap["observed"]
    observed = ns(known)
    check(snap["known_ns"] <= observed <= seen and snap["spec"] == b["spec"], "OBSERVATION_TIME")
    native = ctx["native"]["body"]
    sources.validate(snap, rule, native["spec"]["contract"], observed)
    end = native["test_terms"]["end"]
    prefix = ctx.get("prefix", [])
    check(
        len(prefix) < p["originals"]["events"]
        and (kind == "OPEN") == (not prefix)
        and all(e["decision"] != decision for e in prefix)
        and all(r["receipts"] != ref["receipts"] for r in ctx.get("archive", []))
        and (not prefix or ns(prefix[-1]["at"]) <= observed),
        "EVENT_SEQUENCE",
    )
    if kind == "OPEN" and "timing" in p["originals"]:
        from . import double_play_study_timing_v1 as timing

        start = provenance.registered_start_ns(p, p["calendar"][task["block"]])
        first = start + timing.contract(p)["first_capture_ns"]
        check(
            start <= observed <= first
            and all(
                start <= int(snap["raw"][key][0]["ts"]) * 10**6 <= observed
                for key in ("book", "mark")
            ),
            "FIRST_CAPTURE",
        )
    action = _decision(root, ref, claim, seen, end, limit, observed)
    load_receipt = _loaded if replay is None else replay.loaded
    loaded = load_receipt(root, p, ctx["selection"], basis, observed)
    check(loaded["body"]["loaded_ns"] < int(snap["raw"]["book"][0]["ts"]) * 10**6, "LATE_LOAD")
    if kind in ("HOLD", "END"):
        paper._check_choice(market.decode(sources.raw(paper._path(d.receiver, ref))), snap)
    at = end if kind == "END" else _unix(observed + b["delay_ms"] * 10**6)
    oldest = min(int(snap["raw"][k][0]["ts"]) for k in ("book", "mark")) * 10**6
    check(
        observed < ns(at) <= ns(end)
        and ns(at) <= oldest + rule["fresh_ns"]
        and (kind == "END" or now < ns(at)),
        "FRAME_DEADLINE",
    )
    old = "0"
    due = native["test_terms"]["funding_due"]
    for event in prefix:
        if event["funding"]:
            due = event["funding"]["next"]
        if event["kind"] in ("OPEN", "EXIT"):
            old = event["target"]
    check(
        kind != "EXIT"
        or (
            Q(target) * Q(old) < 0
            and sum(event["kind"] == "EXIT" for event in prefix) < rule["max_exits"]
        ),
        "EXIT",
    )
    check(
        ns(at) < min(rule["through_ns"], loaded["body"]["expires_ns"])
        and 0 < Q(snap["raw"]["mark"][0]["markPx"]) <= Q(rule["max_mark"])
        and all(
            Q(rule["low"]) <= Q(level[0]) <= Q(rule["high"]) and Q(level[1]) > 0
            for side in ("asks", "bids")
            for level in snap["raw"]["book"][0][side]
        ),
        "PROTECTION_SCOPE",
    )
    model = dict(
        kind=kind,
        decision=decision,
        target=target,
        known=known,
        at=at,
        expires=at,
        source=digest([ref, snap["hashes"]]),
        guards={},
    )
    if observed >= ns(due):
        pay = paper.point(snap, ref, kind, decision, target, dict(model, forecast=None), due)[
            "funding"
        ]
        check(
            sum(event["funding"] is not None for event in prefix) < rule["max_settlements"]
            and abs(Q(pay["realized_rate"])) <= Q(rule["max_rate"])
            and 0 < Q(pay["preceding_mark"]) <= Q(rule["max_mark"]),
            "PROTECTION_FUNDING",
        )
        _, origin = paper._payment(d.receiver, ref, pay, Q(old), snap["spec"], required=True)
        model["booking"] = digest(origin)
        due = pay["next"]
    check(ns(at) < ns(due), "FUNDING_DEADLINE")
    paused = selection.closed_at(ctx) is not None
    if kind == "EXIT":
        model["parents"] = dict(
            order=basis["order"],
            selection=ctx["selection"],
            load=loaded,
            prior=b["prior"],
            shadow=ctx["shadow"],
        )
        model["forecast"] = (
            None if paused else forecast(b, kind, old, decision, target, snap, known, due, loaded)
        )
    model["guards"] = _guards(auth, rule, model, snap, old, paused)
    proof = dict(
        model=p["originals"]["paper"]["sha256"],
        load=loaded["sha256"],
        record=digest(record),
        basis=digest(basis),
        decision=action,
        protection=digest(auth),
        prefix=digest(prefix),
    )
    return dict(data=dict(ref=ref, model=model), proof=proof, session=session)


def compare(d, p, task, ctx, row, *, snapshot=None, replay=None):
    expected = derive(
        d, p, task, ctx, row["head"], row["known_ns"], snapshot=snapshot, replay=replay
    )
    check(all(encode(row[k]) == encode(v) for k, v in expected.items()), "FRAME_REPLAY")
    return expected["proof"]
