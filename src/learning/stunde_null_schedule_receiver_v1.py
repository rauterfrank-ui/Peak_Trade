"""One frozen 07a choice, four independent N5 readers in a private study copy."""

from collections.abc import Callable
from dataclasses import dataclass
from hashlib import sha256

from scripts.ops import independent_slot_selection_v1 as lanes
from scripts.ops import slot3_prelearning_v1 as public
from src.learning import stunde_null_schedule_cycle_v1 as cycle

roles = cycle.roles
s = cycle.schedule
_check = s._check
_safe = cycle.h._safe


def _context(intake, run, slot):
    s.bridge.attribution._offline()
    _check(intake._research_copy.get() is not None, "OFFLINE_RECEIVER")
    for path in intake._research_paths():
        _check(not (path / "PAUSE").exists() and not (path / "PAUSE").is_symlink(), "COPY_STOP")
    _check(type(slot) is int and slot in roles._slots, "ROLE_SLOT")
    db = s._receiver(intake)
    _check(db.plan(run)["state"] == "NOT_REQUESTED", "TECHNICAL_SLOT3")
    return db, _safe(db.root, f"s4-roles/{run.id}")


def _ordered(receipt):
    rows = receipt["topology"]["slots"]
    _check(
        [x["lane_id"] for x in rows] == [f"LANE_{k}" for k in range(1, 6)]
        and all(x["occupancy"] == "OCCUPIED" for x in rows),
        "FIVE_LANES",
    )
    ids = [x["canonical_instrument_id"] for x in rows]
    _check(len(set(ids)) == 5, "FIVE_INSTRUMENTS")
    return ids


def _publish(topology, ranking, ordered, selection, run, at):
    provenance, rank = lanes.cap22_provenance_from_snapshot_file(
        ranking / lanes.SNAPSHOT_FILENAME, source_relative_path="ranking/" + lanes.SNAPSHOT_FILENAME
    )
    membership = lanes.build_membership_context_artifact_v1(
        ordered_instrument_ids=ordered,
        cap22_provenance=provenance,
        bootstrap=True,
        prior_membership_reference=None,
    )
    writer = lanes.DurableLaneAssignmentSingleWriterV1(lanes.checkpoint_root_for(topology))
    writer.acquire()
    try:
        if lanes.load_completed_selection_publication_v1(topology) is None:
            lanes.publish_checked_lane_selections_v1(
                membership=membership,
                ranking_snapshot=rank,
                topology_state_root_base=topology,
                writer=writer,
                repository_sha=run.sha,
                producer_observed_at_unix=at,
                selection_validity_seconds=lanes._seconds(selection.valid_until)
                - lanes._seconds(rank["event_time"]),
            )
    finally:
        writer.release()


def _current(cfg, slot, at):
    if slot in (2, 5):
        original, _ = public.review.read_ranked_paper_slot_v1(cfg)
    else:
        original = lanes.read_ranked_run_slot_v1(cfg)
    original.require_current_v1(at)
    if slot == 4:
        original.require_current_v1(at + s.journal.DURATION)
    return original


def _calendar_origin(db, run, slot, dispatch):
    """Check the parent chain even when a worker resumes outside the day loop."""

    def original(root, name):
        return s.read_v1(public.review._input(_safe(root, name)))

    receipt = original(db.root, f"s4-receipts/{run.id}.json")
    term = receipt["term"]
    _check(s.pin(term) and s.dg(receipt) == dispatch["signal"], "ROLE_SIGNAL")
    base = _safe(db.root.parent, "s4-calendar")
    appointment = original(base, f"{term}.json")
    request = original(base, f"{term}/request.json")
    link = original(base, f"{term}/public.json")
    _check(
        dispatch["public_link"] == s.dg(link)
        and dispatch["bundle"] == link["bundle"]
        and dispatch["public_receipt"] == link["receipt"]
        and dispatch["issued_ns"] >= link["linked_ns"]
        and link["request"] == s.dg(request)
        and request["appointment"] == s.dg(appointment)
        and request["term"] == appointment["term"] == term
        and request["signal"] == dispatch["signal"]
        and request["run"] == receipt["run"] == run.identity()
        and request["attempt"] == receipt["attempt"] == run.attempt
        and request["received_ns"] == receipt["received_ns"],
        "ROLE_CALENDAR",
    )
    limit = cycle._first_events(
        public.review,
        db,
        run,
        receipt["received_ns"],
        appointment["calendar"]["body"]["until"],
        (slot,),
    )
    _check(limit == request["first_before_ns"], "ROLE_DEADLINE")


