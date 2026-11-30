"""Register one new checkout and a fresh same-contract selection at the signed first stop."""

import argparse
import json
from pathlib import Path
import sys
import time

if __name__ == "__main__" and not __package__:
    checkout = Path(sys.prefix).parent
    if checkout != Path.cwd() or not (checkout / "scripts/pt").is_file():
        raise SystemExit("Use the successor checkout's scripts/pt")
    sys.path.insert(0, str(checkout))

from scripts.ops.n1_first_r03_cap24_transition import _candidate_from_root, _publish_once
from src.ops import n1_mac_host_service_v2 as mac
from src.ops.filegate_recovery_authority_v1 import _signed
from src.ops.full_core_live_path_composition_root_v1 import (
    current_productive_bounded_continuous_run_owner_go_wiring_v1 as owner,
)
from src.ops.gates.risk_gate import canonical_kill_switch_state_path
from src.ops.managed_fault_recovery_v1 import _read_managed_signing_key
from src.ops.managed_filegate_v1 import canonical_json_text
from src.ops.n1_first_host_v1 import (
    HOST_MARKER,
    first_host_digest,
    require_first_stop,
    require_initial_sources,
)
from src.ops.n1_first_r03_successor_v1 import PURPOSE, RECORD, checked_record, require_predecessor
from src.ops.productive_reconciliation_runtime_binding_v1.first_r03_portfolio_v1 import (
    require_first_portfolio,
)
from src.ops.productive_reconciliation_runtime_binding_v1.persistence_v1 import (
    read_verified_portfolio_v1,
)
from src.ops.single_selected_future_runtime_binding_v1.models_v1 import BoundInstrumentV1


def _document(path, digest):
    if path.resolve(strict=True) != path:
        raise ValueError("FIRST_R03_SUCCESSOR_MANIFEST_REDIRECTED")
    data = json.loads(path.read_bytes())
    if first_host_digest(data) != digest:
        raise ValueError("FIRST_R03_SUCCESSOR_MANIFEST_CHANGED")
    return data


def _plan(writer, binding, head, decision, revision, now):
    require_first_stop(binding, head)
    reg = binding["first_host"]
    stop = head["stop"]
    policy, predecessor = require_predecessor(binding, decision)
    reviewed = policy["reviewed_baseline"]
    valid, _ = owner.validate_bounded_continuous_run_owner_go_decision_v1(repo_root=mac.REPO)
    delta = owner._changed_paths_between_commits_v1(
        repo_root=mac.REPO, from_sha=reviewed, to_sha=revision
    )
    if (
        not valid
        or not owner._git_merge_base_is_ancestor_v1(
            repo_root=mac.REPO, ancestor_sha=reviewed, descendant_sha=revision
        )
        or "GIT_DIFF_FAILED" in delta
        or owner._immutable_surface_touched_v1(delta)
        or predecessor["stop"] != first_host_digest(stop)
        or predecessor["bounds"] != reg["bounds_digest"]
    ):
        raise ValueError("FIRST_R03_SUCCESSOR_OWNER_OR_SCOPE_DENIED")
    source = _document(
        writer.root / ("first-cap24-" + predecessor["manifest"] + ".json"), predecessor["manifest"]
    )
    old = source["bounds"]
    if old["repository_sha"] == revision or now >= old["expires_at_unix"]:
        raise ValueError("FIRST_R03_SUCCESSOR_REVISION_OR_WINDOW_INVALID")
    config = source["runtime_request_config"]
    old_bound = BoundInstrumentV1(**config["bound"])
    portfolio = Path(stop["scope"]["host"]) / "reconciliation"
    saved, bundle = read_verified_portfolio_v1(old["repository_sha"], portfolio)
    require_first_portfolio(portfolio, stop, saved, old["repository_sha"])
    if saved.digest() != predecessor["portfolio"]:
        raise ValueError("FIRST_R03_SUCCESSOR_ORIGINAL_PORTFOLIO_CHANGED")
    roots = dict(config["roots"])
    target = Path(roots["cap24_productivity_root"]).parent / ("cap24-" + revision)
    bound, end = _candidate_from_root(target, revision, old_bound, now)
    if bound.selection_id in {predecessor["original_selection"], predecessor["from_selection"]}:
        raise ValueError("FIRST_R03_SUCCESSOR_SELECTION_REUSED")
    roots["cap24_productivity_root"] = str(target)
    ledger = mac.ledger_paths.resolve_canonical_f1_m9_productive_apply_ledger_paths_v1(
        repo_root=mac.REPO
    )
    roots["f1_m9_ledger_root"] = str(ledger.apply_ledger_path.parent)
    config = {**config, "bound": bound.to_dict(), "roots": roots, "repository_sha": revision}
    doc = mac.build_mac_host_manifest_v2(
        host_id=old["host_id"],
        state_root=Path(reg["state_root"]),
        expires_at_unix=old["expires_at_unix"],
        runtime_config=config,
        checkpoint=None,
        registered_flat_start=True,
        filegate_path=writer.state_path,
        filegate_revision=source["filegate"]["revision"],
        filegate_authority_root=writer.root,
    )
    if doc["bounds"] != {
        **old,
        "repository_sha": revision,
        "runtime_config_digest": doc["bounds"]["runtime_config_digest"],
    }:
        raise ValueError("FIRST_R03_SUCCESSOR_LIMITS_CHANGED")
    body = dict(
        purpose=PURPOSE,
        predecessor=policy["signed_predecessor"],
        stop=first_host_digest(stop),
        previous_registration=first_host_digest(reg),
        origin_revision=old["repository_sha"],
        revision=revision,
        checkout=str(mac.REPO),
        portfolio=saved.digest(),
        portfolio_manifest=bundle,
        runtime_config=first_host_digest(config),
        bounds=first_host_digest(doc["bounds"]),
        manifest=first_host_digest(doc),
        selection=bound.selection_id,
    )
    return body, doc, min(end, old["expires_at_unix"])


