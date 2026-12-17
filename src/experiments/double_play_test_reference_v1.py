"""Step 28. Process-local rehearsal only. No path, runtime handle or deployment API."""

import json
from threading import RLock
from uuid import uuid4

from src.experiments import canonical_champion_challenger_v1 as owner
from src.experiments import double_play_decision_cycle_v1 as cycle
from src.experiments.double_play_comparison_lock_v1 import digest, sealed, read, pin, stamp, encode

lock = cycle.lock
SCOPE = "ISOLATED_DOUBLE_PLAY_REHEARSAL_V1"
DOMAINS = ("costs", "risk", "regime", "portfolio", "multiple_testing")
FALLBACK = "BLOCK_TRIAL_RESTORE_VERIFIED_BASELINE"


def require(ok, reason):
    if not ok:
        raise ValueError("REFERENCE_" + reason)


def boundary():
    require(
        owner.AUTONOMOUS_CHAMPION_SWAP is False
        and owner.CHAMPION_CHALLENGER_HAS_RUNTIME_AUTHORITY is False
        and owner.CHAMPION_CHALLENGER_CAN_PROMOTE is False
        and owner.PROMOTION_AUTHORITY == "NONE"
        and owner.CHAMPION_CHALLENGER_CAN_SUBMIT_ORDER is False,
        "AUTHORITY",
    )
    return dict(
        scope=SCOPE, authority="NONE", champion_swapped=False, productive_apply_authorized=False
    )


def propose(development, independent, plan, receipt, pair, checks, *, anchors, now):
    """External pins bind the independent decision and the five domain reviews."""
    a = cycle.verified(development, anchors["development"])
    b = cycle.verified(independent, anchors["independent"])
    p = read(pair, anchors["pair"])
    lock.validate_pair(p)
    require(
        a["slot"] == 2
        and b["slot"] == 5
        and p["engine"] == lock.engine()
        and b["pair"] == anchors["pair"]
        and b["question"] == p["question"]
        and b["baseline"] == p["arms"]["baseline"]["sha256"]
        and b["candidate"] == digest(p["arms"]["candidate"])
        and b["currency"] == p["compatibility"]["currency"]
        and b["instrument"] == p["compatibility"]["instrument"],
        "PAIR",
    )
    result = cycle.validate(development, independent, plan, receipt, anchors=anchors, cutoff_ns=now)
    verdict = result["body"]["verdict"]
    status = verdict["body"]["status"] if receipt is not None else "PENDING"
    require(set(checks) == set(anchors["checks"]) <= set(DOMAINS), "DOMAINS")
    findings = {}
    for name, packet in checks.items():
        review = read(packet, anchors["checks"][name])
        require(
            review["domain"] == name
            and review["validation"] == result["sha256"]
            and review["measurement"] == b["source"]
            and review["pair"] == b["pair"]
            and pin(review["evidence"])
            and stamp(review["known_ns"])
            and receipt is not None
            and receipt["known"] <= review["known_ns"] <= now
            and review["status"] in ("PASS", "FAIL", "UNKNOWN")
            and isinstance(review["reason"], str)
            and review["reason"].strip(),
            "REVIEW",
        )
        findings[name] = review["status"]

    outcome = b["observations"]["step18"]
    require(
        outcome["metric"] == "PAIRED_NET_DIFFERENCE" and outcome["unit"] == b["currency"], "METRIC"
    )
    net = cycle.shadow.number(outcome["observed"]) if b["measurable"] else None
    if net is not None:
        paths = b["observations"]["step20"]["paths"]
        base, new = (paths[role] for role in ("baseline", "candidate"))
        require(
            all(arm["terminal"] and not arm["counts"]["GAP"] for arm in (base, new))
            and net == cycle.shadow.number(new["net"]) - cycle.shadow.number(base["net"])
            and (net == 0 or b["observations"]["step21"]["first_execution_difference"] is not None),
            "EFFECT",
        )
    if findings.get("risk") == "FAIL":
        action, reason = "BLOCK", "PROTECTION"
    elif status == "REFUTED" or "FAIL" in findings.values() or (net is not None and net < 0):
        action, reason = "KEEP", "REFUTED_LOSS_OR_FAILED_REVIEW"
    elif (
        status != "CONFIRMED"
        or net is None
        or net == 0
        or any(findings.get(k) != "PASS" for k in DOMAINS)
    ):
        action, reason = "WAIT", "NO_CONFIRMED_IMPROVEMENT"
    else:
        action, reason = "PROPOSE", "CONFIRMED_POSITIVE_PAIRED_NET_AND_REVIEWS"
    return sealed(
        dict(
            **boundary(),
            action=action,
            reason=reason,
            validation=result["sha256"],
            pair=b["pair"],
            issued_ns=now,
            checks=dict(anchors["checks"]),
            excluded_data=[a["data"], b["data"]],
            excluded_series=[cycle.paper.series(x["session"]) for x in (a, b)],
        )
    )


