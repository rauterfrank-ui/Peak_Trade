"""One independently authorized Double Play Paper trial in the disposable I14 journal.

The caller supplies independently pinned inputs. No credential, service, production
configuration or order interface. Development replay cannot authorize a trial.
"""

from contextlib import closing, contextmanager
from copy import deepcopy
from decimal import Decimal, InvalidOperation
from hashlib import sha256
import json
from pathlib import Path

from src.experiments import double_play_test_recovery_v1 as journal
from src.experiments import double_play_first_outcome_v1 as first
from src.experiments import double_play_effect_risk_v1 as risk
from src.experiments import double_play_window_worker_v1 as worker
from src.experiments.double_play_comparison_lock_v1 import digest, encode, pin, read, sealed, stamp

from src.ops.productive_futures_accounting_runtime_binding_v1.models_v1 import ContractMetadataV1

SCOPE = journal.ref.SCOPE
METRIC = "I34_CANDIDATE_MINUS_BASELINE_QUOTE"
CLOCK = journal.ref.lock


def _require(ok, reason):
    if not ok:
        raise ValueError("ECONOMIC_" + reason)


def _implementation():
    return digest(
        {
            m.__name__: sha256(Path(m.__file__).read_bytes()).hexdigest()
            for m in (first, risk.effect, risk.costs, risk, worker.portfolio, worker)
        }
        | {"loop": sha256(Path(__file__).read_bytes()).hexdigest()}
    )