def register(*, stop_id, revision, expected=None, seed=None, clock=time.time):
    if (expected is None) != (seed is None):
        raise ValueError("FIRST_R03_SUCCESSOR_EXACT_APPROVAL_REQUIRED")
    mac.startup_factory_v1.assert_current_productive_29p_execution_identity_v1(
        declared_origin_main_sha=revision
    )
    decision = owner.load_bounded_continuous_run_owner_go_decision_v1(repo_root=mac.REPO)
    writer = mac.configured_filegate_writer_v1(Path(canonical_kill_switch_state_path()))
    if not writer:
        raise ValueError("FIRST_R03_SUCCESSOR_AUTHORITY_REQUIRED")
    with writer._lock(), writer._database(readonly=expected is None) as conn:
        binding, head = writer._head(conn)
        stop = writer.inspect_stop_v1()
        if (
            stop != head["stop"]
            or stop["stop_id"] != stop_id
            or stop["generation"] != 1
            or stop["causes"] != ["R03"]
        ):
            raise ValueError("FIRST_R03_SUCCESSOR_STOP_MISMATCH")
        key = _read_managed_signing_key(seed) if seed else None
        if key and bytes(key.verify_key).hex() != binding["owners"]["HOST"]:
            raise ValueError("FIRST_R03_SUCCESSOR_HOST_SIGNER_MISMATCH")
        if RECORD in binding:
            _, body = checked_record(binding, decision)
            if (
                revision != body["revision"]
                or body["checkout"] != str(mac.REPO)
                or expected != first_host_digest(body)
            ):
                raise ValueError("FIRST_R03_SUCCESSOR_ALREADY_REGISTERED")
            previous = binding[RECORD]["previous"]
        else:
            body, doc, end = _plan(writer, binding, head, decision, revision, clock())
            digest = first_host_digest(body)
            if expected is None:
                return {"transition_digest": digest, "plan": body}
            if digest != expected:
                raise ValueError("FIRST_R03_SUCCESSOR_PLAN_CHANGED")
            previous = binding["first_host"]
            path = writer.root / ("first-successor-" + body["manifest"] + ".json")
            _publish_once(writer, path, doc)
            m = mac.load_mac_host_manifest_v2(path)
            req = m.prepare_request(1, m.state_root / "attempts/1")
            if mac.unattended_request_digest_v1(req) != m.bounds.runtime_config_digest:
                raise ValueError("FIRST_R03_SUCCESSOR_REQUEST_CHANGED")
            mac._require_cap24(req.request["config"], req.request["bound"], revision, now=clock())
            newer = {**previous, "bounds_digest": body["bounds"]}
            binding[RECORD] = {"previous": previous, "approval": _signed(body, key)}
            binding["first_host"] = newer
            checked_record(binding, decision)
            require_initial_sources(previous, stop["scope"])
            if writer.inspect_stop_v1() != stop or clock() >= end:
                raise ValueError("FIRST_R03_SUCCESSOR_PLAN_EXPIRED")
            with conn:
                conn.execute(
                    "UPDATE authority SET binding=? WHERE singleton=1",
                    (canonical_json_text(binding),),
                )
        path = writer.root / ("first-successor-" + body["manifest"] + ".json")
        _document(path, body["manifest"])
        marker = Path(previous["state_root"]) / HOST_MARKER
        if marker.is_symlink():
            raise ValueError("N1_FIRST_HOST_MARKER_MISMATCH")
        if json.loads(marker.read_bytes()) == previous:
            require_initial_sources(previous, stop["scope"])
            writer._publish_json(marker, binding["first_host"])
        require_first_stop(binding, head)
        if (
            writer.inspect_stop_v1() != stop
            or writer.first_host_registration_v1() != binding["first_host"]
        ):
            raise ValueError("FIRST_R03_SUCCESSOR_READBACK_MISMATCH")
        return {"manifest": str(path), "transition_digest": expected, "stop_id": stop_id}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stop-id", required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--expected-transition")
    parser.add_argument("--host-seed-path", type=Path)
    args = parser.parse_args()
    print(
        json.dumps(
            register(
                stop_id=args.stop_id,
                revision=args.revision,
                expected=args.expected_transition,
                seed=args.host_seed_path,
            ),
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