class Rehearsal:
    """One bounded trial. Atomic publication of immutable records under a process lock."""

    def __init__(self, pair, *, trusted_pair, owner_id, now):
        self._pair = read(pair, trusted_pair)
        lock.validate_pair(self._pair)
        require(pin(owner_id) and stamp(now) and self._pair["engine"] == lock.engine(), "INITIAL")
        self._owner = owner_id
        self._mutex = RLock()
        self._records = ()
        self._locked = False
        self._append(
            dict(
                **boundary(),
                instance=uuid4().hex,
                pair=trusted_pair,
                role="baseline",
                event="INITIAL",
                time_ns=now,
                first=None,
                permit=None,
                blocked=False,
            )
        )

    def history(self):
        with self._mutex:
            parent = None
            result = []
            for version, (key, raw) in enumerate(self._records):
                body = read(json.loads(raw), key)
                require(body["version"] == version and body["prior"] == parent, "CHAIN")
                result.append(sealed(body))
                parent = key
            return result

    def _append(self, entry):
        prior = self._records[-1][0] if self._records else None
        body = dict(entry, version=len(self._records), prior=prior)
        raw = encode(sealed(body))
        key = digest(body)
        read(json.loads(raw), key)
        self._records += ((key, raw),)
        return self.snapshot()

    def snapshot(self):
        with self._mutex:
            key, raw = self._records[-1]
            try:
                packet = json.loads(raw)
                state = read(packet, key)
                require(
                    state["version"] == len(self._records) - 1
                    and state["pair"] == digest(self._pair),
                    "CORRUPT",
                )
            except Exception:
                self._locked = True
                raise
            return packet

    @property
    def locked(self):
        with self._mutex:
            return self._locked

    def _current(self, expected, now):
        boundary()
        require(not self._locked, "LOCKED")
        head = self.snapshot()
        if head["sha256"] != expected:
            self._locked = True
            raise ValueError("REFERENCE_VERSION_CONFLICT")
        require(stamp(now) and now > head["body"]["time_ns"], "CLOCK")
        return head["body"]

    def switch(self, proposal, permit, *, trusted_proposal, trusted_permit, expected, now):
        with self._mutex:
            old = self._current(expected, now)
            p = read(proposal, trusted_proposal)
            auth = read(permit, trusted_permit)
            require(
                old["role"] == "baseline"
                and old["first"]
                and not old["blocked"]
                and p["action"] == "PROPOSE"
                and p["reason"] == "CONFIRMED_POSITIVE_PAIRED_NET_AND_REVIEWS"
                and p["champion_swapped"] is False
                and pin(p["validation"])
                and stamp(p["issued_ns"])
                and len(set(p["excluded_data"])) == len(set(p["excluded_series"])) == 2
                and old["first"]["data"] not in p["excluded_data"]
                and cycle.paper.series(old["first"]["session"]) not in p["excluded_series"]
                and p["scope"] == SCOPE
                and p["pair"] == old["pair"]
                and p["authority"] == "NONE"
                and p["productive_apply_authorized"] is False
                and set(p["checks"]) == set(DOMAINS)
                and all(pin(v) for v in p["checks"].values()),
                "PROPOSAL",
            )
            require(
                stamp(auth["issued_ns"])
                and stamp(auth["expires_ns"])
                and max(p["issued_ns"], old["time_ns"])
                < auth["issued_ns"]
                <= now
                < auth["expires_ns"]
                and auth
                == dict(
                    scope=SCOPE,
                    owner=self._owner,
                    proposal=trusted_proposal,
                    from_head=expected,
                    target=digest(self._pair["arms"]["candidate"]),
                    fallback=FALLBACK,
                    issued_ns=auth["issued_ns"],
                    expires_ns=auth["expires_ns"],
                ),
                "PERMIT",
            )
            return self._append(
                dict(
                    old,
                    event="SWITCH",
                    role="candidate",
                    time_ns=now,
                    first=None,
                    permit=trusted_permit,
                    expires_ns=auth["expires_ns"],
                    proposal=trusted_proposal,
                    excluded_data=p["excluded_data"],
                    excluded_series=p["excluded_series"],
                    fallback=expected,
                )
            )

    def _restore(self, state, now, reason):
        require(state["role"] == "candidate", "NO_TRIAL")
        try:
            key, raw = next(item for item in self._records if item[0] == state["fallback"])
            old = read(json.loads(raw), state["fallback"])
            require(
                key == state["fallback"]
                and old["role"] == "baseline"
                and old["first"]
                and old["instance"] == state["instance"]
                and old["pair"] == state["pair"],
                "FALLBACK",
            )
        except Exception:
            self._locked = True
            raise
        return self._append(
            dict(
                state,
                event="ROLLBACK",
                role="baseline",
                blocked=True,
                time_ns=now,
                reason=reason,
                restored=key,
                first=None,
            )
        )

    def rollback(self, report, *, trusted, expected, now):
        with self._mutex:
            state = self._current(expected, now)
            issue = read(report, trusted)
            require(
                issue["head"] == expected
                and issue["reason"] in ("PROTECTION", "LOSS", "INVALID_VERSION")
                and pin(issue["evidence"])
                and stamp(issue["known_ns"])
                and state["time_ns"] <= issue["known_ns"] <= now,
                "INCIDENT",
            )
            return self._restore(dict(state, incident=trusted), now, issue["reason"])

    def first_decision(self, inputs, *, trusted, expected, now):
        """Use only the selected data policy. Failed reads never emit an action."""
        with self._mutex:
            state = self._current(expected, now)
            require(state["first"] is None, "ALREADY_READ")
            if state["role"] == "candidate" and now >= state["expires_ns"]:
                return self._restore(state, now, "EXPIRED")
            try:
                decision = self._consume(state, read(inputs, trusted), now)
            except Exception:
                if state["role"] == "candidate":
                    self._restore(state, now, "READ_FAILED")
                else:
                    self._locked = True
                raise
            return self._append(
                dict(
                    state,
                    event="FIRST_READ",
                    time_ns=now,
                    first=dict(decision, input=trusted, head=expected),
                )
            )

    def _consume(self, state, x, now):
        order = x["order"]
        o = read(order, order["sha256"])
        r = o["registration"]
        s = x["selection"]
        receipt = x["load"]
        loaded = read(receipt, receipt["sha256"])
        bound = lock.bind(order, s, trusted_order=order["sha256"], trusted_selection=s["sha256"])
        role = state["role"]
        arm = self._pair["arms"][role]
        case = x["case"]
        packet = case["packet"]
        forecast = x["forecast"]
        require(
            o["pair"] == self._pair
            and r["scope"] == "ISOLATED_COMPARISON"
            and type(r["slot"]) is int
            and r["slot"] == 2
            and r["baseline"] == digest(self._pair["arms"]["baseline"])
            and r["cutoff_ns"] <= r["completed_ns"] <= r["registered_ns"] < o["sealed_ns"]
            and loaded["authority"] == "NONE"
            and all(
                row["body"]["first"] is None
                or (
                    row["body"]["first"]["data"] != r["data"]
                    and cycle.paper.series(row["body"]["first"]["session"])
                    != cycle.paper.series(loaded["session"])
                )
                for row in self.history()
            )
            and (r["mode"], r["role"]) == lock.SLOTS[2]
            and bound["body"]["status"] == "BOUND"
            and loaded["binding"] == bound["sha256"]
            and loaded["selection"] == s["sha256"]
            and loaded["order"] == order["sha256"]
            and loaded["session"] == s["body"]["session"]
            and loaded["compatibility"] == self._pair["compatibility"]
            and loaded["expires_ns"] == r["expires_ns"]
            and loaded["candidate"] == self._pair["arms"]["candidate"]["experiment"]
            and r["data"] not in state.get("excluded_data", [])
            and cycle.paper.series(loaded["session"]) not in state.get("excluded_series", [])
            and state["time_ns"] < o["sealed_ns"] < s["body"]["start_ns"] <= loaded["loaded_ns"]
            and cycle.shadow.ns(packet["observed"]) <= now < cycle.shadow.ns(case["fill_cutoff"])
            and now <= lock.time_ns(),
            "LOAD",
        )
        guard = x["guard"]
        switch = cycle.shadow.regime.protection(
            digest([order["sha256"], loaded["session"], packet["decision"]]),
            cycle.shadow.ns(packet["observed"]),
            response=guard,
            trusted_response=digest(guard),
        )
        require(
            switch["state"] is True and switch["response"] == "ALLOW" and guard["expires"] >= now,
            "PROTECTION",
        )
        if role == "candidate":
            require(
                forecast is not None
                and cycle.shadow.ns(forecast["training_known_at"]) <= r["cutoff_ns"]
                and cycle.shadow.ns(forecast["frozen_at"]) <= now,
                "FORECAST",
            )
        view = encode(
            dict(policy=json.loads(lock.policy_bytes(role)), experiment=arm["experiment"])
        )
        action = lock.decide(
            view,
            receipt,
            role,
            case,
            forecast,
            trusted_receipt=receipt["sha256"],
            trusted_input=digest(dict(case=case, forecast=forecast, receipt=receipt["sha256"])),
        )
        require(action in ("TURN", "CLOSE"), "ACTION")
        return dict(
            guard=digest(guard),
            data=r["data"],
            order=order["sha256"],
            role=role,
            arm=digest(arm),
            load=receipt["sha256"],
            session=loaded["session"],
            decision=packet["decision"],
            value=forecast["expected_net_quote"] if forecast else None,
            action=action,
        )
