"""One same-contract Cap24 renewal following the signed generation-two revision."""

from dataclasses import asdict, replace
from datetime import datetime, timezone
from pathlib import Path
import json
import time

from src.ops import n1_first_r03_released_revision_v1 as revision
from src.ops.filegate_recovery_authority_v1 import _verify
from src.ops.n1_first_host_v1 import first_host_digest as digest
from src.ops.single_selected_future_runtime_binding_v1.models_v1 import BoundInstrumentV1

RECORD = "first_r03_revision_cap24"
PURPOSE = "n1.first_r03.released_revision.cap24.v1"


SECOND_RECORD = "first_r03_second_revision_cap24"
SECOND_PURPOSE = "n1.first_r03.second_released_revision.cap24.v1"
THIRD_RECORD = "first_r03_third_revision_cap24"
THIRD_PURPOSE = "n1.first_r03.third_released_revision.cap24.v1"


FOLLOW_RECORD = "first_r03_following_revision_cap24"
FOLLOW_PURPOSE = "n1.first_r03.following_revision.cap24.v1"


def revision_envelope(binding, parent):
    if parent == revision.FOLLOW_RECORD:
        return binding[parent][-1]
    return binding[parent]


def renewal_contract(binding):
    if revision.FOLLOW_RECORD in binding:
        links = binding[revision.FOLLOW_RECORD]
        if (
            not isinstance(links, list)
            or not links
            or not all(
                k in binding
                for k in (revision.RECORD, revision.SECOND_RECORD, revision.THIRD_RECORD)
            )
            or any(k in binding for k in (RECORD, SECOND_RECORD, THIRD_RECORD))
        ):
            raise ValueError("FIRST_R03_FOLLOW_REVISION_CHAIN_REQUIRED")
        return revision.FOLLOW_RECORD, FOLLOW_RECORD, FOLLOW_PURPOSE
    if FOLLOW_RECORD in binding:
        raise ValueError("FIRST_R03_FOLLOW_REVISION_CHAIN_REQUIRED")
    if revision.THIRD_RECORD in binding:
        if (
            revision.RECORD not in binding
            or revision.SECOND_RECORD not in binding
            or RECORD in binding
            or SECOND_RECORD in binding
        ):
            raise ValueError("FIRST_R03_THIRD_REVISION_CHAIN_REQUIRED")
        return revision.THIRD_RECORD, THIRD_RECORD, THIRD_PURPOSE
    if THIRD_RECORD in binding:
        raise ValueError("FIRST_R03_THIRD_REVISION_CHAIN_REQUIRED")
    if revision.SECOND_RECORD in binding:
        if RECORD in binding or revision.RECORD not in binding:
            raise ValueError("FIRST_R03_SECOND_REVISION_CHAIN_REQUIRED")
        return revision.SECOND_RECORD, SECOND_RECORD, SECOND_PURPOSE
    if SECOND_RECORD in binding:
        raise ValueError("FIRST_R03_SECOND_REVISION_CHAIN_REQUIRED")
    return revision.RECORD, RECORD, PURPOSE


