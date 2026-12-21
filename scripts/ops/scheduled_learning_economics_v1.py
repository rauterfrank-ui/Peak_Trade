"""Optional A research consumer. Never publishes to B or changes a learning admission."""

import os
from contextlib import contextmanager
from pathlib import Path
import re
import secrets
import tempfile
import time

from scripts.ops.autonomy_control_v1.steuerung import replay_point
from scripts.ops import admit_slot_economics_v1 as b
from scripts.ops.scheduled_test_slots_v1.journal import Run, require
from src.ops.productive_futures_accounting_runtime_binding_v1.accounting_engine_v1 import (
    accounting_decimal_context_v1,
)
from src.experiments import scheduled_economics_study_v1 as study
from src.experiments import canonical_research_prepared_execution_v1 as packets
from src.experiments.canonical_research_prepared_execution_v1 import digest_v1, read_v1
from src.meta.learning_loop.evidence_output_v1 import stage_research
from src.meta.learning_loop.learning_output_v1 import reject_reserved_learning_target
from src.experiments.scheduled_learning_continuation_v1 import (
    _sample,
    _utc,
    observe_sources,
    original_source,
)
from src.ops.bounded_peaktrade_system_composition_v1.scheduled_turn_observer_v1 import (
    _ddo_groups,
    check_ddo_results,
    check_market_results,
    file_identity,
    require_publication,
)
from src.ops.nonlive_write_paths_v1 import require_nonlive_write_paths_v1

NAME = "economics-study-v1.json"
BINDING = "binding-v1.json"


def publish_v1(path, body, *, before_link=None):
    if before_link is None:
        return packets.publish_v1(path, body)
    reject_reserved_learning_target(path)
    require(path.resolve() == path, "STUDY_REDIRECT")
    if path.exists():
        # A retry must not touch the publication clock of the session directory.
        raw = packets._bytes(dict(body=body, sha256=digest_v1(body)))
        require(b.source._regular(path).read_bytes() == raw, "RESEARCH_IMMUTABLE_CONFLICT")
        before_link()
        return
    # Stage a canonical, durable packet privately on the same filesystem.
    # Only the final link makes it discoverable by study readers.
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".prepared-", dir=path.parent) as directory:
        staged = Path(directory) / path.name
        packets.publish_v1(staged, body)
        require(digest_v1(_read(staged)) == digest_v1(body), "STUDY_STAGING")
        before_link()
        require(path.resolve() == path, "STUDY_REDIRECT")
        os.link(staged, path)
    packets._sync_dir(path.parent)


def _paths(base, store, approval):
    b._paths()
    require(
        base == b.SOURCE
        and store == b.STATE / "scheduled-learning-v1"
        and store.resolve() == store
        and approval == b.APPROVAL
        and not (store / "PAUSE").is_symlink()
        and not (store / "PAUSE").exists(),
        "STUDY_UNBOUND",
    )


def _identity(run, slot):
    return dict(
        branch_id=b.BRANCH,
        contract_version=5 if slot in (1, 4) else 4,
        run=run.identity(),
        slot=slot,
        session=run.session(slot),
        purpose=b.ROLES[slot],
        surface=b.SURFACES[slot],
    )