@contextmanager
def _transaction(root):
    # No second store or caller-selected destination. Use the same SQLite write
    # lock as I14. Only its original submit() can move the trial reference.
    with closing(journal._connect(root)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        rows = journal._audit(db)
        journal._restore_box(rows[-1]["body"])
        db.execute(
            "CREATE TABLE IF NOT EXISTS economic_v1 (proposal TEXT, kind TEXT, packet BLOB NOT NULL, PRIMARY KEY(proposal,kind))"
        )
        yield db, rows


def _get(db, key, kind):
    row = db.execute(
        "SELECT packet FROM economic_v1 WHERE proposal=? AND kind=?", (key, kind)
    ).fetchone()
    if row is None:
        return None
    packet = json.loads(row[0])
    body = read(packet, packet["sha256"])
    _require(
        body["proposal"] == key
        and body["kind"] == kind
        and body["implementation"] == _implementation(),
        "BINDING",
    )
    return packet


def _packet(key, kind, **values):
    return sealed(
        dict(
            proposal=key,
            kind=kind,
            implementation=_implementation(),
            authority="NONE",
            productive_apply_authorized=False,
            training_allowed=False,
            independent_improvement=None,
            **values,
        )
    )


def _save(db, packet):
    key, kind = packet["body"]["proposal"], packet["body"]["kind"]
    db.execute("INSERT INTO economic_v1 VALUES (?,?,?)", (key, kind, encode(packet)))
    _require(_get(db, key, kind) == packet, "READBACK")
    return packet


def _validate(plan, state):
    _require(
        set(plan)
        == {
            "head",
            "owner",
            "scope",
            "permit",
            "registration",
            "metric",
            "currency",
            "loss_limit",
            "basis",
            "deadline_ns",
        },
        "FIELDS",
    )
    p = state["proposal"]
    permit = plan["permit"]
    _require(
        state["stage"] == "PROPOSED"
        and p["body"]["action"] == "PROPOSE"
        and p["sha256"] == permit["proposal"]
        and plan["registration"] == p["body"]["registration"]
        and plan["owner"] == state["owner"] == permit["owner"]
        and plan["scope"] == SCOPE == permit["scope"]
        and plan["currency"] == state["pair"]["body"]["compatibility"]["currency"]
        and plan["metric"] == METRIC
        and pin(plan["basis"])
        and stamp(plan["deadline_ns"])
        and stamp(permit["expires_ns"])
        and stamp(permit["issued_ns"])
        and state["at"] < permit["issued_ns"] < plan["deadline_ns"] <= permit["expires_ns"],
        "PLAN",
    )
    limit = plan["loss_limit"]
    try:
        _require(
            isinstance(limit, str) and Decimal(limit).is_finite() and Decimal(limit) >= 0, "LIMIT"
        )
    except InvalidOperation as error:
        raise ValueError("ECONOMIC_LIMIT") from error


def start(root, order, *, trusted, guard):
    """Freeze a separate, owner-supplied loss limit before the actual switch."""
    plan = read(order, trusted)
    key = plan["permit"]["proposal"]
    request = sealed(
        dict(kind="SWITCH", head=plan["head"], permit=plan["permit"], guard=deepcopy(guard))
    )
    with _transaction(root) as (db, rows):
        old = _get(db, key, "PLAN")
        if old is not None:
            _require(
                old["body"]["plan"] == plan
                and old["body"]["order"] == trusted
                and old["body"]["switch"] == request["sha256"],
                "PLAN_CHANGED",
            )
        if rows[-1]["sha256"] != plan["head"]:
            _require(old and any(r["body"]["request"] == request["sha256"] for r in rows), "STALE")
        else:
            state = rows[-1]["body"]
            _validate(plan, state)
            now = CLOCK.time_ns()
            _require(plan["permit"]["issued_ns"] <= now < plan["deadline_ns"], "DEADLINE")
            if old is None:
                # Check the owner contract on a detached copy before reserving
                # this proposal. submit rechecks against the current safety file.
                journal._step(deepcopy(state), request["body"], now, Path(root) / "safety.json")
                _save(
                    db,
                    _packet(
                        key,
                        "PLAN",
                        order=trusted,
                        plan=plan,
                        switch=request["sha256"],
                        registered_ns=now,
                    ),
                )
    return journal.submit(root, request, trusted=request["sha256"])


def _bound(db, rows, trusted):
    """The rule must precede the witnessed reader. Never attach one retrospectively."""
    matches = [
        (i, r)
        for i, r in enumerate(rows)
        if r["body"]["stage"] == "TRIAL"
        and r["body"]["result"]["kind"] == "SWITCH"
        and (p := _get(db, r["body"]["proposal"]["sha256"], "PLAN"))
        and p["body"]["order"] == trusted
    ]
    _require(len(matches) == 1, "NO_MONITORED_SWITCH")
    i, switch = matches[0]
    state = switch["body"]
    key = state["proposal"]["sha256"]
    stored = _get(db, key, "PLAN")["body"]
    plan = stored["plan"]
    _validate(plan, rows[i - 1]["body"])
    _require(
        digest(plan) == trusted
        and rows[i - 1]["sha256"] == plan["head"]
        and state["request"] == stored["switch"]
        and state["history"][-1]["body"]["permit"] == digest(plan["permit"])
        and plan["permit"]["issued_ns"] <= stored["registered_ns"] <= state["at"],
        "SWITCH",
    )
    return key, plan, i


def _finish(root, ticket):
    b = read(ticket, ticket["sha256"])
    cmd = b["rollback"]
    if cmd is not None:
        result = journal.submit(root, cmd, trusted=cmd["sha256"])
        head = result["head"]
        rows = journal.history(root, expected=head)
        stopped = next(x["body"] for x in rows if x["sha256"] == result["receipt"])
        _require(
            stopped["stage"] == "STOP"
            and stopped["incident"] == digest(cmd["body"]["incident"])
            and stopped["history"][-1]["body"]["blocked"]
            and stopped["history"][-1]["body"]["restored"] == b["baseline"],
            "RESTORE",
        )
    else:
        head = b["observation"]
        journal.history(root, expected=head)
    return dict(head=head, receipt=ticket, action=b["action"], authority="NONE")


def _decision(key, plan, observed, now, measurement, source, kind="ASSESSMENT"):
    state = observed["body"]
    expiry = now >= plan["deadline_ns"]
    command = None
    amount = None
    reason = None
    if expiry:
        action, reason = "DEADLINE", "INVALID_VERSION"
    elif read(measurement, measurement["sha256"])["status"] != "MEASURED":
        action, reason = "UNVERIFIED_OUTCOME", "PROTECTION"
    else:
        row = measurement["body"]
        _require(row["currency"] == plan["currency"] and row["known_ns"] <= now, "MEASUREMENT")
        amount = row["measurement"]["candidate_minus_baseline"]
        delta = Decimal(amount)
        _require(delta.is_finite(), "NET")
        if delta < Decimal(plan["loss_limit"]).copy_negate():
            action, reason = "ROLLBACK_LOSS", "LOSS"
        elif delta > 0:
            action = "REQUIRE_INDEPENDENT_REPLICATION"
        elif delta < 0:
            action = "REVIEW_NEGATIVE_EFFECT"
        else:
            action = "NO_NET_GAIN"
    ref = state["history"][-1]
    if reason:
        incident = dict(
            head=ref["sha256"],
            reason=reason,
            known_ns=now,
            evidence=digest(
                dict(order=digest(plan), measurement=measurement, action=action, source=source)
            ),
        )
        command = sealed(dict(kind="ROLLBACK", head=observed["sha256"], incident=incident))
    return _packet(
        key,
        kind,
        order=digest(plan),
        observation=observed["sha256"],
        baseline=ref["body"]["fallback"],
        action=action,
        source=source,
        at=now,
        delta=amount,
        currency=plan["currency"],
        measurement=measurement,
        rollback=command,
    )


def _snapshot(root, proof):
    _require(
        set(proof)
        == {
            "root",
            "expected",
            "observation",
            "original",
            "source",
            "contract",
            "profile",
            "costs",
            "followup",
            "trusted_followup",
            "as_of_ns",
        }
        and proof["root"] == root
        and proof["expected"] == proof["observation"]
        and type(proof["contract"]) is ContractMetadataV1,
        "PROOF",
    )
    return json.loads(
        encode(
            {k: v for k, v in proof.items() if k not in ("contract", "root", "as_of_ns")}
            | {"contract": proof["contract"].to_dict()}
        )
    )


def _restore(root, source, at):
    raw = source["contract"]
    contract = ContractMetadataV1(
        **{
            k: v if k in ("symbol", "quote_currency", "contract_type") else Decimal(v)
            for k, v in raw.items()
        }
    )
    return dict(source, contract=contract, root=root, as_of_ns=at)


def _check(ticket, key, plan, top, now, root, *, pending):
    b = ticket["body"]
    at, source, measurement = b["at"], b["source"], b["measurement"]
    _require(stamp(at) and top["body"]["at"] < at <= now, "CLOCK")
    if at < plan["deadline_ns"]:
        _require(
            top["body"]["stage"] == "OBSERVED"
            and source["observation"] == top["sha256"]
            and measurement["body"]["status"] != "WAIT",
            "OBSERVATION",
        )
        if pending:
            first.verify(measurement, trusted=measurement["sha256"], **_restore(root, source, at))
    else:
        _require(source is None and measurement is None, "EXPIRY")
    _require(ticket == _decision(key, plan, top, at, measurement, source, b["kind"]), "ALTERED")


def _latest(db, key, prefix):
    row = db.execute(
        "SELECT kind FROM economic_v1 WHERE proposal=? AND kind LIKE ? ORDER BY rowid DESC LIMIT 1",
        (key, prefix + ":%"),
    ).fetchone()
    return _get(db, key, row[0]) if row else None


def _extend_wait(db, key, order, source, measurement, at):
    # A WAIT already certifies a prefix and a completeness time. Only an
    # extension of that source can become the first terminal measurement.
    prior = _latest(db, key, "WAIT")
    if prior:
        old = prior["body"]
        _require(old["order"] == order and old["as_of_ns"] <= at, "WAIT_CLOCK")

        def fixed(x):
            return digest({k: v for k, v in x.items() if k not in ("followup", "trusted_followup")})

        _require(fixed(old["source"]) == fixed(source), "WAIT_SOURCE")

        def tape(x):
            return read(x["followup"], x["trusted_followup"])

        risk.costs._advance([tape(old["source"])], [tape(source)], "WAIT")
        if digest(old["source"]) == digest(source):
            return
    if measurement["body"]["status"] == "WAIT":
        _save(
            db,
            _packet(
                key,
                "WAIT:" + digest(source),
                order=order,
                source=source,
                as_of_ns=at,
                previous=prior and prior["sha256"],
            ),
        )


def settle(root, *, trusted_order, proof=None):
    """Call on each offline observation or deadline tick. Retry any interrupted rollback."""
    proof = deepcopy(proof)
    with _transaction(root) as (db, rows):
        key, plan, i = _bound(db, rows, trusted_order)
        ticket = _get(db, key, "ASSESSMENT")
        now = CLOCK.time_ns()
        top = rows[i]
        if len(rows) > i + 1 and rows[i + 1]["body"]["stage"] == "OBSERVED":
            top = rows[i + 1]
        pending = top == rows[-1]
        if ticket:
            _check(ticket, key, plan, top, now, root, pending=pending)
            b = ticket["body"]
            if proof is not None and b["source"] is not None:
                _require(_snapshot(root, proof) == b["source"], "EVIDENCE_CHANGED")
            if b["rollback"] is None and now >= plan["deadline_ns"]:
                expiry = _get(db, key, "EXPIRY")
                if expiry:
                    _check(expiry, key, plan, top, now, root, pending=pending)
                    _require(expiry["body"]["at"] >= plan["deadline_ns"], "EXPIRY")
                    ticket = expiry
                else:
                    _require(pending, "STALE")
                    ticket = _save(db, _decision(key, plan, top, now, None, None, "EXPIRY"))
            if not pending:
                cmd = ticket["body"]["rollback"]
                _require(cmd and any(r["body"]["request"] == cmd["sha256"] for r in rows), "STALE")
        else:
            _require(pending, "STALE")
            _require(now > top["body"]["at"], "CLOCK")
            measured = source = None
            if now < plan["deadline_ns"]:
                wait = dict(head=top["sha256"], action="WAIT_FOR_EVIDENCE", authority="NONE")
                if proof is None:
                    return wait
                source = _snapshot(root, proof)
                _require(
                    top["body"]["stage"] == "OBSERVED"
                    and proof["observation"] == top["sha256"]
                    and stamp(proof["as_of_ns"])
                    and proof["as_of_ns"] <= now,
                    "OBSERVATION",
                )
                measured = first.measure(**proof)
                checked = first.verify(measured, trusted=measured["sha256"], **proof)
                _extend_wait(db, key, trusted_order, source, measured, proof["as_of_ns"])
                if checked["status"] == "WAIT":
                    return wait
            ticket = _save(db, _decision(key, plan, top, now, measured, source))
    return _finish(root, ticket)


def follow(root, *, trusted_order, proof, continuation, trusted_continuation):
    """Replay the first observation with and without its numerical contribution.
    Keep the paired effects separate from the direct trial result.
    """
    proof = deepcopy(proof)
    result = settle(root, trusted_order=trusted_order, proof=proof)
    if "receipt" not in result or result["receipt"]["body"]["rollback"]:
        return result
    assessment = result["receipt"]
    saved = assessment["body"]["measurement"]
    inputs = dict(
        saved=saved,
        trusted_first=saved["sha256"],
        proof=proof,
        continuation=deepcopy(continuation),
        trusted_continuation=trusted_continuation,
    )
    with _transaction(root) as (db, rows):
        key, plan, _ = _bound(db, rows, trusted_order)
        _require(
            rows[-1]["sha256"] == result["head"]
            and CLOCK.time_ns() < plan["deadline_ns"]
            and _get(db, key, "ASSESSMENT") == assessment,
            "STALE",
        )
        # Re-evaluate the preceding snapshot and require the I36 extension
        # contract. A new snapshot replaces the diagnostic, never adds P&L.
        prior = _latest(db, key, "REPLAY")
        updates = []
        if prior:
            old = prior["body"]
            _require(
                old["assessment"] == assessment["sha256"] and old["order"] == trusted_order,
                "REPLAY_PARENT",
            )
            updates.append(
                dict(
                    inputs,
                    proof=dict(proof, as_of_ns=old["as_of_ns"]),
                    continuation=old["tape"],
                    trusted_continuation=old["continuation"],
                )
            )
        try:
            stream = list(risk.follow([*updates, inputs]))
        except ValueError as exc:
            if prior:
                raise ValueError("ECONOMIC_REPLAY_CHANGED") from exc
            raise
        if prior:
            _require(stream[0]["report"] == old["report"], "REPLAY_PARENT")
        report = stream[-1]["report"]
        b = risk.verify(report, trusted=report["sha256"], **inputs)
        if prior and old["continuation"] == trusted_continuation:
            _require(old["report"] == report, "REPLAY_CHANGED")
            return dict(result, replay=prior)
        pairs = [
            dict(
                decision=r["decision"],
                with_result=r["with_branch"],
                without_result=r["without_branch"],
                effect=r["effect"],
            )
            for r in b["rows"]
            if r["context"]["consistent_prefix"] and r["effect"] is not None
        ]
        gaps = [k for k, v in b["coverage"].items() if v["test"]["status"] != "PASS"]
        if b["status"] in ("WAIT", "NO_LATER_EXIT"):
            question = "WAIT_FOR_EVIDENCE"
        elif b["status"] != "REPLAYED" or b["counts"]["permission_stops"]:
            question = "REVIEW_INTERRUPTION"
        elif not b["counts"]["changed_pairs"]:
            question = "REQUIRE_PAIRED_OBSERVATION"
        elif any(Decimal(r["effect"]) < 0 for r in pairs):
            question = "INVESTIGATE_NET_DETERIORATION"
        elif gaps:
            question = "REQUIRE_RISK_COVERAGE"
        else:
            question = "REQUIRE_INDEPENDENT_REPLICATION"
        record = _packet(
            key,
            "REPLAY:" + trusted_continuation,
            previous=prior and prior["sha256"],
            as_of_ns=proof["as_of_ns"],
            tape=inputs["continuation"],
            order=trusted_order,
            assessment=assessment["sha256"],
            continuation=trusted_continuation,
            report=report,
            pairs=pairs,
            gaps=gaps,
            currency=b["currency"],
            next_step=question,
        )
        _require(CLOCK.time_ns() < plan["deadline_ns"], "DEADLINE")
        _save(db, record)
    return dict(result, replay=record)


def _shared(
    root, result, evidence, *, trusted_head, origin=None, statement=None, trusted_statement=None
):
    """I39 owns the shared-ledger stream. Keep its receipt distinct from the local effect."""
    if "replay" not in result:
        return result
    assessment = result["receipt"]["body"]
    fields = dict(
        continuation=evidence["continuation"],
        trusted_continuation=evidence["trusted_continuation"],
        statement=statement,
        trusted_statement=trusted_statement,
    )
    if trusted_head is None:
        _require(
            origin is not None and set(origin) == {"portfolio", "plan", "trusted_plan"}, "PORTFOLIO"
        )
        event = worker.start(
            proof=evidence["proof"],
            trusted_first=assessment["measurement"]["sha256"],
            **origin,
            **fields,
        )
    else:
        _require(origin is None, "PORTFOLIO_CHANGED")
        event = worker.update(evidence["proof"]["as_of_ns"], **fields)
    out = worker.advance(root, trusted=trusted_head, event=event)
    checked = out["result"]
    receipt = read(out["receipt"], out["receipt"]["sha256"])
    _require(
        receipt["result"] == digest(checked)
        and receipt["delivery"] == digest(event)
        and checked["risk"] == result["replay"]["body"]["report"],
        "SHARED_READBACK",
    )
    portfolio = checked["report"]
    body = read(portfolio, portfolio["sha256"])
    # The single-instrument position cap applies even to a numerically
    # positive research result. Never infer release or a second position.
    limits = body.get("exceeds_position_limit") or {}
    return dict(
        result,
        shared_receipt=out["receipt"],
        shared_report=portfolio,
        position_conflict=any(limits.values()) if limits else None,
    )


def _panel_read(db, key):
    """Append-only deltas. Rehydrate exactly the packet pinned by the caller."""
    cursor = db.execute(
        "SELECT kind,packet FROM economic_v1 WHERE proposal=? AND kind LIKE 'CRITERIA:%' ORDER BY rowid",
        (key,),
    )
    plan = parent = latest = None
    samples = []
    for kind, raw in cursor:
        packet = json.loads(raw)
        entry = read(packet, packet["sha256"])
        _require(
            entry["parent"] == parent and entry["key"] == key and entry["kind"] == kind,
            "PANEL_CHAIN",
        )
        if parent is None:
            plan = entry["plan"]
        else:
            _require(entry["plan"] is None, "PANEL_PLAN")
        if entry["sample"] is not None:
            samples.append(entry["sample"])
        _require(len(samples) == entry["count"], "PANEL_COUNT")
        parent = packet["sha256"]
        latest = entry
    if latest is None:
        return None
    result = sealed(dict(latest["summary"], observations=samples))
    _require(latest["kind"] == "CRITERIA:" + result["sha256"], "PANEL_RESULT")
    return _packet(
        key,
        latest["kind"],
        plan=plan,
        frozen_ns=latest["frozen_ns"],
        previous=latest["previous"],
        result=result,
        chain=parent,
    )


def _panel_append(db, key, plan, at, previous, result):
    parent = previous["body"]["chain"] if previous else None
    count = len(previous["body"]["result"]["body"]["observations"]) if previous else 0
    summary = dict(result["body"])
    samples = summary.pop("observations")
    _require(len(samples) in (count, count + 1), "PANEL_APPEND")
    kind = "CRITERIA:" + result["sha256"]
    prev = previous["sha256"] if previous else None
    packet = sealed(
        dict(
            key=key,
            kind=kind,
            parent=parent,
            previous=prev,
            plan=None if previous else plan,
            frozen_ns=at,
            count=len(samples),
            sample=samples[-1] if len(samples) > count else None,
            summary=summary,
        )
    )
    db.execute("INSERT INTO economic_v1 VALUES (?,?,?)", (key, kind, encode(packet)))
    receipt = _packet(
        key, kind, plan=plan, frozen_ns=at, previous=prev, result=result, chain=packet["sha256"]
    )
    _require(_panel_read(db, key) == receipt, "PANEL_READBACK")
    return receipt


def _research_tick(
    root, expected, *, mandate, trusted_mandate, trusted_previous=None, measurement=None
):
    """One precommitted research series per isolated generation. Its receipts
    never substitute for I14 review, switch permission or a recovery guard.
    """
    from src.experiments import double_play_criteria_v1 as criteria

    with _transaction(root) as (db, rows):
        state = rows[-1]["body"]
        _require(
            rows[-1]["sha256"] == expected and state["stage"] in ("BASELINE", "READY"),
            "RESEARCH_STAGE",
        )
        key = digest([state["instance"], state["generation"], "CRITERIA"])
        previous = _panel_read(db, key)
        if previous is None:
            _require(trusted_previous is None and measurement is None, "REGISTER_FIRST")
            plan = criteria.propose(mandate, trusted=trusted_mandate)
            result = criteria.advance(plan, trusted=plan["sha256"])
            at = CLOCK.time_ns()
            request = plan["body"]["request"]
            _require(
                request["issued_ns"] <= at < request["windows"][0]["start_ns"], "RESEARCH_CLOCK"
            )
        else:
            stored = read(previous, trusted_previous)
            plan = stored["plan"]
            at = stored["frozen_ns"]
            _require(
                digest(read(mandate, trusted_mandate)) == digest(plan["body"]["request"]),
                "RESEARCH_CHANGED",
            )
            if measurement is not None:
                native = measurement["inputs"]
                _require(
                    digest(native["state"]["body"]["spec"]["pair"]) == state["pair"]["sha256"]
                    and all(
                        at <= order["body"]["request"]["registered_ns"]
                        for order in native["registrations"].values()
                    ),
                    "RESEARCH_SOURCE",
                )
            prior = stored["result"]
            result = criteria.advance(
                plan,
                trusted=plan["sha256"],
                previous=prior,
                trusted_previous=prior["sha256"],
                measurement=measurement,
            )
            if result["sha256"] == prior["sha256"]:
                return dict(
                    head=expected,
                    receipt=previous,
                    action=result["body"]["next_step"],
                    authority="NONE",
                )
        receipt = _panel_append(db, key, plan, at, previous, result)
    return dict(
        head=expected, receipt=receipt, action=result["body"]["next_step"], authority="NONE"
    )


def advance(
    root,
    *,
    expected,
    event=None,
    trusted=None,
    trusted_order=None,
    evidence=None,
    research=None,
    study=None,
):
    """One offline tick. The durable stage chooses the operation.

    Supply a separately pinned event {head, inputs} for the current stage.
    OBSERVED accepts only I34 proof and an optional I35 continuation. A clock
    tick needs neither a market packet nor a new authorization to stop a trial.
    """
    if study is not None:
        from src.experiments import double_play_study_control_v1 as control

        _require(
            all(x is None for x in (event, trusted, trusted_order, evidence, research)),
            "MIXED_STUDY",
        )
        return control.tick(root, expected, **study)
    if research is not None:
        _require(
            all(x is None for x in (event, trusted, trusted_order, evidence)), "MIXED_RESEARCH"
        )
        return _research_tick(root, expected, **research)
    top = journal.history(root, expected=expected)[-1]
    stage = top["body"]["stage"]
    if stage == "OBSERVED":
        _require(event is None and trusted is None, "UNEXPECTED_EVENT")
        if evidence is not None and "continuation" in evidence:
            inputs = deepcopy(evidence)
            shared = inputs.pop("shared", None)
            result = follow(root, trusted_order=trusted_order, **inputs)
            if shared is None:
                return result
            return _shared(root, result, inputs, **shared)
        return settle(root, trusted_order=trusted_order, **(evidence or {}))
    _require(evidence is None, "UNEXPECTED_PROOF")
    if stage == "TRIAL":
        with _transaction(root) as (db, rows):
            key, plan, i = _bound(db, rows, trusted_order)
            _require(rows[i]["sha256"] == expected == rows[-1]["sha256"], "STALE")
            stop = CLOCK.time_ns() >= plan["deadline_ns"] or _get(db, key, "ASSESSMENT") is not None
        if stop:
            return settle(root, trusted_order=trusted_order)
    kinds = {
        "BASELINE": "READ",
        "READY": "REVIEW",
        "PROPOSED": "SWITCH",
        "TRIAL": "READ",
        "STOP": "AUTHORIZE",
        "RECOVERING": "RESUME",
        "CLEARED": "READ",
        "RESTORED": "NEXT",
    }
    _require(stage in kinds, "LOCKED")
    kind = kinds[stage]
    if event is None:
        return dict(head=expected, action="WAIT_FOR_" + kind, authority="NONE")
    body = read(event, trusted)
    _require(set(body) == {"head", "inputs"} and body["head"] == expected, "PARENT")
    inputs = body["inputs"]
    if kind == "SWITCH":
        _require(
            set(inputs) == {"order", "guard"} and inputs["order"]["body"]["head"] == expected,
            "SWITCH",
        )
        result = start(root, trusted=trusted_order, **inputs)
    else:
        cmd = sealed(dict(head=expected, kind=kind, **inputs))
        result = journal.submit(root, cmd, trusted=cmd["sha256"])
    current = journal.history(root, expected=result["head"])[-1]
    return dict(result, action=current["body"]["result"]["status"], authority="NONE")


def study_step(root, *, expected, trusted_program, directory):
    """Offline receiver hook. One clock, selection, pre-fill or outcome notification.

    The caller retains the returned head separately. A witness deadline requires
    an external acknowledgement of the durable head before the simulated fill.
    No clock notification can start a slot or issue an order.
    """
    program = directory.get("programs", trusted_program)
    return advance(
        root,
        expected=expected,
        study=dict(
            program=program, trusted=trusted_program, authority=directory, feed=directory.feed
        ),
    )


def study_successor(root, *, expected, trusted_program, directory):
    """Cold read for the next signed research program. No automatic apply."""
    from src.experiments import double_play_study_control_v1 as control
    from src.experiments.double_play_study_trust_v1 import VerifiedDirectory

    _require(isinstance(directory, VerifiedDirectory), "TRUST")
    p = read(directory.get("programs", trusted_program), trusted_program)
    with control.store.reader(root) as db:
        control.originals.audit(db, p, directory)
        return control.successor(db, p, expected, directory.identity)


def study_prepare_learning(program, *, base, store, scope, previous=None):
    """Build the unsigned learning section for the research owner.

    Never append to an already signed program. A replication uses exactly the
    selected cohort from a completed study. A fresh comparison replays eligible
    development sessions, excluding the new study's reserved runs and windows.
    Neither path signs a program or writes to the study ledger.
    """
    from src.experiments import double_play_training_evidence_v1 as training

    _require("learning" not in program and "sha256" not in program, "DRAFT")
    request = program["request"]
    development = program["development"]["body"]
    spec = development["spec"]
    _require(
        request["design"]["variants"] >= 2 and request["contract"] == digest(spec["contract"]),
        "COHORT",
    )
    if previous is None:
        cohort = training.from_scheduled(
            base,
            store,
            contract=spec["contract"],
            scope=scope,
            cutoff_ns=program["validation"]["start_ns"] - request["embargo_ns"],
            reserved=program,
        )
    else:
        _require(
            set(previous) == {"root", "expected", "trusted_program", "directory"}, "PREDECESSOR"
        )
        proposal = study_successor(**previous)
        key = previous["trusted_program"]
        old = read(previous["directory"].get("programs", key), key)
        _require(
            proposal["status"] == "RESEARCH_PROPOSAL"
            and proposal["known_ns"] < request["issued_ns"]
            and old["source"] == program["source"]
            and all(old["request"][k] == request[k] for k in ("regimes", "risk_policy"))
            and "scheduled" in old["learning"]
            and proposal["models"] == old["learning"]["models"]["sha256"]
            and all(i["plan"]["batch"]["scope"] == scope for i in old["learning"]["scheduled"]),
            "PREDECESSOR",
        )
        cohort = dict(deepcopy(old["learning"]), predecessor=proposal)
    verified = training.admit(dict(program, learning=cohort), request)
    _require(
        "sequence" in verified
        and not set(verified["runs"]).intersection(
            v["run"] for v in development["completed"].values()
        ),
        "COHORT",
    )
    return cohort


def _study_report(root, *, expected, trusted_program, directory):
    from src.experiments import double_play_study_control_v1 as control
    from src.experiments.double_play_study_trust_v1 import VerifiedDirectory

    _require(isinstance(directory, VerifiedDirectory), "TRUST")
    p = read(directory.get("programs", trusted_program), trusted_program)
    with control.store.reader(root) as db:
        control.originals.audit(db, p, directory)
        report, at = control.research_readback(db, p, expected, directory.identity)
    return p, report, at


def study_research(root, *, expected, trusted_program, directory):
    """Recover the diagnosis and the next unsigned experiment from a closed study."""
    return _study_report(
        root, expected=expected, trusted_program=trusted_program, directory=directory
    )[1]


def study_prepare_followup(draft, *, previous, base, store, scope):
    """Prepare a fresh unsigned program from independently supplied future windows."""
    from src.experiments import double_play_research_v1 as research

    _require(set(previous) == {"root", "expected", "trusted_program", "directory"}, "PREDECESSOR")
    old, report, at = _study_report(**previous)
    _require(at < draft["request"]["issued_ns"], "PREDECESSOR")
    new = research.reformulate(old, report, draft)
    if "originals" in old:
        from src.experiments.double_play_study_originals_v2 import successor

        successor(old, new)
    if "learning" in old:
        replicate = report["body"]["disposition"] == "REPLICATE"
        new["learning"] = study_prepare_learning(
            new, base=base, store=store, scope=scope, previous=previous if replicate else None
        )
    new["research_parent"] = research.parent(old, previous["expected"], report)
    return new
