"""07a. Offline Slot 3 evidence and one contract for five offline roles. No starter."""

from scripts.ops import independent_slot_selection_v1 as selection
from scripts.ops import slot3_prelearning_v1 as owner
from scripts.ops.scheduled_test_slots_v1 import journal
from scripts.ops.scheduled_test_slots_v1.__main__ import requested_slots
from src.experiments.double_play_comparison_lock_v1 import pin, read, sealed, stamp
from src.learning import stunde_null_v1 as start
from src.learning.stunde_null_attribution_v1 import _offline

VERSION = "stunde_null_slot3_public.v1"


def _check(ok, reason):
    if not ok:
        raise ValueError("SLOT3_PUBLIC_" + reason)


def _mandate(base, run):
    owner._active(base)
    queue = journal.Journal(base / "receiver")
    rows, deadline = owner.review._snapshot(queue, run)
    third = rows.get(3)
    if not third or 3 not in third["requested"]:
        return None, deadline
    # The receiver's default to ALL_SLOTS is not explicit consent.
    owner.check_file(queue.root / "active-slots.json")
    slots = requested_slots(queue, run)
    _check(slots == third["requested"] and third["session"] == run.session(3), "ASSIGNMENT")
    return third, deadline


def _paths(base, run):
    store = base.parent / "scheduled-learning-v1"
    return (
        owner._path(base, run, "plan.json"),
        owner._path(base, run, "observation.json"),
        owner._path(store, run, "question.json"),
    )


def nominate(base, run, *, mode, instrument, native):
    """Propose one eligible LANE_3 choice. No publication or slot reservation."""
    _offline()
    chosen_ns = owner.time.time_ns()
    _check(mode in ("TEST", "LEARNING") and stamp(chosen_ns), "MODE")
    third, deadline = _mandate(base, run)
    _check(third and third["requested"] == list(journal.ALL_SLOTS), "FIVE_REQUESTS")
    scope = owner._scope(base, run)
    _check(scope["starts"] <= chosen_ns / 1e9 < scope["ends"], "WINDOW")
    pins, args = owner.testnet._sources(journal.Journal(base / "receiver"), run)
    paths = dict(zip(args[::2], args[1::2], strict=True))
    provenance, rank = selection.cap22_provenance_from_snapshot_file(
        paths["--ranking"] / selection.SNAPSHOT_FILENAME,
        source_relative_path="ranking/" + selection.SNAPSHOT_FILENAME,
    )
    universe = owner.load_and_validate_universe_snapshot_v1(
        paths["--universe"], expected_repository_sha=run.sha
    )
    publication = owner.load_completed_selection_publication_v1(paths["--topology"])
    _check(
        all(scope[k] == v for k, v in pins.items())
        and provenance.ranking_integrity_digest == scope["ranking"]
        and publication["topology_digest"] == scope["topology"]
        and universe.ok
        and universe.snapshot.snapshot_id == scope["universe"]
        and (rank["universe_source_digest"], rank["universe_payload_digest"])
        == (universe.snapshot.source_digest, universe.snapshot.payload_digest),
        "GENERATION",
    )
    eligible = selection.eligible_prefix_from_cap22_snapshot(
        rank, n_value=selection.CAP22_TOP20_LIMIT
    )
    _check(
        instrument in eligible
        and sum(
            c["canonical_instrument_id"] == instrument
            and c["venue_native_id"] == native
            and c["eligibility_status"] == "ELIGIBLE"
            for c in rank["ranked_candidates"]
        )
        == 1
        and sum(
            c.canonical_instrument_id == instrument
            and c.venue_native_inst_id == native
            and bool(c.eligibility)
            for c in universe.snapshot.instruments
        )
        == 1,
        "CONTRACT",
    )
    _, family, asset, quote, _, _ = instrument.split(":")
    kind = {"linear_perpetual": "SWAP", "linear_dated_future": "FUTURES"}[family]
    _check(
        not owner.RankedPaperSlotV1(
            "LANE_3", native, instrument, asset, quote, kind
        ).delivery_future,
        "UNSUPPORTED_PUBLIC_CONTRACT",
    )
    lanes = publication["topology"]["slots"]
    original = [row["canonical_instrument_id"] for row in lanes if row["occupancy"] == "OCCUPIED"]
    _check(
        len(original) == len(set(original)) == 5
        and [row["lane_id"] for row in lanes] == [f"LANE_{n}" for n in journal.ALL_SLOTS],
        "LANES",
    )
    _check(third["state"] in ("QUEUED", "WAIT_START"), "STATE")
    if instrument in original:
        original[original.index(instrument)] = original[2]
    original[2] = instrument
    membership = selection.build_membership_context_artifact_v1(
        ordered_instrument_ids=original,
        cap22_provenance=provenance,
        bootstrap=True,
        prior_membership_reference=None,
    )
    _check(_mandate(base, run) == (third, deadline) and owner._scope(base, run) == scope, "CHANGED")
    _before_capture(base, run)
    return sealed(
        dict(
            schema=VERSION,
            mode=mode,
            run=run.identity(),
            revision=run.sha,
            ranking=scope["ranking"],
            universe=scope["universe"],
            source_topology=scope["topology"],
            policy_sha256=scope["policy_sha256"],
            selected_by="LANE_3",
            instrument=instrument,
            native=native,
            chosen_ns=chosen_ns,
            ends=scope["ends"],
            membership=membership.to_dict(),
            authority="NONE",
        )
    )