def _origin(db, root, run, slot, task, generation, *, create=False):
    """Derive again on read. Each view swaps only its own lane with 3."""
    body = s.read(task, task["sha256"])
    dispatch = s.read_v1(_safe(root, "dispatch.json"))
    view = body["view"]
    scope = dispatch["question"]["scope"]
    _check(
        body == dict(dispatch, dispatch=s.dg(dispatch), view=view)
        and dispatch["run"] == run.identity()
        and dispatch["attempt"] == run.attempt
        and dispatch["authority"] == "NONE"
        and dispatch["public"]["slot"] == 3
        and view["slot"] == slot
        and view["session"] == run.session(slot)
        and view["case"] == dispatch["public"]["case"]
        and scope["lane"] == "LANE_3"
        and scope["run"] == run.identity(),
        "ROLE_DISPATCH",
    )
    if "public_link" in dispatch:
        _calendar_origin(db, run, slot, dispatch)
    at = dispatch["issued_ns"] / roles._NS
    _check(scope["starts"] <= at < scope["ends"], "ROLE_WINDOW")
    pins, args = public.testnet._generation_sources(db, run, generation)
    paths = dict(zip(args[::2], args[1::2], strict=True))
    original = paths["--topology"]
    ranking = paths["--ranking"]
    receipt = lanes.load_completed_selection_publication_v1(original)
    selected = public.load_and_validate_selection_v1(
        original / "LANE_3", expected_repository_sha=run.sha
    )
    ids = _ordered(receipt)
    _check(
        all(scope[k] == v for k, v in pins.items())
        and (
            "selections" not in generation
            or generation["selections"]["LANE_3"] == scope["selection"]
        )
        and receipt["transition_id"] == scope["transition"]
        and selected.ok
        and selected.selection.integrity_digest
        == scope["selection"]
        == receipt["selection_digests"]["LANE_3"]
        and ids[2] == selected.selection.instrument_id == scope["instrument"]
        and selected.selection.venue_native_id == scope["native"],
        "FIRST_CHOICE",
    )
    capture = original.parent
    market = public.review._regular(capture / "market-capture.json")
    inventory = public.review._regular(capture / f"universe-acquisition-{generation['round']}.json")
    from scripts.ops import scheduled_learning_research_v1 as research

    research._venue(db.root.parent, run, scope["native"])
    _check(public.review._read(market)["final_observed_unix"] <= at, "ROLE_CAPTURE")
    ids[slot - 1], ids[2] = ids[2], ids[slot - 1]
    topology = _safe(root, f"projection-{slot}")
    if create:
        cycle.h.require_nonlive_write_paths_v1(topology)
        _publish(topology, ranking, ids, selected.selection, run, at)
    publication = lanes.load_completed_selection_publication_v1(topology)
    _check(publication and _ordered(publication) == ids, "ROLE_PROJECTION")
    template = dict(
        lane=f"LANE_{slot}",
        session_id=run.session(slot),
        surface=s.journal.SURFACES[slot],
        authority="NONE",
    )
    if slot == 5:
        template["independent_slot5_session"] = run.session(slot)
    cfg = lanes.current_global_run_config_v1(
        template,
        topology_root=topology,
        ranking_root=ranking,
        universe_root=paths["--universe"],
        revision=run.sha,
    )
    projected = _current(cfg, slot, at)
    _check(
        projected.global_assignment
        and projected.selection.valid_until == selected.selection.valid_until
        and projected.selection.ranking_integrity_digest == scope["ranking"]
        and projected.transition_id == publication["transition_id"]
        and cfg["canonical_instrument_id"] == scope["instrument"]
        and cfg["native_instrument_id"] == scope["native"]
        and cfg["n5_source"]["selection_digest"]
        == publication["selection_digests"][template["lane"]],
        "ROLE_SELECTION",
    )
    return dict(
        task=task,
        config=cfg,
        topology=publication["topology_digest"],
        transition=publication["transition_id"],
        first=scope["selection"],
        market=sha256(market.read_bytes()).hexdigest(),
        inventory=sha256(inventory.read_bytes()).hexdigest(),
    )


