"""One same-instrument renewal after release of the Owner-authorized first R03."""

from dataclasses import asdict
from pathlib import Path
import json
import time

from scripts.ops.n1_first_r03_cap24_transition import _candidate, _publish_once
from scripts.ops.n1_first_r03_checkout_successor import _document
from src.ops import n1_mac_host_service_v2 as mac
from src.ops import n1_first_r03_successor_v1 as owner
from src.ops import n1_first_r03_revision_cap24_v1 as revision_cap24
from src.ops import n1_first_r03_released_revision_v1 as revision
from src.ops.filegate_recovery_authority_v1 import _signed, _verify
from src.ops.managed_fault_recovery_v1 import _read_managed_signing_key
from src.ops.managed_filegate_v1 import canonical_json_text
from src.ops.productive_reconciliation_runtime_binding_v1.persistence_v1 import (
    read_verified_portfolio_v1,
)
from src.ops.n1_first_host_v1 import (
    HOST_MARKER,
    first_host_digest as digest,
    require_initial_sources,
)


def transition(manifest_path, *, stop_id, expected=None, host_seed_path=None, clock=time.time):
    if (expected is None) != (host_seed_path is None):
        raise ValueError("FIRST_R03_CAP24_EXPLICIT_COMMIT_REQUIRED")
    m = mac.load_mac_host_manifest_v2(manifest_path)
    mac.startup_factory_v1.assert_current_productive_29p_execution_identity_v1(
        declared_origin_main_sha=m.bounds.repository_sha
    )
    writer = mac.configured_filegate_writer_v1(m.filegate_path)
    if writer is None or writer.root != m.filegate_authority_root or m.checkpoint is not None:
        raise ValueError("FIRST_R03_CAP24_REGISTERED_HOST_REQUIRED")
    decision = mac.load_bounded_continuous_run_owner_go_decision_v1()
    with writer._lock(), writer._database(readonly=expected is None) as conn:
        binding, head = writer._head(conn)
        after_revision = revision.RECORD in binding
        parent, renewal, purpose = revision_cap24.renewal_contract(binding)
        record = renewal if after_revision else owner.G2_RECORD
        if after_revision:
            _, old, previous, source_doc = revision_cap24.predecessor(
                binding, head, conn, mac.REPO, decision, writer
            )
            if record not in binding and binding["first_host"] != previous:
                raise ValueError("FIRST_R03_RELEASED_CAP24_PREDECESSOR_MISMATCH")
        else:
            if revision_cap24.RECORD in binding:
                raise ValueError("FIRST_R03_CAP24_MISSING_REVISION")
            _, old = owner.checked_record(binding, decision)
            previous = {**binding[owner.RECORD]["previous"], "bounds_digest": old["bounds"]}
        release = owner.released_generation(conn, head, stop_id)
        reg = binding["first_host"]
        marker = m.state_root / HOST_MARKER
        if (
            stop_id != reg["registration_id"]
            or str(m.state_root) != reg["state_root"]
            or str(mac.REPO) != old["checkout"]
            or m.bounds.repository_sha != old["revision"]
            or digest(asdict(m.bounds)) != old["bounds"]
            or digest(m.runtime_config) != old["runtime_config"]
            or m.filegate_revision != mac._manifest_filegate_revision(m)
            or not writer._matches(head)
            or writer._has_pending_kill()
            or conn.execute("SELECT 1 FROM events WHERE kind='FIRST_ATTEMPT'").fetchone()
        ):
            raise ValueError("FIRST_R03_RELEASED_CAP24_PREDECESSOR_MISMATCH")
        if expected is not None:
            key = _read_managed_signing_key(host_seed_path)
            if bytes(key.verify_key).hex() != binding["owners"]["HOST"]:
                raise ValueError("FIRST_R03_CAP24_HOST_SIGNER_MISMATCH")
        stored = binding.get(record)
        if stored:
            body = _verify(stored, binding["owners"]["HOST"])
            if (
                expected != digest(body)
                or body["release"] != release
                or body["projection"] != m.filegate_revision
            ):
                raise ValueError("FIRST_R03_RELEASED_CAP24_ALREADY_REGISTERED")
        else:
            require_initial_sources(reg, binding["scope"])
            portfolio, bundle = read_verified_portfolio_v1(
                old["origin_revision"], Path(binding["scope"]["host"]) / "reconciliation"
            )
            if portfolio.digest() != old["portfolio"] or bundle != old["portfolio_manifest"]:
                raise ValueError("FIRST_R03_RELEASED_CAP24_PORTFOLIO_CHANGED")
            req = m.prepare_request(1, m.state_root / "attempts/1")
            before = req.request["bound"]
            fresh, end = _candidate(m, before, clock())
            used = {
                entry["approval"]["body"][field]
                for entry in binding["first_cap24_transitions"]
                for field in ("original_selection", "from_selection", "to_selection")
            }
            if fresh.selection_id in used or binding["scope"]["instruments"] != [
                fresh.venue_native_id
            ]:
                raise ValueError("FIRST_R03_CAP24_SUCCESSOR_INVALID")
            config = {**m.runtime_config, "bound": fresh.to_dict()}
            doc = mac.build_mac_host_manifest_v2(
                host_id=m.bounds.host_id,
                state_root=m.state_root,
                expires_at_unix=m.bounds.expires_at_unix,
                runtime_config=config,
                checkpoint=None,
                registered_flat_start=True,
                filegate_path=m.filegate_path,
                filegate_revision=m.filegate_revision,
                filegate_authority_root=writer.root,
            )
            if doc["bounds"] != {
                **asdict(m.bounds),
                "runtime_config_digest": doc["bounds"]["runtime_config_digest"],
            }:
                raise ValueError("FIRST_R03_CAP24_HOST_LIMITS_CHANGED")
            body = dict(
                purpose=owner.G2_PURPOSE,
                generation=2,
                portfolio=old["portfolio"],
                stop_id=stop_id,
                release=release,
                projection=m.filegate_revision,
                successor=digest(binding[owner.RECORD]["approval"]),
                registration=digest(reg),
                from_selection=before.selection_id,
                to_selection=fresh.selection_id,
                bounds=digest(doc["bounds"]),
                runtime_config=digest(config),
                manifest=digest(doc),
            )
            reg = {**previous, "bounds_digest": body["bounds"], "selection_id": fresh.selection_id}
            if after_revision:
                reg["bound_digest"] = digest(config["bound"])
                body.update(
                    purpose=purpose,
                    successor=digest(revision_cap24.revision_envelope(binding, parent)),
                    revision=old["revision"],
                    previous_manifest=digest(source_doc),
                    new_registration=digest(reg),
                    valid_until=min(end, m.bounds.expires_at_unix),
                )
            if clock() >= min(end, m.bounds.expires_at_unix):
                raise ValueError("FIRST_R03_CAP24_OUTSIDE_WINDOW")
            if expected is None:
                return {"transition_digest": digest(body), "plan": body}
            if expected != digest(body):
                raise ValueError("FIRST_R03_CAP24_PLAN_CHANGED")
            path = writer.root / ("first-released-cap24-" + body["manifest"] + ".json")
            _publish_once(writer, path, doc)
            reloaded = mac.load_mac_host_manifest_v2(path)
            request = reloaded.prepare_request(1, m.state_root / "attempts/1")
            if mac.unattended_request_digest_v1(request) != reloaded.bounds.runtime_config_digest:
                raise ValueError("FIRST_R03_CAP24_REQUEST_CHANGED")
            mac._require_cap24(
                request.request["config"], request.request["bound"], old["revision"], now=clock()
            )
            binding[record] = _signed(body, key)
            binding["first_host"] = reg
            if after_revision:
                revision_cap24.checked_renewal(
                    binding, head, conn, reloaded, mac.REPO, decision, writer, now=clock()
                )
            else:
                owner.checked_record(binding, decision)
            if clock() >= min(end, m.bounds.expires_at_unix) or writer._has_pending_kill():
                raise ValueError("FIRST_R03_CAP24_PLAN_EXPIRED")
            with conn:
                conn.execute(
                    "UPDATE authority SET binding=? WHERE singleton=1",
                    (canonical_json_text(binding),),
                )
        path = writer.root / ("first-released-cap24-" + body["manifest"] + ".json")
        _document(path, body["manifest"])
        if after_revision and stored:
            revision_cap24.checked_renewal(
                binding,
                head,
                conn,
                mac.load_mac_host_manifest_v2(path),
                mac.REPO,
                decision,
                writer,
                now=clock(),
            )
        if not marker.is_symlink() and json.loads(marker.read_bytes()) == previous:
            require_initial_sources(previous, binding["scope"])
            writer._publish_json(marker, reg)
        require_initial_sources(reg, binding["scope"])
        if writer.first_host_registration_v1() != reg:
            raise ValueError("FIRST_R03_CAP24_READBACK_MISMATCH")
        return {"manifest": str(path), "transition_digest": expected, "stop_id": stop_id}
