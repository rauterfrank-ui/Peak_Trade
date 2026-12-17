"""Publish one complete, immutable offline proposal directory at a time."""

import ctypes
import json
import os
import re
import secrets
import sys
from pathlib import Path

from src.meta.learning_loop.learning_output_v1 import (
    reject_reserved_learning_target,
    _same_file,
    promotion_proposal_directory,
)
from src.meta.learning_loop.models import PatchStatus

from .engine import render_reviewed_proposal
from .models import DecisionStatus, PromotionProposal


def _publish(parent: int, staging: str, final: str) -> None:
    # Plain rename can replace a pre-existing empty directory. Require the
    # filesystem's exclusive directory rename, even with other writers present.
    libc = ctypes.CDLL(None, use_errno=True)
    if sys.platform == "darwin" and hasattr(libc, "renameatx_np"):
        rename, exclusive = libc.renameatx_np, 0x00000004  # RENAME_EXCL
    elif sys.platform == "linux" and hasattr(libc, "renameat2"):
        rename, exclusive = libc.renameat2, 1  # RENAME_NOREPLACE
    else:
        raise OSError("Exclusive directory publication unavailable")
    rename.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
    rename.restype = ctypes.c_int
    if rename(parent, os.fsencode(staging), parent, os.fsencode(final), exclusive) != 0:
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code))


def publish_proposal(
    base: Path,
    key: str,
    *,
    proposal: PromotionProposal | None = None,
    metadata: str | None = None,
    patches: str | None = None,
    checklist: str | None = None,
) -> list[Path]:
    """Only an identical, complete retry may reuse a proposal ID."""
    if not isinstance(key, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", key):
        raise ValueError("Expected a single proposal ID")
    # Reject the complete bundle before creating even a staging directory.
    for name in ("proposal_meta.json", "config_patches.json", "OPERATOR_CHECKLIST.md"):
        reject_reserved_learning_target(base / key / name)
    # Raw JSON alone cannot prove which candidate was reviewed.
    if (
        proposal is None
        or proposal.proposal_id != key
        or any(value is not None for value in (metadata, patches, checklist))
    ):
        raise ValueError("Unbound proposal not accepted")
    metadata, patches, checklist = render_reviewed_proposal(proposal)
    files = {
        "proposal_meta.json": metadata.encode("utf-8"),
        "config_patches.json": patches.encode("utf-8"),
        "OPERATOR_CHECKLIST.md": checklist.encode("utf-8"),
    }
    # Validate exactly the bytes to be published, including direct calls.
    rows = json.loads(patches)
    meta = json.loads(metadata)
    if (
        not isinstance(rows, list)
        or not isinstance(meta, dict)
        or type(meta.get("num_decisions")) is not int
        or meta["num_decisions"] != len(rows)
        or any(
            not isinstance(row, dict)
            or row.get("decision_status") != DecisionStatus.ACCEPTED_FOR_PROPOSAL.value
            or not isinstance(row.get("patch"), dict)
            or row["patch"].get("status") not in (PatchStatus.APPLIED_OFFLINE, PatchStatus.PROMOTED)
            for row in rows
        )
    ):
        raise ValueError("Proposal decision or patch not accepted")
    directory_flags = os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW
    try:
        with promotion_proposal_directory(base) as parent:
            staging = f".proposal-{secrets.token_hex(16)}"
            os.mkdir(staging, 0o700, dir_fd=parent)
            published = False
            created = []
            try:
                folder = os.open(staging, directory_flags, dir_fd=parent)
                try:
                    for name, body in files.items():
                        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
                        fd = os.open(name, flags, 0o600, dir_fd=folder)
                        created.append(name)
                        with os.fdopen(fd, "wb") as stream:
                            stream.write(body)
                            stream.flush()
                            os.fsync(stream.fileno())
                    try:
                        _publish(parent, staging, key)
                        published = True
                    except FileExistsError:
                        pass  # Verify the existing package without updating it.
                finally:
                    try:
                        if not published:
                            for name in created:
                                os.unlink(name, dir_fd=folder)
                    finally:
                        os.close(folder)
            finally:
                if not published:
                    os.rmdir(staging, dir_fd=parent)

            target = os.open(key, directory_flags, dir_fd=parent)
            try:
                if set(os.listdir(target)) != set(files) or not all(
                    _same_file(target, name, body) for name, body in files.items()
                ):
                    raise ValueError(f"Proposal output conflict: {key}")
            finally:
                os.close(target)
    except OSError as exc:
        raise ValueError(f"Proposal output refused for {key}: {exc}") from exc
    return [base / key / name for name in files]