def _projection(run, slot):
    """Replay the B owner against the same immutable originals, with no capital child."""
    b._require_budget()
    jobs, deadline = b._source_jobs(run)
    require(type(slot) is int and slot in jobs, "STUDY_SLOT_NOT_REQUESTED")
    now = b.time.time()
    case = b._collect(run, slot, jobs[slot], deadline, now)
    require("packet" in case, "STUDY_SOURCE_NOT_READY")
    packet = case["packet"]
    expected = _identity(run, slot)
    require(
        packet["identity"] == expected
        and case["key"] == b.digest(expected)
        and packet["authority"] == "NONE"
        and packet["scope"] == "OFFLINE_SOURCE_ONLY"
        and packet["revision"] == run.sha
        and case["content_digest"] == b.digest(packet)
        and run.created <= packet["source"]["started_at"] <= packet["returned_at"] <= now,
        "STUDY_SOURCE",
    )
    path = b.STORE / run.session(slot) / (case["key"] + ".json")
    require(path.resolve() == path, "STUDY_B_REDIRECT")
    try:
        path.lstat()
    except FileNotFoundError:
        # A later publication must be validated before reusing this verdict.
        original_source(path, missing=True)
    else:
        receipt = b.source._read(path)
        require(
            receipt["receipt_digest"]
            == b.digest({k: v for k, v in receipt.items() if k != "receipt_digest"})
            and b.digest(receipt["packet"]) == receipt["content_digest"] == case["content_digest"]
            and all(receipt[k] == v for k, v in case.items())
            and b.valid_first_attempt(receipt, run)
            and packet["returned_at"] <= receipt["known_at_unix"] <= b.time.time(),
            "STUDY_B_CONFLICT",
        )
    return case


def _read(path):
    return read_v1(b.source._regular(path))


@accounting_decimal_context_v1()
def _batch(store, run, slot, keys, results=None):
    case = _projection(run, slot)
    packet = case["packet"]
    count = 1 if slot in (1, 4) else len(packet["source"]["episodes"])
    require(len(keys) == len(set(keys)) == count, "STUDY_INCOMPLETE")
    rows = []
    end = packet["returned_at"]
    for i, key in enumerate(keys):
        require(re.fullmatch("[0-9a-f]{64}", key), "STUDY_PATH")
        work = store / run.session(slot) / key / "research"
        sample = _sample(work)
        evidence = sample["learning_digest"]
        require(re.fullmatch("[0-9a-f]{64}", evidence), "STUDY_EVIDENCE")
        data = _read(work / "core/observation.json")
        chain = _read(original_source(work / "chain.json"))
        done = _read(original_source(work / "completed" / (evidence + ".json")))
        require(
            chain["status"] == "MECHANISM_PASS"
            and chain["authority"] == "NONE"
            and chain["productive_apply_authorized"] is False
            and chain["learning_digest"] == done["learning_digest"] == evidence
            and chain["core_observation"] == done["core_observation"]
            and chain["decision_event_ref"] == sample["decision"]
            and (
                results is None
                or (
                    results[i]["learning_digest"] == evidence
                    and results[i]["core_observation"] == chain["core_observation"]
                )
            )
            and run.created <= _utc(sample["decision_at"]).timestamp() <= packet["returned_at"]
            and _utc(sample["known_at"])
            <= _utc(sample["created_at"])
            <= _utc(done["completed_utc"]),
            "STUDY_A_CONFLICT",
        )
        end = max(end, _utc(done["completed_utc"]).timestamp())
        row = study.observation(data, sample, packet)
        rows.append(dict(**row, chain_digest=digest_v1(chain)))
    require(len({row["source"] for row in rows}) == count, "STUDY_DUPLICATE")
    return dict(
        slot=slot,
        session=run.session(slot),
        revision=run.sha,
        created=run.created,
        attempt=run.attempt,
        keys=keys,
        instrument=packet["instrument"],
        native=packet["native"],
        b_projection=case["content_digest"],
        completed=end,
        rows=rows,
    )


def _binding_path(store, session):
    # Independent of the session directory and its publication clock.
    require(re.fullmatch(r"scheduled-[0-9]+-s[1245]", session), "STUDY_PATH")
    path = store / (".economics-" + session) / BINDING
    require(path.resolve() == path, "STUDY_REDIRECT")
    return path


def _binding(record):
    # The full receipt commits to the freeze, sources, result and either the
    # development sequence (previous) or the selected frozen_plan, including None.
    return dict(
        schema="scheduled_economics_binding.v1",
        session=record["batch"]["session"],
        revision=record["batch"]["revision"],
        frozen_at=record["frozen_at"],
        digest=digest_v1(record),
    )


