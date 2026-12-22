"""Independent signed source records. Requests are selectors, never market evidence."""

from scripts.ops.scheduled_test_slots_v1.journal import require
from src.experiments import double_play_study_control_v1 as study
from src.experiments import double_play_study_peer_v1 as peer
from src.experiments import double_play_study_sources_v1 as sources
from src.experiments import double_play_study_paper_v1 as paper
from src.experiments.double_play_comparison_lock_v1 import digest, sealed, read, stamp, encode
from src.experiments import double_play_study_originals_v2 as originals

address = originals.address


def publish(c, head, kind, session, data, known_ns, signer, *, assignment=None):
    """Called by the independent feed with its own selection, shadow or decision record."""
    require(
        kind in ("selection", "shadow", "frame")
        and stamp(known_ns)
        and known_ns <= study.registration.time_ns(),
        "STUDY_SOURCE",
    )
    key = address(c.key, head, kind)
    value = dict(
        study=c.key,
        head=head,
        kind=kind,
        revision=c.cfg["revision"],
        session=session,
        data=data,
        known_ns=known_ns,
    )
    ack = c.snapshot()
    require(
        ack and ack["head"] == head and ack["task"] and ack["task"]["due"], "STUDY_ORIGINAL_HEAD"
    )
    value["scope"] = originals.scope(c.p, ack["task"], c.directory.identity)
    if kind == "selection":
        require(assignment is not None, "STUDY_ORIGINAL_ASSIGNMENT")
        value["assignment"] = assignment
    packet = c.directory.wrap("originals", key, value, signer)
    require(
        len(encode(packet)) <= originals.limits(c.p)["packet_bytes"], "STUDY_ORIGINAL_PACKET_BYTES"
    )
    peer.publish(c.directory.owner / "originals", key, packet)


class Archive:
    def __init__(self, campaign):
        self.c = campaign

    def __call__(self, kind, head, request):
        c = self.c
        original = "frame" if kind == "producer" else kind
        row = originals.row_for(c.directory, c.key, head, original, c.p, optional=True)
        if row is None:
            return None
        ack = c.snapshot()
        require(
            ack and ack["head"] == head and ack["task"] and ack["task"]["due"],
            "STUDY_ORIGINAL_HEAD",
        )
        ctx = ack["context"]
        task = ack["task"]
        known = row["known_ns"]
        now = study.registration.time_ns()
        require(
            row["scope"] == originals.scope(c.p, task, c.directory.identity)
            and row["study"] == c.key
            and row["revision"] == c.cfg["revision"]
            and row["head"] == head
            and row["kind"] == original
            and stamp(known)
            and task["start_ns"] <= known <= now < task["end_ns"],
            "STUDY_ORIGINAL_SCOPE",
        )
        data = row["data"]
        if kind == "selection":
            s = data["selection"]
            selection = read(s, s["sha256"])
            originals.assignment(
                row["assignment"],
                row["session"],
                task["slot"],
                row["revision"],
                selection["selected_ns"],
            )
            require(
                task["step"] in ("SHADOW_BIND", "PAPER_BIND")
                and selection["slot"] == task["slot"]
                and selection["session"] == row["session"] == request["session"]
                and row["assignment"] == request["config"]
                and request["config"]["native_instrument_id"] == c.p["request"]["instrument"]
                and request["study"] == c.key
                and request["reservation"]["block"] == task["block"]
                and request["reservation"]["window"] == digest(task["window"]),
                "STUDY_ORIGINAL_SELECTION",
            )
        else:
            session = ctx["selection"]["body"]["session"]
            require(row["session"] == session, "STUDY_ORIGINAL_SESSION")
            if kind == "shadow":
                require(
                    task["step"] in ("SHADOW_COMMIT", "SHADOW_OUTCOME")
                    and request == dict(task=task, session=session, head=head),
                    "STUDY_ORIGINAL_SHADOW",
                )
            else:
                require(
                    task["step"] == "PAPER_EVENT" and original == "frame", "STUDY_ORIGINAL_STAGE"
                )
                frame = data["model"]
                ref = data["ref"]
                require(
                    ref["session"] == session
                    and sources.reference(
                        c.directory.receiver, session, ref["capture"], funding=ref.get("funding")
                    )
                    == ref,
                    "STUDY_ORIGINAL_REFERENCE",
                )
                snapshot = sources.capture(c.directory.receiver, ref)
                originals.require_market(snapshot, ref, ctx["original_selection"])
                require(
                    frame["source"] == digest([ref, snapshot["hashes"]])
                    and snapshot["known_ns"] <= study.effect.ns(frame["known"]) <= known,
                    "STUDY_ORIGINAL_FRAME",
                )
                if kind == "frame":
                    require(
                        request
                        == dict(
                            study=c.key,
                            kind=frame["kind"],
                            decision=frame["decision"],
                            target=frame["target"],
                            ref=ref,
                            selection=ctx["selection"]["sha256"],
                            head=head,
                        ),
                        "STUDY_ORIGINAL_DECISION",
                    )
                    return frame
                # Only transport timestamps belong to the observer. Recompute every economic field.
                proposed = read(request["value"], request["value"]["sha256"])
                sent = proposed["known_ns"]
                require(stamp(sent) and known <= sent <= now, "STUDY_ORIGINAL_CLOCK")
                data = reconstruct(c.p, ack, ref, snapshot, frame, proposed, known, sent)
                known = sent
        return sealed(
            dict(
                study=c.key,
                parent=head,
                producer=c.p["producer"],
                rule=c.p["rule"],
                known_ns=known,
                data=data,
            )
        )


def reconstruct(program, ack, ref, snapshot, frame, proposal, known, sent):
    ctx = ack["context"]
    due = ctx["native"]["body"]["test_terms"]["funding_due"]
    previous = ctx.get("prefix", [])
    for item in previous:
        if item["funding"]:
            due = item["funding"]["next"]
    kind = frame["kind"]
    event = paper.point(snapshot, ref, kind, frame["decision"], frame["target"], frame, due)
    if kind == "END":
        completed = proposal["data"]["tape"]["body"]["completed_ns"]
        require(stamp(completed) and known <= completed <= sent, "STUDY_ORIGINAL_END")
        tape = sealed(
            dict(
                session=ref["session"],
                data=ack["task"]["window"]["data"],
                load=ctx["parents"]["load"]["sha256"],
                model=program["request"]["model"],
                training_allowed=False,
                completed_ns=completed,
                events=[*previous, event],
            )
        )
        return dict(kind="END", tape=tape, archive=[*ctx.get("archive", []), ref])
    if kind == "EXIT":
        return dict(kind="CAPTURE", parents=frame["parents"], append=event, ref=ref)
    require(kind in ("OPEN", "HOLD"), "STUDY_ORIGINAL_KIND")
    return dict(kind="POINT", append=event, ref=ref)
