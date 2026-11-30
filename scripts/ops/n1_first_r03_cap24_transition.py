"""Prepare or commit a same-contract Cap24 handoff on a parked first R03.

Run this maintenance file with the registered checkout's scripts/pt. A plan
reads that checkout's own Cap24, portfolio, request and budget contracts. Apply
requires its exact plan digest and the registered HOST signer. The immutable
input manifest remains available. The returned successor manifest uses the
ordinary Mac host entry point and all its existing admission checks.
"""

import argparse
from dataclasses import asdict, replace
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import time

# Executing a maintenance file outside the pinned tree puts the script's
# directory on sys.path. Load the owners from the launcher's own checkout.
if __name__ == "__main__" and not __package__:
    checkout = Path(sys.prefix).parent
    if checkout != Path.cwd() or not (checkout / "scripts/pt").is_file():
        raise SystemExit("Use the registered checkout's scripts/pt launcher")
    sys.path.insert(0, str(checkout))

from src.ops import n1_mac_host_service_v2 as mac
from src.ops.filegate_recovery_authority_v1 import _signed, _verify
from src.ops.gates.risk_gate import canonical_kill_switch_state_path
from src.ops.managed_fault_recovery_v1 import _read_managed_signing_key
from src.ops.managed_filegate_v1 import canonical_json_text
from src.ops.n1_first_host_v1 import HOST_MARKER, first_host_digest, require_initial_sources
from src.ops.productive_reconciliation_runtime_binding_v1.first_r03_portfolio_v1 import (
    require_first_portfolio,
)
from src.ops.productive_reconciliation_runtime_binding_v1.persistence_v1 import (
    read_verified_portfolio_v1,
)


def _candidate(manifest, bound, now):
    return _candidate_from_root(
        Path(manifest.runtime_config["roots"]["cap24_productivity_root"]),
        manifest.bounds.repository_sha,
        bound,
        now,
    )


def _candidate_from_root(root, revision, bound, now):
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


def _plan(manifest, stop, registration, journal, clock):
    writer, confirmed, old = mac._first_r03_context(manifest, clock)
    if confirmed != stop:
        raise ValueError("FIRST_R03_STOP_CHANGED")
    require_initial_sources(registration, stop["scope"])
    owner = Path(stop["scope"]["host"])
    revision = manifest.bounds.repository_sha
    budget = mac.read_budget_revision_read_only_v1(
        owner / "owner",
        account_identity=stop["scope"]["account"],
        sequence=1,
        expected_digest=registration["budget_revision"],
    )
    original = budget["state"]["lane_bindings"]["LANE_1"]["bound"]
    if (original["instrument_id"], original["venue_native_id"]) != (
        old.instrument_id,
        old.venue_native_id,
    ):
        raise ValueError("FIRST_R03_ORIGINAL_CONTRACT_CHANGED")
    if not journal and original != old.to_dict():
        raise ValueError("FIRST_R03_ORIGINAL_SELECTION_CHANGED")
    portfolio_root = owner / "reconciliation"
    portfolio, _ = read_verified_portfolio_v1(revision, portfolio_root)
    evidence = require_first_portfolio(portfolio_root, stop, portfolio, revision)
    fresh, end = _candidate(manifest, old, clock())
    if fresh.selection_id == original["selection_id"] or any(
        record["approval"]["body"]["to_selection"] == fresh.selection_id for record in journal
    ):
        raise ValueError("FIRST_R03_CAP24_SELECTION_ALREADY_USED")
    document = mac.build_mac_host_manifest_v2(
        host_id=manifest.bounds.host_id,
        state_root=manifest.state_root,
        expires_at_unix=manifest.bounds.expires_at_unix,
        runtime_config={**manifest.runtime_config, "bound": fresh.to_dict()},
        checkpoint=None,
        registered_flat_start=True,
        filegate_path=writer.state_path,
        filegate_revision=manifest.filegate_revision,
        filegate_authority_root=writer.root,
    )
    expected_bounds = {
        **asdict(manifest.bounds),
        "runtime_config_digest": document["bounds"]["runtime_config_digest"],
    }
    if document["bounds"] != expected_bounds:
        raise ValueError("FIRST_R03_CAP24_HOST_LIMITS_CHANGED")
    body = {
        "purpose": "n1.first_r03.same_contract_cap24.v1",
        "stop": first_host_digest(stop),
        "previous_registration": first_host_digest(registration),
        "original_selection": original["selection_id"],
        "portfolio": evidence["post_state_digest"],
        "from_selection": old.selection_id,
        "to_selection": fresh.selection_id,
        "manifest": first_host_digest(document),
        "bounds": first_host_digest(document["bounds"]),
    }
    return body, document, min(end, manifest.bounds.expires_at_unix)