def _bound_study(store, session):
    path = store / session / NAME
    pin = _binding_path(store, session)
    require(path.resolve() == path, "STUDY_REDIRECT")
    require(pin.is_file() and path.is_file(), "STUDY_RECEIPT_CHANGED")
    record = _read(path)
    require(
        record["batch"]["session"] == session and _read(pin) == _binding(record),
        "STUDY_RECEIPT_CHANGED",
    )
    return record


def _published_history(store, run, slot, cutoff):
    # Only the development lane is even opened. Never refit on the validation lane.
    lane = study.DEVELOPMENT[slot]
    prior = []
    # A missing development file must not disappear from the candidate set.
    paths = set(store.glob(f"scheduled-*-s{lane}/{NAME}"))
    for directory in store.glob(f".economics-scheduled-*-s{lane}"):
        paths.add(store / directory.name.removeprefix(".economics-") / NAME)
    for path in sorted(paths):
        session = path.parent.name
        match = re.fullmatch(rf"scheduled-([0-9]+)-s{lane}", session)
        require(match, "STUDY_PATH")
        if session == run.session(lane):
            continue
        pin = _binding_path(store, session)
        require(path.resolve() == path, "STUDY_REDIRECT")
        binding = _read(pin) if pin.exists() else None
        item = _read(path) if path.exists() else None
        require(item is not None or binding is not None, "STUDY_HISTORY_CHANGED")
        # Either side can identify an eligible case. A conflicting revision
        # or timestamp on the other side must not hide it.
        if not (
            (
                binding is not None
                and binding["frozen_at"] < cutoff
                and binding["revision"] == run.sha
            )
            or (
                item is not None
                and item["frozen_at"] < cutoff
                and item["batch"]["revision"] == run.sha
            )
        ):
            continue
        require(item is not None, "STUDY_HISTORY_CHANGED")
        require(binding is not None, "STUDY_BINDING_MISSING")
        require(binding == _binding(item), "STUDY_SPLIT")
        batch = item["batch"]
        # Development can train on later arrivals, but may score only rules
        # already published when the run was created (including Shadow 1).
        deadline = run.created if item["frozen_at"] < run.created else cutoff
        require_publication(pin, binding, deadline * 10**9, "STUDY_PUBLICATION_CLOCK")
        require_publication(path, item, deadline * 10**9, "STUDY_PUBLICATION_CLOCK")
        require(
            item["schema"] == "scheduled_economics_study.v1"
            and item["authority"] == "NONE"
            and item["role"] == b.ROLES[lane]
            and item["productive_apply_authorized"] is False
            and item["action"] == "HOLD"
            and item["independent_quality_proven"] is False
            and batch["slot"] == lane
            and batch["session"] == session
            and batch["created"] <= batch["completed"] <= item["frozen_at"],
            "STUDY_HISTORY_CHANGED",
        )
        prior.append(item)
    ordered = sorted(prior, key=lambda x: x["frozen_at"])
    require(len({x["frozen_at"] for x in ordered}) == len(ordered), "STUDY_AMBIGUOUS_FREEZE")
    return ordered


def _retry_path(store, session):
    # Neither the original study nor its binding directory can be touched:
    # their publication clocks are part of the pre-decision proof.
    return store / (".b-retry-" + session) / BINDING


def _publish_retry(path, body, verified):
    # The directory itself is evidence of publication. A visible empty directory
    # must keep signalling loss of a proof, even after an interrupted first write.
    require_nonlive_write_paths_v1(path)
    staging = path.parent.with_name(".prepared-retry-" + secrets.token_hex(16))
    with stage_research(staging, path.parent, ValueError) as publish:
        staged = staging / path.name
        packets.publish_v1(staged, body)
        packets._sync_dir(staging)
        require(digest_v1(_read(staged)) == digest_v1(body), "STUDY_STAGING")
        check_snapshot(verified, "STUDY_RECEIPT_CHANGED")
        publish()
    packets._sync_dir(path.parent.parent)


