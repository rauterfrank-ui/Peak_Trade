"""One independently authorized comparison against the continuous TURN account.

This reader has no order, sizing, model-store or grant interface. The old account
remains the control throughout. Never join parts of different measured paths.
"""

from copy import deepcopy
from fractions import Fraction
import json
from src.experiments import double_play_model_selection_v1 as selection
from src.experiments import double_play_research_v1 as research
from src.experiments import double_play_study_control_v1 as study
from src.experiments import double_play_economic_loop_v1 as loop
from src.experiments.double_play_comparison_lock_v1 import digest, read, pin
from src.experiments.double_play_study_sources_v1 import raw
from scripts.ops.scheduled_test_slots_v1.journal import require


class Comparison:
    def __init__(self, bridge):
        self.bridge = bridge
        self.observed = {}
        self.fallback = set()
        self.c = bridge.c
        self.key = self.c.cfg["paper_trial"]
        require(pin(self.key), "TRIAL_KEY")
        self.trial = self.c.directory.get("paper_trials", self.key)
        t = self.trial
        require(
            digest(t) == self.key
            and t["scope"] == "PAPER_COUNTERFACTUAL"
            and t["target"] == self.c.key != t["study"]
            and t["control"] == "TURN"
            and t["revision"] == self.c.cfg["revision"],
            "TRIAL_SCOPE",
        )
        old, report, at = loop._study_report(
            self.c.root, expected=t["head"], trusted_program=t["study"], directory=self.c.directory
        )
        body = read(report, t["report"])
        prior = old["learning"]["predecessor"]
        active = self.c.p
        require(
            body["disposition"] == "REPLICATED"
            and body["study"] == t["study"]
            and body["winners"] == prior["by_regime"] == t["methods"]
            and set(t["methods"]) == set(active["request"]["regimes"])
            and t["models"]
            == old["learning"]["models"]["sha256"]
            == prior["models"]
            == active["learning"]["models"]["sha256"]
            and research.policy_id(old["request"]) == research.policy_id(active["request"])
            and old["source"] == active["source"]
            and old["family"] != active["family"]
            and at < t["issued_ns"] < active["calendar"][0]["shadow"]["start_ns"] < t["expires_ns"],
            "TRIAL_REPLICATION",
        )
        research.fresh(old, active)
        holds = research.evidence.holds(body)
        require("NO_MODEL_WINNER" not in holds, "TRIAL_NO_MODEL_WINNER")
        require("UNPAIRED_DIRECTIONS" not in holds, "TRIAL_EXPOSURE")
        exposure = {
            (x["regime"], x["side"]) for x in body["outcomes"]["paired_exposures"] if x["count"] > 0
        }
        require(
            all(t["methods"].values())
            and all(
                (regime, side) in exposure for regime in t["methods"] for side in ("LONG", "SHORT")
            ),
            "TRIAL_EXPOSURE",
        )

    def current(self):
        try:
            t = self.c.directory.get("paper_trials", self.key)
            return (
                t == self.trial
                and self.c.directory.checkpoint(self.key) == self.key
                and t["issued_ns"] <= study.registration.time_ns() < t["expires_ns"]
            )
        except (ValueError, TypeError, OSError, KeyError):
            return False

    def observe(self, ack, decision):
        ctx = ack["context"]
        session = ctx["selection"]["body"]["session"]
        forecast = ctx["predictions"][decision]
        name = self.trial["methods"][ctx["regime"]]
        allowed = (
            session not in self.fallback
            and self.current()
            and forecast["status"] == "FROZEN"
            and forecast["models"] == self.trial["models"]
        )
        choice = forecast.get("choices", {}).get(name) if allowed else None
        use = choice in ("TURN", "CLOSE")
        result = dict(
            approval=self.key,
            session=session,
            head=ack["head"],
            decision=decision,
            forecast=digest(forecast),
            models=self.trial["models"],
            method=name if use else None,
            control="TURN",
            choice=choice if use else "TURN",
            authority="NONE",
            status="CONSUMED" if use else "FALLBACK",
        )
        # A local mailbox file alone cannot prove use. Retain the exact pre-fill
        # input until the signed comparison is read back, including every fallback.
        record = (deepcopy(forecast), digest(result))
        observations = self.observed.setdefault(session, {})
        require(observations.setdefault(decision, record) == record, "TRIAL_REUSE")
        if not use:
            self.fallback.add(session)
        self.bridge.request("consumption", digest([session, decision]), result)
        return result

    def settle(self, session):
        with study.store.reader(self.c.root) as db:
            rows = [r for r in selection.history(db, self.c.key) if r["session"] == session]
        require(len(rows) == 1, "TRIAL_ROW")
        row = rows[0]
        facts = self.c.directory.get("reviews", row["report"])
        require(
            facts["study"] == self.c.key
            and facts["report"] == row["report"]
            and facts["comparison"] == row,
            "TRIAL_REVIEW",
        )
        return self.compare(row)

    def compare(self, row):
        session = row["session"]
        observed = []
        forecasts = []
        original = self.observed.get(session, {})
        require(list(original) == row["decisions"], "TRIAL_SEQUENCE")
        for decision in row["decisions"]:
            key = digest([session, decision])
            address = digest([self.c.key, "consumption", key])
            data = json.loads(raw(self.bridge.folder / "consumption" / (address + ".json")))
            value = data["value"]
            require(
                data
                == dict(
                    study=self.c.key,
                    trust=self.c.directory.identity,
                    kind="consumption",
                    key=key,
                    value=value,
                )
                and value["approval"] == self.key
                and value["decision"] == decision
                and value["session"] == session
                and value["models"] == row["models"] == self.trial["models"],
                "TRIAL_INPUT",
            )
            forecast, pinned = original[decision]
            require(
                pinned == digest(value) and value["forecast"] == digest(forecast),
                "TRIAL_CONSUMPTION",
            )
            forecasts.append(forecast)
            observed.append(value)
        require(
            row["forecast"] == digest(forecasts[0] if len(forecasts) == 1 else forecasts),
            "TRIAL_FORECAST",
        )
        name = self.trial["methods"][row["regime"]]
        result = dict(
            approval=self.key,
            report=row["report"],
            session=session,
            status="NO_COMPARISON",
            inputs=digest(observed),
            authority="NONE",
        )
        if (
            observed
            and session not in self.fallback
            and self.current()
            and row["status"] == "PAIRED"
            and all(v["method"] == name and v["status"] == "CONSUMED" for v in observed)
        ):
            outcome = row["observations"][name]
            if (
                selection._follow([v["choice"] for v in observed]) == outcome["path"]
                and outcome["terminal_net"] is not None
            ):
                require(
                    outcome["choice"] in ("CLOSE", "TURN")
                    and outcome["terminal_net"] == row["accounts"][outcome["choice"]],
                    "TRIAL_ACCOUNT",
                )
                result.update(
                    status="PAIRED",
                    method=name,
                    turn_net=row["accounts"]["TURN"],
                    net=outcome["terminal_net"],
                    delta=str(
                        Fraction(outcome["terminal_net"]) - Fraction(row["accounts"]["TURN"])
                    ),
                )
        self.bridge.request("comparison", digest([self.key, session]), result)
        return result
