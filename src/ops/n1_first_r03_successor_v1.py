"""One HOST-signed checkout succession under the bounded Owner's deployment-specific decision."""

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import asdict
import json

from src.ops.filegate_recovery_authority_v1 import _verify
from src.ops.managed_filegate_v1 import configured_filegate_writer_v1
from src.ops.n1_first_host_v1 import HOST_MARKER, first_host_digest

RECORD = "first_r03_checkout_successor"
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


@contextmanager
def registered_owner_scope(manifest, root, decision):
    """Install the reviewed baseline only inside dispatch for the registered flat request."""
    writer = configured_filegate_writer_v1(manifest.filegate_path)
    token = None
    if writer and manifest.checkpoint is None and writer.root == manifest.filegate_authority_root:
        writer._validate_paths()
        with writer._database(readonly=True) as conn:
            binding, head = writer._head(conn)
            if RECORD in binding:
                policy, body = checked_record(binding, decision)
                reg = binding["first_host"]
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