def _retry_evidence(store, run, record, *, verified=None):
    """Only a checked scheduler retry may attest to a later first B publication."""
    batch = record["batch"]
    slot = batch["slot"]
    session = run.session(slot)
    path = _retry_path(store, session)
    require(path.resolve() == path, "STUDY_REDIRECT")
    exists = path.exists()
    require(exists or not path.parent.exists(), "STUDY_B_CONFLICT")
    if not exists and (verified is None or run.attempt == batch["attempt"]):
        return run
    key = b.digest(_identity(run, slot))
    source = b.STORE / session / (key + ".json")
    if verified is not None and verified.get(source) is None:
        require(not exists, "STUDY_B_CONFLICT")
        return run
    receipt = b.source._read(source)
    first = receipt.get("first_attempt_seen")
    require(type(first) is int and first >= 1, "STUDY_B_CONFLICT")
    if not exists and first <= batch["attempt"]:
        return run
    require(
        not run.manual
        and batch["attempt"] < first
        and (verified is None or first <= run.attempt)
        and key == receipt["key"]
        and receipt["content_digest"] == batch["b_projection"],
        "STUDY_B_CONFLICT",
    )
    # The current projection has already verified the full receipt. Record
    # only corroboration, never new model inputs or a new training cutoff.
    body = dict(
        schema="scheduled_b_retry.v1",
        study=digest_v1(record),
        key=key,
        first_attempt_seen=first,
        known_at_unix=receipt["known_at_unix"],
        receipt=b.digest(receipt),
    )
    if not exists:
        _publish_retry(path, body, verified)
    proof = _read(original_source(path))
    require(digest_v1(proof) == digest_v1(body), "STUDY_B_CONFLICT")
    return Run(run.id, run.sha, run.created, max(first, run.attempt))


def replay_batch(store, run, record):
    batch = record["batch"]
    require(type(batch["attempt"]) is int and 1 <= batch["attempt"] <= run.attempt, "STUDY_ATTEMPT")
    verified = _retry_evidence(store, run, record)
    replayed = _batch(store, verified, batch["slot"], batch["keys"])
    # The retry can validate the receipt but cannot rewrite the frozen case.
    return verified, dict(replayed, attempt=batch["attempt"])


def _history(store, run, slot, cutoff):
    prior = _published_history(store, run, slot, cutoff)
    for item in prior:
        batch = item["batch"]
        rid = int(batch["session"].split("-")[1])
        origin = Run(rid, run.sha, batch["created"], batch["attempt"])
        _, replayed = replay_batch(store, origin, item)
        require(digest_v1(batch) == digest_v1(replayed), "STUDY_HISTORY_CHANGED")
    return prior


def _pins(prior):
    return [dict(session=item["batch"]["session"], digest=digest_v1(item)) for item in prior]


@accounting_decimal_context_v1()
def _result(batch, prior):
    slot = batch["slot"]
    batches = [item["batch"] for item in prior]
    pins = _pins(prior)
    # Prior receipts may have arrived after the current run began. Only
    # parameters that were frozen beforehand can be tested on this observation.
    eligible = [x for x in prior if x["frozen_at"] < batch["created"]]
    frozen = eligible[-1] if eligible else None
    if frozen:
        train = batches[: len(eligible)]
        require(
            all(x["slot"] == study.DEVELOPMENT[slot] for x in train)
            and frozen["previous"] == pins[: len(eligible) - 1]
            and frozen["models"] == study.fit(study.DEVELOPMENT[slot], train)
            and {r["source"] for prev in train for r in prev["rows"]}.isdisjoint(
                r["source"] for r in batch["rows"]
            ),
            "STUDY_SPLIT",
        )
    if slot in (1, 2):
        result = dict(previous=pins)
        if slot == 1:
            result["representation"] = study.development_question(batch, eligible)
        result["models"] = study.fit(slot, [*batches, batch])
        return result
    require(len(eligible) == len(prior), "STUDY_LATE_VALIDATION")
    models = frozen["models"] if frozen else {}
    return dict(
        frozen_plan=pins[-1] if pins else None,
        scores=[study.score(slot, row, models) for row in batch["rows"]],
    )