def _before_capture(base, run):
    _check(not any(p.exists() or p.is_symlink() for p in _paths(base, run)), "ALREADY_STARTED")


# Analytical roles over a single public input. The TESTNET journal role remains diagnostic.
_ROLES = {
    3: ("PUBLIC_QUESTION", "DATA_QUALITY"),
    1: ("SHADOW", "REFERENCE"),
    4: ("SHADOW", "CONTROL"),
    2: ("PAPER_EXCHANGE", "REFERENCE"),
    5: ("PAPER_EXCHANGE", "CONTROL"),
}


def study_plan(base, run, nomination, *, nomination_pin, mode, comparison_pin):
    """Freeze a prospectively specified comparison against the actual selected future."""
    _offline()
    choice = read(nomination, nomination_pin)
    _check(
        mode in ("TEST", "LEARNING")
        and pin(comparison_pin)
        and mode == choice["mode"]
        and choice["schema"] == VERSION
        and choice["authority"] == "NONE"
        and choice["selected_by"] == "LANE_3"
        and choice["run"] == run.identity()
        and choice["revision"] == run.sha,
        "CHOICE",
    )
    third, _ = _mandate(base, run)
    _check(
        third
        and third["requested"] == list(journal.ALL_SLOTS)
        and third["state"] in ("QUEUED", "WAIT_START"),
        "FIVE_REQUESTS",
    )
    scope = owner._scope(base, run)
    pins, args = owner.testnet._sources(journal.Journal(base / "receiver"), run)
    topology = dict(zip(args[::2], args[1::2], strict=True))["--topology"]
    published = owner.load_completed_selection_publication_v1(topology)
    now = owner.time.time_ns()
    _check(
        stamp(choice["chosen_ns"])
        and choice["chosen_ns"] <= now
        and scope["starts"] <= now / 1e9 < scope["ends"] <= choice["ends"]
        and all(choice[k] == scope[k] for k in ("ranking", "universe", "instrument", "native"))
        and choice["policy_sha256"] == scope["policy_sha256"]
        and published["topology_digest"] == pins["topology"] == scope["topology"]
        and [
            (row["lane_id"], row["canonical_instrument_id"])
            for row in published["topology"]["slots"]
            if row["occupancy"] == "OCCUPIED"
        ]
        == [
            (f"LANE_{i}", inst)
            for i, inst in enumerate(choice["membership"]["ordered_instrument_ids"], 1)
        ],
        "NOT_SELECTED",
    )
    _before_capture(base, run)
    frozen = {}
    if mode == "LEARNING":
        # Keep the locator under the independent plan pin. Never reselect on replay.
        generation = owner.testnet._read(base / "inputs" / str(run.id) / "generation.json")
        _check(owner.testnet.digest(generation) == scope["generation"], "GENERATION_CHANGED")
        frozen["generation"] = generation
    return sealed(
        dict(
            schema=VERSION,
            mode=mode,
            nomination=nomination_pin,
            **frozen,
            scope=scope,
            frozen_ns=now,
            comparison=comparison_pin,
            authority="NONE",
            start_allowed=False,
        )
    )