def candidate_from_root(root, revision, bound, now):
    from src.ops import n1_mac_host_service_v2 as mac

    epoch = datetime.fromtimestamp(now, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    publication = mac.inspect_selection_v1(
        productivity_root=root,
        repository_sha=revision,
        binding_epoch=epoch,
    )
    selected = publication.selection
    start, end = (
        datetime.strptime(t, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        for t in (selected.valid_from, selected.valid_until)
    )
    if not start.timestamp() <= now < end.timestamp():
        raise ValueError("FIRST_R03_CAP24_OUTSIDE_WINDOW")
    if (
        selected.venue_native_id != bound.venue_native_id
        or selected.instrument_id != bound.instrument_id
        or selected.selection_id == bound.selection_id
        or selected.open_position_present
        or selected.selected_future_count != 1
        or selected.max_positions_effective != 1
    ):
        raise ValueError("FIRST_R03_CAP24_SUCCESSOR_INVALID")
    return replace(
        bound,
        selection_id=selected.selection_id,
        selection_integrity_digest=selected.integrity_digest,
        selection_state=selected.state,
        ranking_snapshot_id=publication.ranking.ranking_snapshot_id,
        ranking_integrity_digest=publication.ranking.integrity_digest,
        ranking_policy_id=selected.ranking_policy_id,
        ranking_policy_version=selected.ranking_policy_version,
        upstream_rank_order_witness=selected.upstream_rank_order_witness,
        universe_snapshot_id=publication.universe.snapshot_id,
    ), end.timestamp()


def predecessor(binding, head, conn, root, decision, writer, *, historical=False):
    parent = revision.RECORD if historical else renewal_contract(binding)[0]
    return archived_revision(binding, head, conn, root, decision, writer, parent)


def archived_manifest(writer, manifest_digest):
    if (
        not isinstance(manifest_digest, str)
        or len(manifest_digest) != 64
        or any(c not in "0123456789abcdef" for c in manifest_digest)
    ):
        raise ValueError("FIRST_R03_REVISION_MANIFEST_CHANGED")
    path = writer.root / ("first-released-revision-" + manifest_digest + ".json")
    if path.resolve(strict=True) != path:
        raise ValueError("FIRST_R03_REVISION_MANIFEST_REDIRECTED")
    doc = json.loads(path.read_bytes())
    if digest(doc) != manifest_digest:
        raise ValueError("FIRST_R03_REVISION_MANIFEST_CHANGED")
    return doc


def archived_revision(binding, head, conn, root, decision, writer, parent):
    from src.ops import n1_first_r03_successor_v1 as owner, n1_mac_host_service_v2 as mac

    signed = _verify(revision_envelope(binding, parent), binding["owners"]["HOST"])
    doc = archived_manifest(writer, signed["manifest"])
    previous = {
        **binding[owner.RECORD]["previous"],
        "checkout": signed["checkout"],
        "repository_sha": signed["target"],
        "bounds_digest": signed["bounds"],
    }
    manifest = mac._parse_mac_host_manifest_v2(doc, root)
    check = {
        revision.RECORD: revision.checked_revision,
        revision.SECOND_RECORD: revision.checked_second_revision,
        revision.THIRD_RECORD: revision.checked_third_revision,
        revision.FOLLOW_RECORD: revision.checked_following_revisions,
    }[parent]
    policy, old = check(
        {**binding, "first_host": previous}, head, conn, manifest, root, decision, writer
    )
    return policy, old, previous, doc


def checked_renewal(binding, head, conn, manifest, root, decision, writer, *, now=None):
    policy, old, previous, source = predecessor(binding, head, conn, root, decision, writer)
    parent, record, purpose = renewal_contract(binding)
    approval = _verify(binding[record], binding["owners"]["HOST"])
    prior = source["runtime_request_config"]
    before = BoundInstrumentV1(**prior["bound"])
    now = time.time() if now is None else now
    fresh, end = candidate_from_root(
        Path(prior["roots"]["cap24_productivity_root"]), old["revision"], before, now
    )
    used = {
        entry["approval"]["body"][field]
        for entry in binding["first_cap24_transitions"]
        for field in ("original_selection", "from_selection", "to_selection")
    }
    if fresh.selection_id in used or now >= min(end, source["bounds"]["expires_at_unix"]):
        raise ValueError("FIRST_R03_REVISION_CAP24_HISTORY_OR_WINDOW")
    config = {**prior, "bound": fresh.to_dict()}
    bounds = {**source["bounds"], "runtime_config_digest": manifest.bounds.runtime_config_digest}
    doc = {**source, "runtime_request_config": config, "bounds": bounds}
    reg = {
        **previous,
        "bounds_digest": digest(bounds),
        "selection_id": fresh.selection_id,
        "bound_digest": digest(config["bound"]),
    }
    expected = dict(
        purpose=purpose,
        generation=2,
        portfolio=old["portfolio"],
        stop_id=previous["registration_id"],
        release=head["projection"]["filegate_release_sha256"],
        projection=source["filegate"]["revision"],
        successor=digest(revision_envelope(binding, parent)),
        registration=digest(previous),
        from_selection=before.selection_id,
        to_selection=fresh.selection_id,
        bounds=digest(bounds),
        runtime_config=digest(config),
        manifest=digest(doc),
        revision=old["revision"],
        previous_manifest=digest(source),
        new_registration=digest(reg),
        valid_until=min(end, bounds["expires_at_unix"]),
    )
    if (
        digest(approval) != digest(expected)
        or binding["first_host"] != reg
        or manifest.runtime_config != config
        or asdict(manifest.bounds) != bounds
        or manifest.filegate_revision != expected["projection"]
    ):
        raise ValueError("FIRST_R03_REVISION_CAP24_OWNER_SCOPE_MISMATCH")
    return policy, {
        **old,
        "selection": fresh.selection_id,
        "bounds": digest(bounds),
        "runtime_config": digest(config),
    }
