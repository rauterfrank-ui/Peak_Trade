"""Verify the HOST-signed checkout changes after release of the first R03."""

from dataclasses import asdict
from hashlib import sha256
import json
import re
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
# The public key belongs to the reviewed checkout. The detached decision can be
# issued after that checkout's commit and tree IDs exist.
OWNER_KEY = "config/governance/n1_first_r03_revision_owner_ed25519.pub"
OWNER_APPROVAL = "first-r03-second-revision-owner.json"
OWNER_PURPOSE = "n1.first_r03.second_revision_owner_approval.v1"
FIRST_SUCCESSOR = "7f232c3363b41ba86827d123d6323cebe8c65b00"


THIRD_RECORD = "first_r03_third_released_revision"
THIRD_SOURCE = "1ff401afdc98cc28b45590fec7fb4c7d66560682"
THIRD_BASE = "ff6ff1de5b068c813c1c40471a67f604787b0f89"
THIRD_PURPOSE = "n1.first_r03.third_released_revision.v1"
THIRD_OWNER_APPROVAL = "first-r03-third-revision-owner.json"
THIRD_OWNER_PURPOSE = "n1.first_r03.third_revision_owner_approval.v1"


FOLLOW_RECORD = "first_r03_following_revisions"
FOLLOW_SOURCE = "fc348dfe5d11edcc61711bda71d69d064f5e47be"
FOLLOW_PURPOSE = "n1.first_r03.following_revision.v1"
FOLLOW_OWNER_PURPOSE = "n1.first_r03.following_revision_owner_approval.v1"


def verified_second_owner_target(binding, head, conn, root, decision, writer):
    from src.ops import n1_first_r03_revision_cap24_v1 as cap24
    from src.ops import n1_first_r03_successor_v1 as owner

    if RECORD not in binding or owner.G2_RECORD in binding or cap24.RECORD in binding:
        raise ValueError("FIRST_R03_SECOND_REVISION_CHAIN_REQUIRED")
    parent = binding[RECORD]
    signed = _verify(parent, binding["owners"]["HOST"])
    if signed["target"] != SECOND_SOURCE or signed["source"] != FIRST_SUCCESSOR:
        raise ValueError("FIRST_R03_SECOND_REVISION_SOURCE_MISMATCH")
    policy, prior, previous, source = cap24.predecessor(
        binding, head, conn, Path(signed["checkout"]), decision, writer, historical=True
    )
    target, _ = _owner_target(
        binding,
        root,
        root,
        writer,
        decision,
        parent,
        prior,
        previous,
        source,
        OWNER_APPROVAL,
        OWNER_PURPOSE,
    )
    return target, policy, prior, previous, source


def _owner_target(
    binding,
    root,
    key_root,
    writer,
    decision,
    parent,
    prior,
    previous,
    source,
    filename,
    purpose,
    *,
    expected_target=None,
):
    third = filename == THIRD_OWNER_APPROVAL
    code = "FIRST_R03_THIRD_REVISION" if third else "FIRST_R03_SECOND_REVISION"
    key_revision = prior["revision"] if third else "HEAD"
    if expected_target is not None:
        code = "FIRST_R03_FOLLOW_REVISION"
        key_revision = FOLLOW_SOURCE
    key = subprocess.run(
        ["git", "-C", key_root, "show", key_revision + ":" + OWNER_KEY],
        capture_output=True,
        check=False,
    )
    if key.returncode or not re.fullmatch(rb"[0-9a-f]{64}\n?", key.stdout):
        raise ValueError(code + "_OWNER_KEY_REQUIRED")
    public = key.stdout.decode("ascii").strip()
    if public in (*binding["owners"].values(), binding["issuer"]):
        raise ValueError(code + "_INDEPENDENT_OWNER_REQUIRED")
    path = writer.root / filename
    if path.resolve() != path or not path.is_file():
        raise ValueError(code + "_OWNER_APPROVAL_REQUIRED")
    envelope = json.loads(path.read_bytes())
    body = _verify(envelope, public)
    target = body.get("target")
    if not isinstance(target, str) or not re.fullmatch("[0-9a-f]{40}", target):
        raise ValueError(code + "_OWNER_TARGET_INVALID")
    if expected_target is not None and target != expected_target:
        raise ValueError(code + "_OWNER_TARGET_MISMATCH")
    tree = _checkout_tree(root, prior["revision"], target)
    expected = dict(
        purpose=purpose,
        status="OWNER_APPROVED",
        runtime_authorization_effect="NONE",
        stop_id=previous["registration_id"],
        generation=2,
        source=prior["revision"],
        target=target,
        target_tree=tree,
        release=parent["body"]["release"],
        previous_host_signature_digest=digest(parent),
        source_manifest_digest=digest(source),
        source_registration_digest=digest(previous),
        owner_decision_digest=digest(decision),
        budget_revision=previous["budget_revision"],
        selection_history_only=prior["selection"],
    )
    if digest(body) != digest(expected):
        raise ValueError(code + "_OWNER_APPROVAL_MISMATCH")
    return target, digest(envelope)


def checked_second_revision(binding, head, conn, manifest, root, decision, writer):
    target, policy, prior, previous, source = verified_second_owner_target(
        binding, head, conn, root, decision, writer
    )
    if manifest.bounds.repository_sha != target:
        raise ValueError("FIRST_R03_SECOND_REVISION_OWNER_TARGET_MISMATCH")
    parent = binding[RECORD]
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
        parent["body"]["release"],
    )