def _result(status, **fields):
    return sealed(
        dict(
            schema=VERSION,
            status=status,
            authority="NONE",
            fill_source="NO_FILL",
            training_allowed=False,
            registration_allowed=False,
            productive_apply_authorized=False,
            blocks_slot3_completion=status
            not in {"QUESTION_READY", "NOT_REQUESTED", "NO_OBSERVATION"},
            **fields,
        )
    )


def _prior(base, run, cutoff_ns, receipt_pin, *, frozen_generation=None):
    _check(stamp(cutoff_ns) and cutoff_ns <= owner.time.time_ns(), "CUTOFF")
    third, deadline = _mandate(base, run)
    plan_path, observation, result = _paths(base, run)
    _check(not any(p.is_symlink() for p in (plan_path, observation, result)), "REDIRECT")
    exists = (plan_path.exists(), observation.exists(), result.exists())
    _check(
        exists
        in ((False, False, False), (True, False, False), (True, True, False), (True, True, True))
        and (receipt_pin is None or result.exists()),
        "PARENTS",
    )
    if not third:
        _check(not any(exists), "ORPHAN")
        return _result("NOT_REQUESTED")
    generation = base / "inputs" / str(run.id) / "generation.json"
    if frozen_generation is None and not generation.exists() and not generation.is_symlink():
        _check(not any(exists), "GENERATION")
        return _result("WAITING_FOR_ASSIGNMENT" if cutoff_ns / 1e9 < deadline else "NO_OBSERVATION")
    scope = owner._scope(base, run, frozen_generation=frozen_generation)
    if not exists[0]:
        return _result(
            "WAITING_FOR_OBSERVATION" if cutoff_ns / 1e9 < scope["ends"] else "NO_OBSERVATION"
        )
    plan = owner.read_v1(owner.check_file(plan_path))
    registered = plan["registered_ns"]
    written = owner._stamp(plan_path)
    _check(
        stamp(registered)
        and registered <= written
        and scope["starts"] <= registered / 1e9 < scope["ends"]
        and owner.digest_v1(plan) == owner.digest_v1(dict(scope=scope, registered_ns=registered)),
        "PLAN",
    )
    if not exists[1]:
        return _result(
            "WAITING_FOR_OBSERVATION" if cutoff_ns / 1e9 < scope["ends"] else "NO_OBSERVATION"
        )
    known = owner._stamp(observation)
    if known >= cutoff_ns:
        return _result("WAITING_FOR_KNOWLEDGE")
    packet = owner.read_v1(owner.check_file(observation))
    _check(
        written
        < min(packet["subscription"]["ack_received_ns"], owner._book_ns(packet))
        <= packet["checked_ns"]
        <= known,
        "CLOCK",
    )
    question = owner._question(plan, packet)
    receipt = owner.read_v1(owner.check_file(result))
    first = receipt["cutoff_ns"]
    expected = dict(input=dict(question=question, known_ns=known), cutoff_ns=first)
    _check(
        stamp(first)
        and known < first <= cutoff_ns
        and pin(receipt_pin)
        and owner.digest_v1(expected) == owner.digest_v1(receipt) == receipt_pin,
        "RECEIPT",
    )
    _check(
        owner._stamp(plan_path) == written
        and owner._stamp(observation) == known
        and owner.read_v1(owner.check_file(result)) == receipt
        and _mandate(base, run) == (third, deadline)
        and owner._scope(base, run, frozen_generation=frozen_generation) == scope,
        "CHANGED",
    )
    return _result(
        "QUESTION_READY",
        receipt=receipt_pin,
        question=question,
        registered_ns=registered,
        known_ns=known,
        cutoff_ns=first,
    )