def _owner(db, root, run, slot, generation):
    owner = s.read_v1(_safe(root, f"owner-{slot}.json"))
    task = owner["task"]
    ack = s.read_v1(_safe(root, f"accepted-{slot}.json"))
    _check(
        ack["task"] == task["sha256"]
        and task["body"]["issued_ns"] <= ack["accepted_ns"] <= roles._clock()
        and owner == _origin(db, root, run, slot, task, generation),
        "ROLE_OWNER",
    )
    return owner, ack["accepted_ns"]


def checked_projection(base, run, slot, binding, generation, first_start):
    """Additional provenance check for the ordinary archive reader. Never publish here."""
    from scripts.ops import admit_scheduled_learning_v1 as intake

    db, root = _context(intake, run, slot)
    _check(db.root.parent == base, "ROLE_BASE")
    from src.experiments.scheduled_learning_continuation_v1 import original_manifest

    for name in (
        "dispatch",
        f"owner-{slot}",
        f"accepted-{slot}",
        f"prepared-{slot}",
        f"bound-{slot}",
    ):
        public.review._input(_safe(root, f"{name}.json"))
    original = _safe(base, f"inputs/{run.id}/{generation['folder']}/topology")
    assignment = original / "durable_lane_assignment_v1"
    public.review._input(assignment / "selection_publication_completed_v1.json")
    for folder in (assignment, original / "LANE_3"):
        original_manifest(folder / "MANIFEST.sha256")
    owner, accepted = _owner(db, root, run, slot, generation)
    bound = s.read_v1(_safe(root, f"bound-{slot}.json"))
    prepared = s.read_v1(_safe(root, f"prepared-{slot}.json"))
    _check(
        binding == dict(prepared, schedule_task=owner["task"]["sha256"])
        and binding["origin"] == s.dg(owner)
        and binding["config"] == owner["config"]
        and bound["binding"] == s.dg(binding)
        and accepted / roles._NS
        <= binding["dispatch_at"]
        <= bound["bound_ns"] / roles._NS
        <= first_start
        and binding["dispatch_at"] < owner["task"]["body"]["question"]["scope"]["ends"],
        "ROLE_PROOF",
    )
    return _safe(root, f"projection-{slot}"), owner["config"]["n5_source"]["selection_digest"]