def require_history(store, run, slot, record, reason="STUDY_HISTORY_CHANGED"):
    development = slot in (1, 2)
    cutoff = record["frozen_at"] if development else run.created
    prior = _published_history(store, run, slot, cutoff)
    pins = _pins(prior)
    if development:
        require(record["previous"] == pins, reason)
    else:
        require(
            record["frozen_plan"] == (pins[-1] if pins else None)
            and (not prior or prior[-1]["previous"] == pins[:-1]),
            reason,
        )
    return pins


def file_snapshot(paths):
    """Process-local identities of the files behind an already checked verdict."""
    return {path: file_identity(b.source._regular(path)) for path in paths}


@contextmanager
def original_inputs(reason):
    # Capture before each semantic read, including previous episodes read
    # through _history and forward_test. Repeated reads must agree.
    files = {}

    def record(path, *, missing=False):
        identity = None if missing else file_identity(b.source._regular(path))
        require(files.setdefault(path, identity) == identity, reason)

    with observe_sources(record):
        yield files
    if files:
        check_snapshot(files, reason)


def check_snapshot(snapshot, reason):
    require(snapshot, reason)
    present = {path: info for path, info in snapshot.items() if info is not None}
    require(file_snapshot(present) == present, reason)
    check_market_results(present, reason)
    check_ddo_results(_ddo_groups(present), reason)
    # A missing read or witness is itself an input to a diagnostic verdict.
    # Only ENOENT counts as absence. A dangling symlink is a change too.
    for path in snapshot.keys() - present.keys():
        require(path.resolve() == path, reason)
        try:
            path.lstat()
        except FileNotFoundError:
            continue
        raise ValueError(reason)


def replay_snapshot(snapshot, reason):
    # Only B permits publication after an otherwise valid projection.
    # Stage its identity locally. It must also appear in the freshly
    # validated projection before replacing the old absence in the cache.
    expected = snapshot.copy()
    for path, identity in snapshot.items():
        if identity is None and path.parent.parent == b.STORE:
            try:
                path.lstat()
            except FileNotFoundError:
                continue
            expected.update(file_snapshot([path]))
    check_snapshot(expected, reason)
    return expected


def require_replay(store, previous, expected, actual, reason):
    # A previously absent B receipt can bring its independently verified
    # retry evidence with it. Never rebind an already observed publication.
    for source, identity in previous.items():
        if identity is None and source.parent.parent == b.STORE and expected[source] is not None:
            pin = _retry_path(store, source.parent.name)
            if pin in actual and pin not in previous:
                expected.update(file_snapshot([pin]))
    require(expected == actual, reason)


def verify_receipt(store, run, slot, digest, *, completion=None):
    record = _bound_study(store, run.session(slot))
    require(digest_v1(record) == digest, "STUDY_RECEIPT_CHANGED")
    pins = require_history(store, run, slot, record)
    # Bracket the last current-pair read with all the publications it depends
    # on. Validation uses the entire prefix behind the selected frozen rule.
    paths = []
    for session in [run.session(slot), *(item["session"] for item in pins)]:
        paths.extend((store / session / NAME, _binding_path(store, session)))
    files = file_snapshot(paths)
    require(_bound_study(store, run.session(slot)) == record, "STUDY_READBACK")
    check_snapshot(files, "STUDY_RECEIPT_CHANGED")
    if completion is not None:
        completion.update(digest=digest, economics=files)
    return pins


