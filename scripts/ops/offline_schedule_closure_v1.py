"""Close one private five-role case from independent originals. No research or apply."""

from dataclasses import dataclass, replace
import os
from pathlib import Path

from scripts.ops import offline_schedule_execution_v1 as execution
from scripts.ops.run_integrated_paper_shadow_observation_wallclock_session_v1 import (
    reverify_shadow_outcome_receipt_v1,
)
from scripts.ops.scheduled_test_slots_v1.shadow_evidence import shadow_evidence

s, h, cycle = execution.s, execution.h, execution.cycle
roles, intake = execution.roles, execution.intake
_read, _check = execution._read, s._check


def _source(db, run, slot, item):
    if slot in (2, 5):
        # _select already rebuilt all closed episodes from the original account.
        return item["digest"]
    folder = h._safe(intake._research_paths()[1], f"{run.session(slot)}/{item['review_key']}")
    receipt = reverify_shadow_outcome_receipt_v1(
        evidence_root=shadow_evidence(
            db.root / run.session(slot), slot, manifest_digest=item["manifest_digest"]
        ),
        o4_mark_archive=h._safe(folder, "o4"),
        outcome_receipt=intake.review._regular(h._safe(folder, "outcome.json")),
    )
    decision = receipt["shadow_decision"]
    market = receipt["market_observation"]
    request = market["request"]
    end = roles._ns(item["measurement_end"])
    _check(
        decision["session_id"] == run.session(slot)
        and decision["repository_sha"] == run.sha
        and decision["shadow_manifest_sha256"] == item["manifest_digest"]
        and decision["decision_event_ref"] == item["decision_ref"]
        and decision["decision_semantic_digest"] == item["decision_digest"]
        and decision["decision_input_digest"] == item["input_digest"]
        and request["horizon_start_time_utc"] == item["measurement_start"]
        and request["n_bars"] == 2
        and request["max_end_age_seconds"] == intake._MAX_END_AGE_SECONDS
        and end
        <= roles._ns(market["evaluated_at_utc"])
        <= min(roles._clock(), end + intake._MAX_END_AGE_SECONDS * cycle.NS),
        "RETURN_WINDOW",
    )
    return receipt["exact_content_digest"]


