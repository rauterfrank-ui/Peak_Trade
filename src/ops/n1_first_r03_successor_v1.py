"""One HOST-signed checkout succession under the bounded Owner's deployment-specific decision."""

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import asdict
import json

from src.ops import n1_first_r03_released_revision_v1 as released_revision
from src.ops import n1_first_r03_revision_cap24_v1 as revision_cap24
from src.ops.filegate_recovery_authority_v1 import _verify
from src.ops.managed_filegate_v1 import configured_filegate_writer_v1
from src.ops.n1_first_host_v1 import HOST_MARKER, first_host_digest

RECORD = "first_r03_checkout_successor"
G2_RECORD = "first_r03_released_cap24"
G2_PURPOSE = "n1.first_r03.released_cap24.v1"
PURPOSE = "n1.first_r03.checkout_successor.v1"
_scope = ContextVar("registered_first_r03_owner_scope", default=None)


def scoped_baseline(root, revision, decision):
    scope = _scope.get()
    if scope and scope == (root.resolve(), revision, decision.get("first_r03_successor")):
        return scope[2]["reviewed_baseline"]
    return decision.get("baseline_origin_main_sha")


def require_predecessor(binding, decision):
    policy = decision.get("first_r03_successor")
    journal = binding.get("first_cap24_transitions")
    if not policy or not journal:
        raise ValueError("FIRST_R03_SUCCESSOR_OWNER_DECISION_REQUIRED")
    approval = journal[-1]["approval"]
    if first_host_digest(approval) != policy["signed_predecessor"]:
        raise ValueError("FIRST_R03_SUCCESSOR_PREDECESSOR_DENIED")
    body = _verify(approval, binding["owners"]["HOST"])
    if body["purpose"] != "n1.first_r03.same_contract_cap24.v1" or body[
        "previous_registration"
    ] != first_host_digest(journal[-1]["previous"]):
        raise ValueError("FIRST_R03_SUCCESSOR_PREDECESSOR_DENIED")
    return policy, body


def checked_record(binding, decision):
    policy, predecessor = require_predecessor(binding, decision)
    record = binding[RECORD]
    body = _verify(record["approval"], binding["owners"]["HOST"])
    old = record["previous"]
    current = binding["first_host"]
    if G2_RECORD in binding:
        renewal = _verify(binding[G2_RECORD], binding["owners"]["HOST"])
        previous = {**old, "bounds_digest": body["bounds"]}
        if (
            renewal["purpose"] != G2_PURPOSE
            or renewal["generation"] != 2
            or renewal["portfolio"] != body["portfolio"]
            or renewal["registration"] != first_host_digest(previous)
            or renewal["successor"] != first_host_digest(record["approval"])
            or renewal["stop_id"] != previous["registration_id"]
            or renewal["from_selection"] != body["selection"]
            or renewal["to_selection"] == body["selection"]
            or current
            != {
                **previous,
                "bounds_digest": renewal["bounds"],
                "selection_id": renewal["to_selection"],
            }
        ):
            raise ValueError("FIRST_R03_RELEASED_CAP24_REGISTRATION_MISMATCH")
        current = previous
    if (
        body["purpose"] != PURPOSE
        or body["predecessor"] != policy["signed_predecessor"]
        or body["stop"] != predecessor["stop"]
        or body["portfolio"] != predecessor["portfolio"]
        or old
        != {
            **binding["first_cap24_transitions"][-1]["previous"],
            "bounds_digest": predecessor["bounds"],
        }
        or first_host_digest(old) != body["previous_registration"]
        or current != {**old, "bounds_digest": body["bounds"]}
    ):
        raise ValueError("FIRST_R03_SUCCESSOR_REGISTRATION_MISMATCH")
    return policy, body


def original_portfolio_record(writer, revision, stop):
    from src.ops.full_core_live_path_composition_root_v1.current_productive_bounded_continuous_run_owner_go_wiring_v1 import (
        load_bounded_continuous_run_owner_go_decision_v1,
    )

    with writer._database(readonly=True) as conn:
        binding, head = writer._head(conn)
        if RECORD not in binding:
            return None
        _, body = checked_record(binding, load_bounded_continuous_run_owner_go_decision_v1())
        if (
            head["stop"] != stop
            or first_host_digest(stop) != body["stop"]
            or revision != body["revision"]
        ):
            raise ValueError("FIRST_R03_SUCCESSOR_PORTFOLIO_SCOPE_MISMATCH")
        return body


def released_generation(conn, head, stop_id):
    release = head["projection"].get("filegate_release_sha256")
    events = conn.execute(
        "SELECT generation,kind,id FROM events WHERE generation IN (1,2) AND kind IN ('KILL','RELEASE') ORDER BY generation"
    ).fetchall()
    if (
        head["generation"] != 2
        or head["stop"] is not None
        or not release
        or events != [(1, "KILL", stop_id), (2, "RELEASE", release)]
    ):
        raise ValueError("FIRST_R03_RELEASED_CAP24_RELEASE_MISMATCH")
    return release