def supplement(base, store, approval, run, slot, report, results, receipt=None):
    _paths(base, store, approval)
    items = report["episodes"] if slot in (2, 5) else [report]
    require(
        len(items) == len(results) and all(r["status"] == "RESEARCH_VERIFIED" for r in results),
        "STUDY_NOT_VERIFIED",
    )
    path = store / run.session(slot) / NAME
    lock = store / f".economics-study-s{study.DEVELOPMENT[slot]}.lock"
    pin = _binding_path(store, run.session(slot))
    require_nonlive_write_paths_v1(lock, path, pin)
    for target in (lock, path, pin):
        require(target.resolve() == target, "STUDY_REDIRECT")
        if target.exists():
            b.source._regular(target)
    with b.exclusive_v1(lock), original_inputs("STUDY_RECEIPT_CHANGED") as originals:
        _paths(base, store, approval)
        existing = None
        if path.exists() or pin.parent.exists():
            existing = _bound_study(store, run.session(slot))
        # Cached research rows may be reused, but their economic verdict
        # must still refer to the exact receipt and replay its inputs.
        previous = receipt.get("digest") if receipt is not None else None
        if previous is not None:
            require(
                existing is not None and previous == digest_v1(existing),
                "STUDY_RECEIPT_CHANGED",
            )
        expected = None
        if receipt is not None and "originals" in receipt:
            expected = replay_snapshot(receipt["originals"], "STUDY_RECEIPT_CHANGED")
        batch = _batch(store, run, slot, [r["review_key"] for r in items], results)
        if existing:
            # Scheduler retries do not create a new case or change the original freeze.
            require(1 <= existing["batch"]["attempt"] <= run.attempt, "STUDY_ATTEMPT")
            batch["attempt"] = existing["batch"]["attempt"]
        cutoff = run.created
        if slot in (1, 2):
            cutoff = existing["frozen_at"] if existing else time.time()
        with replay_point("study_compute"):
            prior = _history(store, run, slot, cutoff)
            result = _result(batch, prior)
        frozen = existing["frozen_at"] if existing else time.time()
        require(batch["completed"] <= frozen <= time.time() and cutoff <= frozen, "STUDY_CLOCK")
        record = dict(
            schema="scheduled_economics_study.v1",
            authority="NONE",
            role=b.ROLES[slot],
            batch=batch,
            frozen_at=frozen,
            action="HOLD",
            productive_apply_authorized=False,
            independent_quality_proven=False,
            **result,
        )
        _paths(base, store, approval)
        if existing is None:
            # Publish the commitment first. An interrupted pair stays blocked
            # rather than permitting a retry to choose another freeze.
            binding = _binding(record)

            def check_history():
                if originals:
                    check_snapshot(originals, "STUDY_RECEIPT_CHANGED")
                _paths(base, store, approval)
                require_history(store, run, slot, record)

            def check_binding():
                check_history()
                require(_read(pin) == binding, "STUDY_BINDING_READBACK")

            check_history()
            publish_v1(pin, binding, before_link=check_history)
            publish_v1(path, record, before_link=check_binding)
        else:
            require(
                digest_v1(existing) == digest_v1(record),
                "STUDY_REPLAY_CHANGED" if previous is not None else "RESEARCH_IMMUTABLE_CONFLICT",
            )
        verified = {}
        with replay_point("study_readback"):
            verify_receipt(store, run, slot, digest_v1(record), completion=verified)
        if existing:
            _retry_evidence(store, run, record, verified=originals)
        if expected is not None:
            require_replay(
                store, receipt["originals"], expected, originals, "STUDY_RECEIPT_CHANGED"
            )
    if receipt is not None:
        if originals:
            verified["originals"] = originals
            verified["economics"].update(originals)
        receipt.update(verified)
    summary = dict(status="OFFLINE_VERIFIED", role=record["role"], cases=len(items))
    if slot in (1, 2):
        summary["models"] = len(result["models"])
        if slot == 1:
            summary["question"] = result["representation"]["cycle"]["routing_result"][
                "semantic_routing_class"
            ]
    else:
        summary["scores"] = [s["status"] for s in result["scores"]]
    return summary