def _publish_once(writer, path, document):
    try:
        writer._publish_json(path, document, create_only=True)
    except FileExistsError:
        if path.is_symlink() or path.read_bytes() != canonical_json_text(document).encode():
            raise ValueError("FIRST_R03_CAP24_EXISTING_FILE_MISMATCH")


def inspect_predecessor(manifest_path, *, stop_id, source_revision):
    """Read the signed parked portfolio from another checkout without admitting it for startup."""
    writer = mac.configured_filegate_writer_v1(Path(canonical_kill_switch_state_path()))
    if writer is None:
        raise ValueError("FIRST_R03_CAP24_REGISTERED_HOST_REQUIRED")
    stop = writer.inspect_stop_v1()
    if stop["stop_id"] != stop_id:
        raise ValueError("FIRST_R03_CAP24_STOP_MISMATCH")
    with writer.first_r03_portfolio_commit_v1(stop), writer._database(readonly=True) as conn:
        binding, _ = writer._head(conn)
        journal = binding.get("first_cap24_transitions")
        if not journal:
            raise ValueError("FIRST_R03_CAP24_SIGNED_PREDECESSOR_REQUIRED")
        entry = journal[-1]
        body = _verify(entry["approval"], binding["owners"]["HOST"])
        from src.ops.n1_first_r03_successor_v1 import RECORD, checked_record

        registered = binding["first_host"]
        if RECORD in binding:
            _, successor = checked_record(
                binding, mac.load_bounded_continuous_run_owner_go_decision_v1()
            )
            if successor["origin_revision"] != source_revision:
                raise ValueError("FIRST_R03_SUCCESSOR_ORIGIN_REVISION_MISMATCH")
            registered = binding[RECORD]["previous"]
        if (
            body.get("purpose") != "n1.first_r03.same_contract_cap24.v1"
            or body["stop"] != first_host_digest(stop)
            or body["previous_registration"] != first_host_digest(entry["previous"])
            or registered != {**entry["previous"], "bounds_digest": body["bounds"]}
            or manifest_path != writer.root / ("first-cap24-" + body["manifest"] + ".json")
            or manifest_path.resolve(strict=True) != manifest_path
        ):
            raise ValueError("FIRST_R03_CAP24_PREDECESSOR_MISMATCH")
        doc = json.loads(manifest_path.read_bytes())
        if (
            first_host_digest(doc) != body["manifest"]
            or first_host_digest(doc["bounds"]) != body["bounds"]
            or doc["bounds"]["repository_sha"] != source_revision
            or doc["runtime_request_config"]["repository_sha"] != source_revision
            or doc["runtime_request_config"]["bound"]["selection_id"] != body["to_selection"]
            or doc["filegate"]["authority_root"] != str(writer.root)
            or doc["filegate"]["path"] != str(writer.state_path)
        ):
            raise ValueError("FIRST_R03_CAP24_ORIGIN_MANIFEST_MISMATCH")
        portfolio_root = Path(stop["scope"]["host"]) / "reconciliation"
        portfolio, manifest_digest = read_verified_portfolio_v1(source_revision, portfolio_root)
        evidence = require_first_portfolio(portfolio_root, stop, portfolio, source_revision)
        if (
            evidence["post_state_digest"] != body["portfolio"]
            or evidence["repository_sha"] != source_revision
            or writer.inspect_stop_v1() != stop
        ):
            raise ValueError("FIRST_R03_CAP24_ORIGIN_PORTFOLIO_MISMATCH")
        return {
            "stop_id": stop_id,
            "source_revision": source_revision,
            "portfolio_digest": body["portfolio"],
            "portfolio_manifest_digest": manifest_digest,
            "transition_digest": first_host_digest(body),
        }