@contextmanager
def registered_owner_scope(manifest, root, decision):
    """Install the reviewed baseline only inside dispatch for the registered flat request."""
    writer = configured_filegate_writer_v1(manifest.filegate_path)
    token = None
    if writer and manifest.checkpoint is None and writer.root == manifest.filegate_authority_root:
        writer._validate_paths()
        with writer._database(readonly=True) as conn:
            conn.execute("BEGIN")
            binding, head = writer._head(conn)
            if (
                binding.get(RECORD, {}).get("approval", {}).get("body", {}).get("revision")
                == released_revision.FIRST_SUCCESSOR
                and manifest.bounds.repository_sha
                not in (released_revision.FIRST_SUCCESSOR, released_revision.SECOND_SOURCE)
                and binding.get("first_host", {}).get("registration_id")
                == "369a6323215d4e2ab67419bc03665435"
                and head["generation"] == 2
                and released_revision.SECOND_RECORD not in binding
            ):
                raise ValueError("FIRST_R03_SECOND_REVISION_CHAIN_REQUIRED")
            if (
                revision_cap24.FOLLOW_RECORD in binding
                or released_revision.FOLLOW_RECORD in binding
                or revision_cap24.THIRD_RECORD in binding
                or released_revision.THIRD_RECORD in binding
                or released_revision.SECOND_RECORD in binding
                or RECORD in binding
                or released_revision.RECORD in binding
                or revision_cap24.SECOND_RECORD in binding
                or revision_cap24.RECORD in binding
            ):
                if revision_cap24.FOLLOW_RECORD in binding:
                    policy, body = revision_cap24.checked_renewal(
                        binding, head, conn, manifest, root, decision, writer
                    )
                elif released_revision.FOLLOW_RECORD in binding:
                    policy, body = released_revision.checked_following_revisions(
                        binding, head, conn, manifest, root, decision, writer
                    )
                elif revision_cap24.THIRD_RECORD in binding:
                    policy, body = revision_cap24.checked_renewal(
                        binding, head, conn, manifest, root, decision, writer
                    )
                elif released_revision.THIRD_RECORD in binding:
                    policy, body = released_revision.checked_third_revision(
                        binding, head, conn, manifest, root, decision, writer
                    )
                elif revision_cap24.SECOND_RECORD in binding:
                    policy, body = revision_cap24.checked_renewal(
                        binding, head, conn, manifest, root, decision, writer
                    )
                elif released_revision.SECOND_RECORD in binding:
                    policy, body = released_revision.checked_second_revision(
                        binding, head, conn, manifest, root, decision, writer
                    )
                elif revision_cap24.RECORD in binding:
                    policy, body = revision_cap24.checked_renewal(
                        binding, head, conn, manifest, root, decision, writer
                    )
                elif released_revision.RECORD in binding:
                    policy, body = released_revision.checked_revision(
                        binding, head, conn, manifest, root, decision, writer
                    )
                else:
                    policy, body = checked_record(binding, decision)
                reg = binding["first_host"]
                if G2_RECORD in binding:
                    renewal = binding[G2_RECORD]["body"]  # verified by checked_record
                    if (
                        renewal["release"]
                        != released_generation(conn, head, reg["registration_id"])
                        or manifest.filegate_revision != renewal["projection"]
                        or manifest.runtime_config["bound"]["selection_id"]
                        != renewal["to_selection"]
                    ):
                        raise ValueError("FIRST_R03_SUCCESSOR_OWNER_SCOPE_MISMATCH")
                    body = {
                        **body,
                        "bounds": renewal["bounds"],
                        "runtime_config": renewal["runtime_config"],
                    }
                state = manifest.state_root
                marker = state / HOST_MARKER
                if (
                    not writer._matches(head)
                    or writer._has_pending_kill()
                    or not (
                        (
                            head["generation"] == 1
                            and first_host_digest(head["stop"]) == body["stop"]
                        )
                        or (head["generation"] == 2 and head["stop"] is None)
                    )
                    or str(writer.state_path) != reg["state_path"]
                    or str(writer.root) != reg["authority_root"]
                    or str(state) != reg["state_root"]
                    or marker.is_symlink()
                    or json.loads(marker.read_bytes()) != reg
                    or str(root.resolve()) != body["checkout"]
                    or manifest.bounds.repository_sha != body["revision"]
                    or first_host_digest(asdict(manifest.bounds)) != body["bounds"]
                    or first_host_digest(manifest.runtime_config) != body["runtime_config"]
                ):
                    raise ValueError("FIRST_R03_SUCCESSOR_OWNER_SCOPE_MISMATCH")
                token = _scope.set((root.resolve(), body["revision"], policy))
    try:
        yield
    finally:
        if token is not None:
            _scope.reset(token)
