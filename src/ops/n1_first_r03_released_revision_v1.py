"""Verify the HOST-signed checkout changes after release of the first R03."""

from dataclasses import asdict
from hashlib import sha256
import json
from pathlib import Path
import subprocess

from src.governance.f1_m9_productive_apply_durable_ledger_paths_v1 import (
    resolve_canonical_f1_m9_productive_apply_ledger_paths_v1,
)
from src.ops.filegate_recovery_authority_v1 import _verify
from src.ops.governed_productive_account_equity_authority_producer_v1.current_productive_29p_chain_baseline_contract_v1 import (
    GitCurrentProductive29PRuntimeIntegrityBackendV1,
    assert_current_productive_29p_execution_identity_v1,
)
from src.ops.managed_filegate_v1 import canonical_json_text
from src.ops.n1_first_host_v1 import first_host_digest as digest


RECORD = "first_r03_released_revision"
PURPOSE = "n1.first_r03.released_revision.v1"


SECOND_RECORD = "first_r03_second_released_revision"
SECOND_PURPOSE = "n1.first_r03.second_released_revision.v1"
SECOND_SOURCE = "e9ac50ffec1915891c9fe898201a3163441a1e51"
SECOND_TARGET = "623587367039334e1b8197f75b607ecbc64aafca"


def checked_second_revision(binding, head, conn, manifest, root, decision, writer):
    from src.ops import n1_first_r03_revision_cap24_v1 as cap24
    from src.ops import n1_first_r03_successor_v1 as owner

    if (
        RECORD not in binding
        or owner.G2_RECORD in binding
        or cap24.RECORD in binding
        or manifest.bounds.repository_sha != SECOND_TARGET
    ):
        raise ValueError("FIRST_R03_SECOND_REVISION_CHAIN_REQUIRED")
    parent = binding[RECORD]
    signed = _verify(parent, binding["owners"]["HOST"])
    if signed["target"] != SECOND_SOURCE:
        raise ValueError("FIRST_R03_SECOND_REVISION_SOURCE_MISMATCH")
    source_root = Path(signed["checkout"])
    policy, prior, previous, source = cap24.predecessor(
        binding, head, conn, source_root, decision, writer, historical=True
    )
    approval = _verify(binding[SECOND_RECORD], binding["owners"]["HOST"])
    return _checked_target(
        binding,
        head,
        manifest,
        root,
        decision,
        policy,
        prior,
        previous,
        source,
        approval,
        SECOND_PURPOSE,
        parent,
        signed["release"],
    )


def checked_revision(binding, head, conn, manifest, root, decision, writer):
    from src.ops import n1_first_r03_successor_v1 as owner

    approval = _verify(binding[RECORD], binding["owners"]["HOST"])
    successor = binding[owner.RECORD]
    previous = {**successor["previous"], "bounds_digest": successor["approval"]["body"]["bounds"]}
    if owner.G2_RECORD in binding:
        raise ValueError("FIRST_R03_REVISION_AMBIGUOUS_TRANSITION")
    policy, prior = owner.checked_record({**binding, "first_host": previous}, decision)
    stop_id = previous["registration_id"]
    release = owner.released_generation(conn, head, stop_id)
    if (
        stop_id != "369a6323215d4e2ab67419bc03665435"
        or conn.execute("SELECT 1 FROM events WHERE kind='FIRST_ATTEMPT'").fetchone()
    ):
        raise ValueError("FIRST_R03_REVISION_FIRST_ATTEMPT_REQUIRED")

    source_path = writer.root / ("first-successor-" + prior["manifest"] + ".json")
    if source_path.is_symlink():
        raise ValueError("FIRST_R03_REVISION_SOURCE_MANIFEST_MISMATCH")
    source = json.loads(source_path.read_bytes())
    if digest(source) != prior["manifest"]:
        raise ValueError("FIRST_R03_REVISION_SOURCE_MANIFEST_MISMATCH")
    return _checked_target(
        binding,
        head,
        manifest,
        root,
        decision,
        policy,
        prior,
        previous,
        source,
        approval,
        PURPOSE,
        successor["approval"],
        release,
    )


def _checked_target(
    binding,
    head,
    manifest,
    root,
    decision,
    policy,
    prior,
    previous,
    source,
    approval,
    purpose,
    parent,
    release,
):
    target = manifest.bounds.repository_sha
    assert_current_productive_29p_execution_identity_v1(
        declared_origin_main_sha=target,
        integrity_backend=GitCurrentProductive29PRuntimeIntegrityBackendV1(root),
    )
    if (
        target == prior["revision"]
        or subprocess.run(
            ["git", "-C", root, "merge-base", "--is-ancestor", prior["revision"], target],
            check=False,
        ).returncode
    ):
        raise ValueError("FIRST_R03_REVISION_LINEAGE_MISMATCH")
    if subprocess.check_output(["git", "--no-optional-locks", "-C", root, "status", "--porcelain"]):
        raise ValueError("FIRST_R03_REVISION_DIRTY_CHECKOUT")
    tree = subprocess.check_output(
        ["git", "-C", root, "rev-parse", "HEAD^{tree}"], text=True
    ).strip()
    old_config = source["runtime_request_config"]
    roots = old_config["roots"]
    ledger = resolve_canonical_f1_m9_productive_apply_ledger_paths_v1(repo_root=root)
    config = {
        **old_config,
        "repository_sha": target,
        "roots": {
            **roots,
            "cap24_productivity_root": str(
                Path(roots["cap24_productivity_root"]).parent / ("cap24-" + target)
            ),
            "f1_m9_ledger_root": str(ledger.apply_ledger_path.parent),
        },
    }
    bounds = {
        **source["bounds"],
        "repository_sha": target,
        "runtime_config_digest": manifest.bounds.runtime_config_digest,
    }
    projection = sha256(canonical_json_text(head["projection"]).encode()).hexdigest()
    active_source = {**source, "filegate": {**source["filegate"], "revision": projection}}
    doc = {
        **active_source,
        "repository_root": str(root),
        "bounds": bounds,
        "runtime_request_config": config,
    }
    reg = {
        **previous,
        "checkout": str(root),
        "repository_sha": target,
        "bounds_digest": digest(bounds),
    }
    expected = dict(
        purpose=purpose,
        stop_id=previous["registration_id"],
        stop_digest=prior["stop"],
        generation=2,
        release=release,
        projection=projection,
        previous_signature=digest(parent),
        previous_registration=digest(previous),
        source_manifest=digest(active_source),
        source=prior["revision"],
        target=target,
        checkout=str(root),
        tree=tree,
        owner_decision=digest(decision),
        baseline=policy["reviewed_baseline"],
        portfolio=prior["portfolio"],
        budget=previous["budget_revision"],
        selection_history_only=prior["selection"],
        registration=digest(reg),
        manifest=digest(doc),
        bounds=digest(bounds),
        runtime_config=digest(config),
    )
    if (
        digest(approval) != digest(expected)
        or binding["first_host"] != reg
        or manifest.filegate_revision != projection
        or asdict(manifest.bounds) != bounds
        or manifest.runtime_config != config
        or binding["scope"]["instruments"] != [config["bound"]["venue_native_id"]]
    ):
        raise ValueError("FIRST_R03_REVISION_OWNER_SCOPE_MISMATCH")
    return policy, {
        **prior,
        "revision": target,
        "checkout": str(root),
        "bounds": digest(bounds),
        "runtime_config": digest(config),
    }