def transition(manifest_path, *, stop_id, expected=None, host_seed_path=None, clock=time.time):
    """Compare-and-swap under the same writer lock as release and first claim."""
    if (expected is None) != (host_seed_path is None):
        raise ValueError("FIRST_R03_CAP24_EXPLICIT_COMMIT_REQUIRED")
    manifest = mac.load_mac_host_manifest_v2(manifest_path)
    writer = mac.configured_filegate_writer_v1(manifest.filegate_path)
    if writer is None or writer.root != manifest.filegate_authority_root or manifest.checkpoint:
        raise ValueError("FIRST_R03_CAP24_REGISTERED_HOST_REQUIRED")
    with writer._lock(), writer._database(readonly=expected is None) as conn:
        binding, head = writer._head(conn)
        stop = writer.inspect_stop_v1()
        reg = binding.get("first_host")
        if (
            not reg
            or head["stop"] != stop
            or stop["stop_id"] != stop_id
            or stop_id != reg["registration_id"]
            or stop["generation"] != 1
            or stop["causes"] != ["R03"]
            or head["projection"]["trigger_reason"] != "FILEGATE_PROVISIONED_BLOCKED"
        ):
            raise ValueError("FIRST_R03_CAP24_STOP_MISMATCH")
        marker = Path(reg["state_root"]) / HOST_MARKER
        journal = binding.get("first_cap24_transitions", [])
        key = None
        if expected is not None:
            key = _read_managed_signing_key(host_seed_path)
            if bytes(key.verify_key).hex() != binding["owners"]["HOST"]:
                raise ValueError("FIRST_R03_CAP24_HOST_SIGNER_MISMATCH")
        last = journal[-1] if journal else None
        if expected and last and expected == first_host_digest(last["approval"]["body"]):
            # SQLite committed before a possible interruption publishing the marker.
            # Only finish the already committed transition for this predecessor.
            body = _verify(last["approval"], binding["owners"]["HOST"])
            if (
                body["bounds"] != reg["bounds_digest"]
                or first_host_digest(asdict(manifest.bounds)) != last["previous"]["bounds_digest"]
                or first_host_digest(last["previous"]) != body["previous_registration"]
                or body["stop"] != first_host_digest(stop)
            ):
                raise ValueError("FIRST_R03_CAP24_REPLAY_MISMATCH")
            previous = last["previous"]
        else:
            body, document, deadline = _plan(manifest, stop, reg, journal, clock)
            digest = first_host_digest(body)
            if expected is None:
                return {"ok": True, "plan": body, "transition_digest": digest}
            if digest != expected:
                raise ValueError("FIRST_R03_CAP24_PLAN_CHANGED")
            approval = _signed(body, key)
            _verify(approval, binding["owners"]["HOST"])
            path = writer.root / ("first-cap24-" + body["manifest"] + ".json")
            _publish_once(writer, path, document)
            successor = mac.load_mac_host_manifest_v2(path)
            prepared = successor.prepare_request(1, successor.state_root / "attempts/1")
            if mac.unattended_request_digest_v1(prepared) != successor.bounds.runtime_config_digest:
                raise ValueError("FIRST_R03_CAP24_REQUEST_CHANGED")
            mac._require_cap24(
                prepared.request["config"],
                prepared.request["bound"],
                successor.bounds.repository_sha,
                now=clock(),
            )
            require_initial_sources(reg, stop["scope"])
            if clock() >= deadline or writer.inspect_stop_v1() != stop:
                raise ValueError("FIRST_R03_CAP24_PLAN_EXPIRED")
            previous = reg
            reg = {**previous, "bounds_digest": body["bounds"]}
            binding["first_cap24_transitions"] = [
                *journal,
                {"previous": previous, "approval": approval},
            ]
            binding["first_host"] = reg
            with conn:
                conn.execute(
                    "UPDATE authority SET binding = ? WHERE singleton = 1",
                    (canonical_json_text(binding),),
                )
        path = writer.root / ("first-cap24-" + body["manifest"] + ".json")
        if (
            path.is_symlink()
            or first_host_digest(json.loads(path.read_bytes())) != body["manifest"]
        ):
            raise ValueError("FIRST_R03_CAP24_MANIFEST_CHANGED")
        if marker.is_symlink():
            raise ValueError("N1_FIRST_HOST_MARKER_MISMATCH")
        if json.loads(marker.read_bytes()) == previous:
            require_initial_sources(previous, stop["scope"])
            writer._publish_json(marker, reg)
        require_initial_sources(reg, stop["scope"])
        if writer.first_host_registration_v1() != reg or writer.inspect_stop_v1() != stop:
            raise ValueError("FIRST_R03_CAP24_READBACK_MISMATCH")
        return {
            "ok": True,
            "stop_id": stop_id,
            "manifest": str(path),
            "transition_digest": expected,
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", required=True, type=Path)
    parser.add_argument("--stop-id", required=True)
    parser.add_argument("--expected-transition")
    parser.add_argument("--host-seed-path", type=Path)
    parser.add_argument("--inspect-origin-revision", help="Read the signed historical portfolio")
    parser.add_argument("--released-generation-two", action="store_true")
    args = parser.parse_args()
    if args.released_generation_two and args.inspect_origin_revision:
        parser.error("choose one transition mode")
    if args.inspect_origin_revision is not None:
        if args.expected_transition is not None or args.host_seed_path is not None:
            parser.error("--inspect-origin-revision cannot be combined with commit arguments")
        result = inspect_predecessor(
            args.manifest, stop_id=args.stop_id, source_revision=args.inspect_origin_revision
        )
    else:
        handler = transition
        if args.released_generation_two:
            from scripts.ops.n1_first_r03_released_cap24 import transition as handler
        result = handler(
            args.manifest,
            stop_id=args.stop_id,
            expected=args.expected_transition,
            host_seed_path=args.host_seed_path,
        )
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