def audit(base, run, *, cutoff_ns, receipt_pin=None):
    """Replay the existing public receipt. Never collect, publish or call admission."""
    _offline()
    try:
        return _prior(base, run, cutoff_ns, receipt_pin)
    except Exception as exc:
        return _result("UNAVAILABLE", reason=type(exc).__name__)


def study_roles(base, run, plan, *, plan_pin, mode, cutoff_ns, receipt_pin):
    """Derive five independent read-only views. One question, one market case."""
    _offline()
    body = read(plan, plan_pin)
    _check(
        mode in ("TEST", "LEARNING")
        and body["mode"] == mode
        and body["schema"] == VERSION
        and pin(body["comparison"])
        and pin(body["nomination"])
        and body["authority"] == "NONE"
        and body["start_allowed"] is False,
        "PLAN",
    )
    third, _ = _mandate(base, run)
    _check(third and third["requested"] == list(journal.ALL_SLOTS), "FIVE_REQUESTS")
    if mode == "LEARNING" and "generation" in body:
        gen = body["generation"]
        _check(owner.testnet.digest(gen) == body["scope"]["generation"], "GENERATION_CHANGED")
        try:
            prior = _prior(base, run, cutoff_ns, receipt_pin, frozen_generation=gen)["body"]
        except Exception as exc:
            raise ValueError("SLOT3_PUBLIC_PUBLIC_BINDING") from exc
    else:
        prior = audit(base, run, cutoff_ns=cutoff_ns, receipt_pin=receipt_pin)["body"]
    _check(
        prior["status"] == "QUESTION_READY"
        and stamp(body["frozen_ns"])
        and body["frozen_ns"] < prior["registered_ns"]
        and owner.digest_v1(body["scope"]) == owner.digest_v1(prior["question"]["scope"]),
        "PUBLIC_BINDING",
    )
    shared = sealed(
        dict(
            plan=plan_pin,
            receipt=receipt_pin,
            comparison=body["comparison"],
            question=prior["question"],
            known_ns=prior["known_ns"],
            cutoff_ns=prior["cutoff_ns"],
        )
    )
    views = [
        sealed(
            dict(
                slot=slot,
                session=run.session(slot),
                surface=surface,
                role=role,
                case=shared["sha256"],
                authority="NONE",
            )
        )
        for slot, (surface, role) in _ROLES.items()
    ]
    return sealed(
        dict(
            schema=VERSION,
            mode=mode,
            shared=shared,
            views=views,
            authority="NONE",
            training_allowed=False,
            productive_apply_authorized=False,
            runtime_verified=False,
        )
    )


def read_role(bundle, *, bundle_pin, run, slot, mode):
    """Return one role's reference to the common question. No sibling outcomes."""
    _offline()
    data = read(bundle, bundle_pin)
    _check(
        type(slot) is int
        and slot in _ROLES
        and mode in ("TEST", "LEARNING")
        and data["mode"] == mode
        and data["schema"] == VERSION
        and data["authority"] == "NONE",
        "ROLE",
    )
    view = data["views"][list(_ROLES).index(slot)]
    role = read(view, view["sha256"])
    shared = read(data["shared"], role["case"])
    scope = shared["question"]["scope"]
    _check(
        role["slot"] == slot
        and role["session"] == run.session(slot)
        and (role["surface"], role["role"]) == _ROLES[slot]
        and role["authority"] == "NONE"
        and scope["run"] == run.identity()
        and scope["revision"] == run.sha,
        "ROLE_CHANGED",
    )
    return role, shared


def project(raw, report, *, report_pin):
    body = read(report, report_pin)
    keys = ("mandate", "observation", "clock", "tests", "n1")
    _check(
        set(body) == {"schema", "register", "authority", *keys}
        and body["schema"] == VERSION
        and body["register"] == start.REGISTER
        and body["authority"] == "NONE"
        and all(pin(body[k]) for k in keys)
        and len({body[k] for k in keys}) == len(keys),
        "REPORT",
    )
    return {
        k: dict(v, check=report_pin if v["first_case"] == "07a" else None)
        for k, v in start.routes(raw).items()
    }