@dataclass(frozen=True)
class _Review:
    batch: execution._Round
    owner: execution.custody.PublicCustody
    key: str
    root: Path
    vault: Path

    def guard(self):
        self.owner._guard(self.batch.receiver)
        self.batch._guard()
        _check(s.dg(_read(self.owner.root, "policy.json")) == self.owner.anchor, "RETURN_OWNER")

    def originals(self):
        """Rebuild the four expected response digests without using Receiver.response."""
        self.guard()
        run = self.batch.run
        db = s._receiver(intake)
        report = intake.review.prepare(db.root.parent, run.sha, self.batch.approval, run)
        _check(
            report["run_id"] == run.id
            and report["revision"] == run.sha
            and report["authority"] == "NONE"
            and report["slots"]["3"]["status"] == "NOT_REQUESTED",
            "RETURN_SERIES",
        )
        case = self.batch._case(self.root)
        _check(_read(self.root, "execution.json") == case, "RETURN_EXECUTION")
        proofs, answers = {}, {}
        for slot in roles._slots:
            s._guard(self.batch.worker.source.veto)
            binding, observe = self.batch._binding(slot)
            task = binding["schedule_task"]
            journal = cycle._receipt(db, run, slot)
            _check(journal and s.pin(task) and task not in proofs, "RETURN_TASK")
            note = _read(self.root, f"launched-{slot}.json")
            accepted = _read(self.root, f"accepted-{slot}.json")
            bound = _read(self.root, f"bound-{slot}.json")
            prepared = _read(self.root, f"confirmed-prepare-{slot}.json")
            observed = _read(self.root, f"confirmed-observe-{slot}.json")
            # Use the same ns projection as the journal proof, without a second float conversion.
            _check(
                accepted["task"] == task
                and bound["binding"] == s.dg(binding)
                and note == _read(self.root, f"entry-{slot}.json")
                and note["case"] == s.dg(case)
                and observed["request"] == observe == note["observe"]
                and all(s.stamp(x) for x in (note["at_ns"], observed["known_ns"]))
                and journal["known_ns"]
                <= accepted["accepted_ns"]
                <= prepared["known_ns"]
                <= bound["bound_ns"]
                <= note["at_ns"]
                <= observed["known_ns"]
                <= journal["last_ns"]
                <= roles._clock(),
                "RETURN_CLOCK",
            )
            row = report["slots"][str(slot)]
            _check(
                row["status"]
                == ("O4_DUE_UNVERIFIED" if slot in (1, 4) else "CLOSED_EPISODES_FOR_REVIEW")
                and row["job_state"] == "RETURNED"
                and row["session"] == run.session(slot)
                and row["surface"] == s.journal.SURFACES[slot]
                and row["initial_selection"] == binding["config"]["n5_source"]["selection_digest"]
                and (row["native"], row["instrument"]) == (case["native"], case["instrument"]),
                "RETURN_ORIGINAL",
            )
            _, item, keys = roles._select(intake, run, slot, row, note["at_ns"], journal["last_ns"])
            source = _source(db, run, slot, item)
            expected = s.sealed(dict(task=task, row=row, authority="NONE"))
            packet = _read(self.root, f"response-{slot}.json")
            _check(s.pin(source) and s.dg(packet) == s.dg(expected), "RETURN_MISMATCH")
            answers[str(slot)] = dict(
                task=task, response=expected["sha256"], session=run.session(slot)
            )
            proofs[task] = dict(
                **answers[str(slot)],
                slot=slot,
                source=source,
                journal=journal["evidence"],
                selected=item["review_key"],
                keys=keys,
                launch=s.dg(note),
                prepared=s.dg(prepared),
                observed=s.dg(observed),
                accepted_ns=accepted["accepted_ns"],
                bound=bound,
            )
        summary = dict(
            case=s.dg(case), answers=answers, unstarted=[], unresolved=[], authority="NONE"
        )
        _check(s.dg(_read(self.root, "responses.json")) == s.dg(summary), "RETURN_SUMMARY")
        self.guard()
        return dict(
            schema="schedule_role_witness.v1",
            anchor=self.owner.anchor,
            request=self.key,
            run=run.identity(),
            attempt=run.attempt,
            report=s.dg(summary),
            tasks=proofs,
            authority="NONE",
        )

    def collect(self, worker, appointment, signal, after_close=None):
        root, vault = self.root, self.vault
        run, veto = self.batch.run, worker._veto
        proof = self.originals()
        pin = s.dg(proof)
        final = h._safe(root, "complete.json")
        closed = h._safe(vault, "closed.json")
        witness = h._safe(vault, "answers.json")
        marker = h._safe(root, "checked.json")
        saved = final.exists() or any(root.glob("return-*.json"))
        if closed.exists():
            _check(final.exists(), "RETURN_COMPLETE_LOST")
            _check(
                _read(vault, closed.name)
                == dict(witness=pin, complete=s.dg(_read(root, final.name))),
                "RETURN_CHANGED",
            )
        _check(not saved or marker.exists(), "RETURN_MARKER_LOST")
        _check(not marker.exists() or witness.exists(), "RETURN_WITNESS_LOST")
        if witness.exists():
            _check(s.dg(_read(vault, witness.name)) == pin, "RETURN_WITNESS_CHANGED")
        else:
            roles._save(vault, witness.name, proof, veto)
        self.guard()
        roles._save(root, marker.name, dict(request=self.key, witness=pin, authority="NONE"), veto)

        def read_pin(task):
            self.guard()
            original = _read(vault, witness.name)
            _check(s.dg(original) == pin and task in original["tasks"], "RETURN_PIN")
            entry = original["tasks"][task]
            packet = _read(root, f"response-{entry['slot']}.json")
            _check(s.read(packet, entry["response"])["task"] == task, "RETURN_PARENT")
            return entry["response"]

        for entry in proof["tasks"].values():
            name = f"return-{entry['slot']}.json"
            if final.exists() or h._safe(root, name).exists():
                result = _read(root, name)
                path = h._safe(worker.learning, f"{entry['session']}/{entry['selected']}")
                _check(
                    s.dg(_read(path, "admitted.json")) == result["admission"],
                    "RETURN_ADMISSION_LOST",
                )
                intake.review._regular(h._safe(path, "first-observed.json"))
                _check(h._safe(path, "ledger").is_dir(), "RETURN_LEDGER_LOST")

        def verify(complete):
            _check(s.dg(self.originals()) == pin, "RETURN_CHANGED")
            _check(
                _read(root, marker.name) == dict(request=self.key, witness=pin, authority="NONE"),
                "RETURN_MARKER",
            )
            for task, entry in proof["tasks"].items():
                slot = entry["slot"]
                result = complete["returns"][str(slot)]
                path = h._safe(worker.learning, f"{entry['session']}/{entry['selected']}")
                admitted = _read(path, "admitted.json")
                _check(
                    result == _read(root, f"return-{slot}.json")
                    and result["task"] == task
                    and result["reply"] == read_pin(task)
                    and all(
                        result[name] == entry[name]
                        for name in (
                            "source",
                            "selected",
                            "journal",
                            "keys",
                            "accepted_ns",
                            "bound",
                        )
                    )
                    and result["admission"] == s.dg(admitted)
                    and admitted["binding"] == _read(path, "first-observed.json")
                    and admitted["binding"]["source_digest"] == entry["source"]
                    and admitted["binding"]["decision"] == result["decision"]
                    and admitted["learning_evidence"]["content_hash"]
                    == result["evidence"]
                    == admitted["optimization_admission"]["learning_evidence_digest"]
                    and admitted["optimization_admission"]["status"]
                    == intake.STATUS_ACCEPTED_OFFLINE_RESEARCH_INPUT
                    and h._safe(path, "ledger").is_dir(),
                    "RETURN_READBACK",
                )
            if closed.exists():
                _check(
                    _read(vault, closed.name) == dict(witness=pin, complete=s.dg(complete)),
                    "RETURN_CLOSED",
                )
            self.guard()
            return s.dg(complete)

        def resolve(actual, request):
            _check(actual == run and request["sha256"] == self.key, "RETURN_REQUEST")
            return replace(self.batch.worker, read_pin=read_pin)

        readers = replace(worker.readers, episode=cycle.ScheduledPublic(resolve), veto=veto)
        path = h._safe(worker.receiver, f"s4-calendar/{appointment['term']}.json")
        result = cycle._public_step(path, appointment, signal, readers, verify_returns=verify)
        self.guard()
        if result["status"] == "WAIT_ROLES":
            _check(set(result["pending"].values()) == {"WAIT_JOURNAL"}, "RETURN_PENDING")
            return dict(
                result,
                wake=execution.signals.service._utc((roles._clock() // cycle.NS + 1) * cycle.NS),
            )
        complete = result["complete"]
        digest = s.dg(complete)
        roles._save(vault, closed.name, dict(witness=pin, complete=digest), veto)
        self.guard()
        slot = appointment["design"]["body"]["slot"]
        receipt = cycle._result(
            "ROLES_RECEIVED",
            complete=digest,
            witness=pin,
            slot=slot,
            selected=complete["returns"][str(slot)]["selected"],
            run=run.id,
            attempt=run.attempt,
        )

        if after_close is None:
            return receipt
        # A later cycle readback needs the same independent response reader.
        group = replace(self.batch.worker, read_pin=read_pin).group()
        signal = dict(
            signal, public_link=s.sealed(_read(path.parent / appointment["term"], "public.json"))
        )
        return after_close(
            self, appointment, signal, result, replace(readers, episode=group), receipt
        )


class RoleClosure(execution.RoleExecution):
    """The same explicit poll/drive as execution, ending at the four-role readback."""

    _after_close = None

    def _day(self, worker, paths, pins, key, copy_pin):
        owner = self.handoff.read_pin
        _check(s.pin(key), "RETURN_KEY")
        vault = h._safe(owner.root, key)
        folder = h._safe(worker.receiver, f"s4-calendar/{pins['term']}")
        delivery = _read(folder, "delivery.json")
        _check(delivery["request"] == key and s.stamp(delivery["run"]), "RETURN_DELIVERY")
        root = h._safe(worker.receiver, f"receiver/s4-roles/{delivery['run']}")
        if not h._safe(root, "responses.json").exists():
            _check(
                not h._safe(vault, "answers.json").exists()
                and not h._safe(root, "checked.json").exists(),
                "RETURN_LOST",
            )
            state = super()._day(worker, paths, pins, key, copy_pin)
            if state["status"] != "RESPONSES_READY":
                return state
        stop = worker.readers.veto
        worker = replace(
            worker,
            readers=replace(
                worker.readers,
                veto=lambda: stop() is not False or os.path.lexists(owner.root / "PAUSE"),
            ),
        )
        with (
            intake.exclusive_v1(h._safe(worker.receiver, "s4-execution.lock")),
            s.offline_copy(worker.receiver, worker.learning),
            intake.exclusive_v1(h._safe(worker.receiver, "s4-worker.lock")),
        ):
            s._guard(worker._veto)
            appointment = execution.signals.service.flow.read_booking(
                worker.receiver, readers=worker.readers, **pins
            )
            signal = worker._poll(appointment)
            _check(signal is not None, "RETURN_SIGNAL")
            run, *_ = s._signal(appointment["design"], appointment["design_pin"], signal["proof"])
            request = _read(folder, "request.json")
            _check(
                run.id == delivery["run"]
                and run.attempt == delivery["attempt"]
                and s.dg(request) == key,
                "RETURN_RUN",
            )
            selected = self.handoff._resolve(
                worker, paths, key, copy_pin, run, s.sealed(request), []
            )
            _check(selected is not None, "RETURN_PUBLIC")
            selected = replace(selected, source=replace(selected.source, approval=self.approval))
            batch = execution._Round(worker, selected, self.approval)
            with intake.exclusive_v1(h._safe(owner.root, "witness.lock")):
                return _Review(batch, owner, key, root, vault).collect(
                    worker, appointment, signal, self._after_close
                )