@dataclass(frozen=True)
class Receiver:
    """Supply group() to the study reader. The caller retains independent response pins."""

    run: object
    source: cycle.JournalEpisode
    read_pin: Callable

    def group(self):
        return roles.FiveRoles(self.source, self.accept, self.reply)

    def _read(self, slot):
        intake = s._guard(self.source.veto)
        db, root = _context(intake, self.run, slot)
        bundle = self.source.public_bundle(self.run)
        shared = bundle["body"]["shared"]["body"]
        dispatch = s.read_v1(_safe(root, "dispatch.json"))
        views = {v["body"]["slot"]: v["body"] for v in bundle["body"]["views"]}
        generation = public.review._read(
            _safe(db.root.parent, f"inputs/{self.run.id}/generation.json")
        )
        _check(
            generation == self.source.plan["body"]["generation"]
            and dispatch["bundle"] == bundle["sha256"]
            and dispatch["public"] == views[3]
            and dispatch["question"] == shared["question"]
            and dispatch["public_receipt"] == shared["receipt"] == self.source.receipt_pin
            and dispatch["comparison"] == shared["comparison"]
            and dispatch["cutoff_ns"]
            == shared["cutoff_ns"]
            <= dispatch["issued_ns"]
            <= roles._clock(),
            "ROLE_PUBLIC",
        )
        # A generation pointer alone does not pin the inventory and capture bytes.
        folder = f"inputs/{self.run.id}/{generation['folder']}"
        for name in ("market-capture.json", f"universe-acquisition-{generation['round']}.json"):
            original = public.review._regular(_safe(self.source.public_root, f"{folder}/{name}"))
            copy = public.review._regular(_safe(db.root.parent, f"{folder}/{name}"))
            _check(original.read_bytes() == copy.read_bytes(), "ROLE_ORIGINAL")
        task = s.sealed(dict(dispatch, dispatch=s.dg(dispatch), view=views[slot]))
        return db, root, generation, task

    def accept(self, task):
        slot = task["body"]["view"]["slot"]
        db, root, generation, expected = self._read(slot)
        _check(
            task == expected
            and db.job(self.run, slot)["state"] in ("QUEUED", "PREPARING")
            and roles._clock() / roles._NS < task["body"]["question"]["scope"]["ends"],
            "ROLE_ACCEPT",
        )
        name = f"owner-{slot}.json"
        create = not _safe(root, name).exists()
        _check(
            all(
                not _safe(root, f"{kind}-{slot}.json").exists()
                for kind in ("accepted", "prepared", "bound")
            ),
            "ROLE_ALREADY_ACCEPTED",
        )
        s._guard(self.source.veto)
        owner = _origin(db, root, self.run, slot, task, generation, create=create)
        roles._save(root, name, owner, self.source.veto)
        return task["sha256"]

    def _verified(self, slot):
        db, root, generation, task = self._read(slot)
        owner, accepted = _owner(db, root, self.run, slot, generation)
        _check(owner["task"] == task, "ROLE_TASK")
        s._guard(self.source.veto)
        return db, root, owner, accepted

    def configuration(self, slot):
        return self._verified(slot)[2]["config"]

    def bind(self, slot):
        """Verify available profiles. Caller owns the journal transition, never this reader."""
        db, root, owner, accepted = self._verified(slot)
        cfg = owner["config"]
        task = owner["task"]
        approval = self.source.approval
        host = public.review.host
        _check(
            approval.operator.strip()
            and approval.approval.strip()
            and db.job(self.run, slot)["state"] == "PREPARING",
            "ROLE_PREPARATION",
        )
        session = db.root / self.run.session(slot)
        profile = None
        if slot in (2, 5):
            profile = host.verify_profile(public.review._regular(host.profile_path(session)), cfg)
        elif slot == 1:
            original = public.review._regular(session / "LANE_1/slot.json")
            host.verify_profile(original, cfg)
            prepared = lanes.read_ranked_run_slot_v1(public.review._read(original))
            _check(prepared.independent_shadow_session == session.name, "SHADOW_PROFILE_MISMATCH")
        name = f"prepared-{slot}.json"
        path = _safe(root, name)
        now = roles._clock() / roles._NS
        at = s.read_v1(path)["dispatch_at"] if path.exists() else now
        _check(
            accepted / roles._NS <= at <= now < task["body"]["question"]["scope"]["ends"],
            "ROLE_WINDOW",
        )
        _current(cfg, slot, now)
        binding = dict(
            config=cfg,
            scope=host.SCOPE,
            dispatch_at=at,
            origin=s.dg(owner),
            local_approval=host.approval_digest(approval, self.run, slot),
            profile_digest=profile,
        )
        roles._save(root, name, binding, self.source.veto)
        return roles.bind_task(task, self.run, slot, binding, veto=self.source.veto)

    def response(self, slot):
        db, _, owner, _ = self._verified(slot)
        if db.job(self.run, slot)["state"] != "RETURNED":
            return None
        row, _, _ = self.source(self.run, slot)
        return s.sealed(dict(task=owner["task"]["sha256"], row=row, authority="NONE"))

    def reply(self, task):
        s._guard(self.source.veto)
        pin = self.read_pin(task["sha256"])
        s._guard(self.source.veto)
        if pin is None:
            return None
        packet = self.response(task["body"]["view"]["slot"])
        _check(packet and s.read(packet, pin)["task"] == task["sha256"], "ROLE_REPLY")
        return packet, pin
