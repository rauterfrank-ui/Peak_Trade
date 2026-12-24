"""Offline-only fork of witnessed Paper paths. No adapter to a host or an order.

One independently pinned plan per session. The signed comparison remains a
prerequisite. Neither the independent tape nor its score is a training label.
"""

from copy import deepcopy
from decimal import Context, Decimal as D, localcontext
import os
from pathlib import Path

from scripts.ops.autonomy_control_v1 import entwicklung, entwicklungsakte as files
from scripts.ops.autonomy_control_v1.papiermodell import Comparison
from scripts.ops.autonomy_control_v1.rollenakte import _once
from src.experiments import double_play_paper_pair_v1 as paper
from src.experiments import double_play_study_frame_v4 as frame
from src.experiments import double_play_training_evidence_v1 as training
from src.experiments.double_play_comparison_lock_v1 import digest, encode, pin, read, sealed, stamp
from src.experiments.double_play_shadow_signal_v1 import ns
from src.ops.nonlive_write_paths_v1 import require_nonlive_write_paths_v1

SCOPE = "OFFLINE_NEURAL_PAPER_V1"


def check(ok, code):
    if not ok:
        raise ValueError("NEURAL_PAPER_" + code)


def _models(p, rule):
    """Rebuild both cohorts. In particular never repurpose B's training window."""
    reference = frame.validate(p, rule)
    c = p["learning"]
    request = deepcopy(p["request"])
    request["economics"]["support_proof"] = dict(spec=reference["spec"])
    body = training.admit(p, request)
    runs = set(body["runs"])
    versions = body["versions"]
    reserved = {str(r["run"]) for r in p["development"]["body"]["completed"].values()}
    reserved.update(row["packets"][0]["session"].split("-")[1] for row in reference["episodes"])
    check(
        not runs.intersection(reserved)
        and not set(body["groups"]).intersection(p["train"]["groups"])
        and body["contract"] == reference["contract"]
        and body["unit"] == reference["unit"]
        and body["horizon"] == reference["horizon"] == 60
        and set(versions) == {"LONG", "SHORT"},
        "PARTITION",
    )
    return reference, c["models"]