def checked_third_revision(binding, head, conn, manifest, root, decision, writer):
    from src.ops import n1_first_r03_revision_cap24_v1 as cap24

    if (
        RECORD not in binding
        or SECOND_RECORD not in binding
        or cap24.SECOND_RECORD in binding
        or cap24.RECORD in binding
    ):
        raise ValueError("FIRST_R03_THIRD_REVISION_CHAIN_REQUIRED")
    parent = binding[SECOND_RECORD]
    signed = _verify(parent, binding["owners"]["HOST"])
    if signed["target"] != THIRD_SOURCE or signed["source"] != SECOND_SOURCE:
        raise ValueError("FIRST_R03_THIRD_REVISION_SOURCE_MISMATCH")
    source_root = Path(signed["checkout"])
    policy, prior, previous, source = cap24.archived_revision(
        binding, head, conn, source_root, decision, writer, SECOND_RECORD
    )
    target, owner_digest = _owner_target(
        binding,
        root,
        source_root,
        writer,
        decision,
        parent,
        prior,
        previous,
        source,
        THIRD_OWNER_APPROVAL,
        THIRD_OWNER_PURPOSE,
    )
    if (
        manifest.bounds.repository_sha != target
        or subprocess.run(
            ["git", "-C", root, "merge-base", "--is-ancestor", THIRD_BASE, target], check=False
        ).returncode
    ):
        raise ValueError("FIRST_R03_THIRD_REVISION_OWNER_TARGET_MISMATCH")
    approval = _verify(binding[THIRD_RECORD], binding["owners"]["HOST"])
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
        THIRD_PURPOSE,
        parent,
        signed["release"],
        owner_approval=owner_digest,
    )


def checked_following_revisions(binding, head, conn, manifest, root, decision, writer):
    from src.ops import n1_first_r03_revision_cap24_v1 as cap24, n1_mac_host_service_v2 as mac

    links = binding[FOLLOW_RECORD]
    if (
        not isinstance(links, list)
        or not links
        or THIRD_RECORD not in binding
        or cap24.THIRD_RECORD in binding
    ):
        raise ValueError("FIRST_R03_FOLLOW_REVISION_CHAIN_REQUIRED")
    parent = binding[THIRD_RECORD]
    anchor = _verify(parent, binding["owners"]["HOST"])
    if anchor["target"] != FOLLOW_SOURCE:
        raise ValueError("FIRST_R03_FOLLOW_REVISION_SOURCE_MISMATCH")
    key_root = Path(anchor["checkout"])
    policy, prior, previous, source = cap24.archived_revision(
        binding, head, conn, key_root, decision, writer, THIRD_RECORD
    )
    for envelope in links:
        body = _verify(envelope, binding["owners"]["HOST"])
        if (
            body.get("previous_signature") != digest(parent)
            or body.get("source") != prior["revision"]
        ):
            raise ValueError("FIRST_R03_FOLLOW_REVISION_CHAIN_REQUIRED")
        checkout = Path(body["checkout"])
        doc = cap24.archived_manifest(writer, body["manifest"])
        current = mac._parse_mac_host_manifest_v2(doc, checkout)
        target, owner_digest = _owner_target(
            binding,
            checkout,
            key_root,
            writer,
            decision,
            parent,
            prior,
            previous,
            source,
            "first-r03-follow-owner-" + digest(parent) + ".json",
            FOLLOW_OWNER_PURPOSE,
            expected_target=current.bounds.repository_sha,
        )
        reg = {
            **previous,
            "checkout": str(checkout),
            "repository_sha": target,
            "bounds_digest": digest(asdict(current.bounds)),
        }
        policy, prior = _checked_target(
            {**binding, "first_host": reg},
            head,
            current,
            checkout,
            decision,
            policy,
            prior,
            previous,
            source,
            body,
            FOLLOW_PURPOSE,
            parent,
            anchor["release"],
            owner_approval=owner_digest,
        )
        parent, previous, source = envelope, reg, doc
    if current != manifest or checkout != root or previous != binding["first_host"]:
        raise ValueError("FIRST_R03_FOLLOW_REVISION_OWNER_SCOPE_MISMATCH")
    return policy, prior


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


def _checkout_tree(root, previous_revision, target):
    assert_current_productive_29p_execution_identity_v1(
        declared_origin_main_sha=target,
        integrity_backend=GitCurrentProductive29PRuntimeIntegrityBackendV1(root),
    )
    if (
        target == previous_revision
        or subprocess.run(
            ["git", "-C", root, "merge-base", "--is-ancestor", previous_revision, target],
            check=False,
        ).returncode
    ):
        raise ValueError("FIRST_R03_REVISION_LINEAGE_MISMATCH")
    if subprocess.check_output(["git", "--no-optional-locks", "-C", root, "status", "--porcelain"]):
        raise ValueError("FIRST_R03_REVISION_DIRTY_CHECKOUT")
    return subprocess.check_output(
        ["git", "-C", root, "rev-parse", "HEAD^{tree}"], text=True
    ).strip()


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
    *,
    owner_approval=None,
):
    target = manifest.bounds.repository_sha
    tree = _checkout_tree(root, prior["revision"], target)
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
    if owner_approval is not None:
        expected["owner_approval"] = owner_approval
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