class Rehearsal:
    """Independent, prospective decisions and paired offline accounting only."""

    def __init__(self, root, bridge, plan, *, trusted):
        self.root = Path(root)
        require_nonlive_write_paths_v1(self.root)
        files.private(self.root)
        self.review = Comparison(bridge)
        self.plan = read(plan, trusted)
        self.key = trusted
        self.p = deepcopy(bridge.c.p)
        t = self.review.trial
        a = self.plan
        self.regime = a["basis"]["regime"]
        check(
            self.p["originals"]["schema"] == frame.VERSION
            and set(a["parents"]) == {"shadow", "load", "order", "selection", "prior"}
            and set(a["quantities"]) == {"minimum", "maximum", "lot"}
            and all(D(v) > 0 for v in a["quantities"].values())
            and a["scope"] == SCOPE
            and a["authority"] == "NONE"
            and a["trial"] == self.review.key == digest(t)
            and t["target"] == digest(self.p)
            and t["methods"][self.regime] == "network"
            and t["revision"] == a["rule"]["revision"]
            and self.p["rule"] == digest(a["rule"])
            and a["basis"]["order"] == a["parents"]["order"]
            and D(a["minimum_delta"]).is_finite(),
            "PLAN",
        )
        self.auth = frame.mandate(self.p, a["basis"])
        self.reference, self.models = _models(self.p, a["rule"])
        self.parents = a["parents"]
        self.load = self.parents["load"]
        body = read(self.load, self.load["sha256"])
        self.session = body["session"]
        order = read(self.parents["order"], body["order"])
        reg = order["registration"]
        self.cutoff = reg["cutoff_ns"]
        self.loaded = body["loaded_ns"]
        self.data = reg["data"]
        selected = read(self.parents["selection"], body["selection"])
        check(
            selected["session"] == self.session
            and selected["order"] == body["order"]
            and selected["data"] == self.data
            and selected["slot"] == 5
            and order["pair"] == self.p["development"]["body"]["spec"]["pair"]
            and order["pair"]["revision"] == t["revision"]
            and body["candidate"] == order["pair"]["arms"]["candidate"]["experiment"]
            and body["loaded_ns"] >= selected["start_ns"]
            and reg["expires_ns"] == body["expires_ns"],
            "SELECTION",
        )
        check(
            reg["slot"] == 5
            and body["compatibility"] == order["pair"]["compatibility"]
            and body["compatibility"]["spec"] == digest(self.reference["spec"])
            and self.reference["prior"] == self.parents["prior"]
            and self.reference["cutoff_ns"] <= self.cutoff
            and t["issued_ns"] < self.loaded < t["expires_ns"]
            and self.p["validation"]["end_ns"] <= self.cutoff < self.loaded
            and all(
                v["body"]["known_ns"] < self.cutoff
                for v in self.models["body"]["versions"].values()
            )
            and self.session not in self.review.fallback,
            "LOAD",
        )
        check(
            self.session not in {e["packets"][0]["session"] for e in self.reference["episodes"]}
            and not any(
                self.session == f"scheduled-{run}-s5" for run in self.models["body"]["runs"]
            ),
            "REUSE",
        )
        self.method = "network"
        self.lineage = []
        previous = a["previous"]
        if previous is not None:
            check(pin(previous), "PARENT")
            last = read(files.packet(self.root / (previous + ".outcome")), previous)
            self.lineage = last["lineage"]
            check(
                last["scope"] == SCOPE
                and last["models"] == t["models"]
                and last["trial"] == a["trial"]
                and last["regime"] == self.regime
                and last["minimum_delta"] == a["minimum_delta"]
                and last["known_ns"] < self.loaded
                and last["training_allowed"] is False
                and last["next_method"] in ("network", frame.METHOD),
                "PARENT",
            )
            self.method = last["next_method"]
        check(all(self.session != s and self.data != d for s, d in self.lineage), "REUSE")
        self.address = digest([SCOPE, a["trial"], self.session])
        self._binding = self._state()
        self.checkpoint()
        # A reviewed parent can have only one successor in this trial and regime.
        edge = digest([SCOPE, a["trial"], self.regime, a["previous"]])
        _once(self.root, edge + ".successor", dict(plan=self.key, session=self.session))
        _once(self.root, self.address + ".plan", plan)
        _once(self.root, self.models["sha256"] + ".model", self.models)

    def _state(self):
        return digest(
            [
                self.method,
                self.lineage,
                self.regime,
                self.session,
                self.data,
                self.loaded,
                self.cutoff,
                self.reference,
                self.models,
                self.auth,
                self.address,
            ]
        )

    def checkpoint(self):
        files.private(self.root)
        check(self._state() == self._binding, "STATE")
        check(
            digest(self.plan) == self.key
            and self.review.current()
            and digest(self.review.trial) == self.review.key
            and self.review.trial["models"] == self.models["sha256"]
            and self.review.trial["target"] == digest(self.p),
            "APPROVAL",
        )

    def _infer(self, events, policy):
        """Use only the prefix up to this EXIT. Guards and accounting consume one quote."""
        old = "0"
        due = self.plan["terms"]["funding_due"]
        paused = False
        trace = []
        model = files.packet(self.root / (self.models["sha256"] + ".model"))
        check(encode(model) == encode(self.models), "WEIGHTS")
        rules = self.plan["rule"]
        for i, event in enumerate(events):
            if event["funding"]:
                funding = event["funding"]
                check(
                    abs(D(funding["realized_rate"])) <= D(rules["max_rate"])
                    and 0 < D(funding["preceding_mark"]) <= D(rules["max_mark"])
                    and sum(row["funding"] is not None for row in events[: i + 1])
                    <= rules["max_settlements"],
                    "FUNDING",
                )
                due = funding["next"]
            kind = event["kind"]
            if kind in ("OPEN", "HOLD", "EXIT"):
                original = D(old if kind == "HOLD" else event["target"])
                check(
                    "baseline" in event["guards"]
                    and paper.permitted(event, "baseline", D(old), original),
                    "CONTROL_VETO",
                )
                if "candidate" in event["guards"]:
                    target = original
                    if (
                        kind == "EXIT"
                        and event.get("forecast") is not None
                        and D(event["forecast"]["expected_net_quote"]) <= 0
                    ):
                        target = D(0)
                    check(paper.permitted(event, "candidate", D(old), target), "VETO")
                else:
                    check(kind != "OPEN" and bool(trace), "MISSING_GUARD")
            if kind == "OPEN":
                old = event["target"]
            if kind == "HOLD" and not paused:
                event["guards"] = frame._guards(
                    self.auth, rules, event, dict(quantities=self.plan["quantities"]), old, False
                )
            if kind != "EXIT":
                continue
            if paused:
                event["forecast"] = None
                old = event["target"]
                continue
            known = event["known"]
            target = event["target"]
            check(
                self.loaded
                < ns(known)
                < ns(event["at"])
                < min(
                    ns(due),
                    rules["through_ns"],
                    self.review.trial["expires_ns"],
                    self.load["body"]["expires_ns"],
                )
                and ns(event["at"]) - min(ns(event[k]) for k in ("book_time", "mark_time"))
                <= rules["fresh_ns"]
                and len(trace) < rules["max_exits"]
                and 0 < D(event["mark"]) <= D(rules["max_mark"])
                and all(
                    D(rules["low"]) <= D(level[0]) <= D(rules["high"]) and D(level[1]) > 0
                    for side in ("asks", "bids")
                    for level in event["book"][side]
                ),
                "SCOPE",
            )
            snap = dict(
                raw=dict(mark=[dict(markPx=event["mark"])], book=[event["book"]]),
                quantities=self.plan["quantities"],
            )
            f = frame.forecast(
                self.reference, kind, old, event["decision"], target, snap, known, due, self.load
            )
            detail = dict(
                method=policy,
                decision=event["decision"],
                source=event["source"],
                side="LONG" if D(target) > 0 else "SHORT",
                known=known,
                reference=f["expected_net_quote"],
            )
            if policy == "network":
                pred = training.forecast(
                    model, event, self.regime, ns(known), prefix=events[: i + 1]
                )
                check(pred["status"] == "FROZEN", "HISTORY")
                version = model["body"]["versions"][pred["side"]]
                check(
                    version["sha256"] == pred["prediction"]["version"]
                    and pred["side"] == detail["side"],
                    "VERSION",
                )
                f = dict(
                    f,
                    expected_net_quote=pred["expected_net_quote"]["network"],
                    training_known_at=frame._unix(version["body"]["known_ns"]),
                )
                detail.update(
                    version=version["sha256"],
                    weights=digest(version["body"]["network"]),
                    feature=pred["prediction"]["feature"],
                    prediction=digest(pred),
                )
            event["forecast"] = f
            event["guards"] = frame._guards(
                self.auth, rules, dict(event, forecast=f), snap, old, False
            )
            trace.append(
                dict(detail, quote=f["expected_net_quote"], guards=digest(event["guards"]))
            )
            paused = D(f["expected_net_quote"]) <= 0
            old = target
        return trace

    def _decision(self, prefix):
        check(
            prefix
            and prefix[0]["kind"] == "OPEN"
            and prefix[-1]["kind"] == "EXIT"
            and all(v["kind"] in ("EXIT", "HOLD") for v in prefix[1:]),
            "PREFIX",
        )
        histories = {}
        for method in (frame.METHOD, "network"):
            histories[method] = self._infer(deepcopy(prefix), method)
        chosen = histories[self.method]
        check(chosen, "CHOICE")
        if chosen[-1]["decision"] == prefix[-1]["decision"]:
            active = chosen[-1]
            choice = "TURN" if D(active["quote"]) > 0 else "CLOSE"
        else:
            active = None
            choice = "PAUSED"
        return sealed(
            dict(
                plan=self.key,
                session=self.session,
                prefix=digest(prefix),
                choice=choice,
                active=active,
                previous=self.plan["previous"],
                method=self.method,
                history=histories,
                authority="NONE",
            )
        )

    def freeze(self, prefix, *, trusted_prefix):
        """Persist the prospective read before a fill and before receiving any outcome."""
        self.checkpoint()
        check(digest(prefix) == trusted_prefix, "SOURCE")
        index = sum(v["kind"] == "EXIT" for v in prefix)
        name = self.address + f"-{index}.decision"
        if index > 1:
            previous = max(i for i, v in enumerate(prefix[:-1]) if v["kind"] == "EXIT")
            prior = files.packet(self.root / (self.address + f"-{index - 1}.decision"))
            check(prior == self._decision(prefix[: previous + 1]), "PREVIOUS")
        result = self._decision(prefix)
        if os.path.lexists(self.root / name):
            check(files.packet(self.root / name) == result, "CONFLICT")
            return result
        event = prefix[-1]
        check(not os.path.lexists(self.root / (self.address + ".result")), "CLOSED")
        self.checkpoint()
        check(ns(event["known"]) <= paper.lock.time_ns() < ns(event["at"]), "LATE")
        _once(self.root, name, result)
        return result

    def settle(self, tape, *, trusted_tape):
        self.checkpoint()
        check(pin(trusted_tape), "TAPE")
        events = read(tape, trusted_tape)["events"]
        decisions = []
        choices = []
        for i, event in enumerate(events):
            if event["kind"] == "EXIT":
                row = files.packet(self.root / (self.address + f"-{len(decisions) + 1}.decision"))
                check(encode(row) == encode(self._decision(events[: i + 1])), "READBACK")
                decisions.append(row["sha256"])
                choices.append((event["decision"], row["body"]["choice"]))
        check(
            decisions
            and not os.path.lexists(self.root / (self.address + f"-{len(decisions) + 1}.decision")),
            "MISSING",
        )
        terms = self.plan["terms"]
        contract = entwicklung.contract(self.reference["spec"])
        accounts = {}
        for method in (frame.METHOD, "network"):
            inputs = deepcopy(self.parents)
            body = read(tape, trusted_tape)
            trace = self._infer(body["events"], method)
            inputs["tape"] = sealed(body)
            anchors = {k: v["sha256"] for k, v in inputs.items()}
            with localcontext(Context()):
                admitted = paper._admit(
                    inputs,
                    anchors,
                    contract,
                    terms,
                    development_shadow=self.reference["prior"]["body"]["shadow"],
                )
                result = paper._accounts(inputs, anchors, contract, terms, admitted)
            outcome = result["body"]
            arm = outcome["arms"]["candidate"]
            check(
                outcome["status"] == "PAIRED"
                and outcome["slot"] == 5
                and outcome["session"] == self.session
                and all(
                    v["counts"][k] == 0
                    for v in outcome["arms"].values()
                    for k in ("NO_FILL", "BLOCKED", "GAP")
                )
                and [
                    (v["decision"], v["read_net_quote"])
                    for v in arm["events"]
                    if v["read_net_quote"] is not None
                ]
                == [(v["decision"], v["quote"]) for v in trace],
                "ACCOUNT",
            )
            if method == self.method:
                check(
                    [
                        (v["decision"], v["action"])
                        for v, e in zip(arm["events"], events, strict=True)
                        if e["kind"] == "EXIT"
                    ]
                    == choices,
                    "CONSUMPTION",
                )
            accounts[method] = result

        def account(k, role):
            return D(accounts[k]["body"]["arms"][role]["net"])

        check(account("network", "baseline") == account(frame.METHOD, "baseline"), "CONTROL")
        with localcontext(Context()):
            delta = account("network", "candidate") - account(frame.METHOD, "candidate")
        self.checkpoint()
        known = tape["body"]["completed_ns"]
        check(stamp(known) and known < self.review.trial["expires_ns"], "TIME")
        next_method = self.method if delta >= D(self.plan["minimum_delta"]) else frame.METHOD
        outcome = sealed(
            dict(
                scope=SCOPE,
                plan=self.key,
                trial=self.review.key,
                session=self.session,
                models=self.models["sha256"],
                regime=self.regime,
                tape=trusted_tape,
                previous=self.plan["previous"],
                decisions=decisions,
                accounts=accounts,
                consumed=accounts[self.method]["sha256"],
                delta=str(delta),
                minimum_delta=self.plan["minimum_delta"],
                known_ns=known,
                next_method=next_method,
                lineage=[*self.lineage, [self.session, self.data]],
                authority="NONE",
                training_allowed=False,
                productive_apply_authorized=False,
            )
        )
        _once(self.root, self.address + ".result", outcome)
        self.checkpoint()
        _once(self.root, outcome["sha256"] + ".outcome", outcome)
        return outcome
