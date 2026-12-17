"""Confined research outputs for learning snippets, manifests and the promotion audit."""

import os
import secrets
import stat
from contextlib import contextmanager, ExitStack
from pathlib import Path


_CHECKOUT = Path(__file__).resolve().parents[3]
_SNIPPETS = Path("reports/learning_snippets")
_MANIFESTS = Path("reports/learning_manifests")
_LINEAGE_REFS = Path("reports/lineage_refs")
_LINEAGE_MANIFESTS = Path("reports/lineage_manifests")
_PROPOSALS = Path("reports/live_promotion")
PROMOTION_AUDIT_PATH = Path("reports/promotion_audit/promotion_audit.jsonl")
_FILE_SUFFIXES = {
    _SNIPPETS: (".json", ".jsonl"),
    _MANIFESTS: (".json",),
    _LINEAGE_REFS: (".json",),
    _LINEAGE_MANIFESTS: (".json",),
}


@contextmanager
def _directory(relative: Path):
    # Validate before the first mkdir, including for direct internal calls.
    if relative.is_absolute() or ".." in relative.parts:
        raise ValueError(f"Expected a checkout-relative report directory: {relative}")
    if relative not in (_PROPOSALS, PROMOTION_AUDIT_PATH.parent) and not any(
        relative.is_relative_to(root) for root in _FILE_SUFFIXES
    ):
        raise ValueError(f"Unsupported research directory: {relative}")
    # Keep directory handles through publication. Never follow a redirected
    # component and never create directories outside the approved report tree.
    flags = os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW
    with ExitStack() as stack:
        parent = os.open(_CHECKOUT, flags)
        stack.callback(os.close, parent)
        for part in relative.parts:
            try:
                os.mkdir(part, mode=0o700, dir_fd=parent)
            except FileExistsError:
                pass
            parent = os.open(part, flags, dir_fd=parent)
            stack.callback(os.close, parent)
        yield parent


@contextmanager
def promotion_proposal_directory(path: Path):
    """Keep operator review bundles in this checkout's designated directory."""
    if path.absolute() != _CHECKOUT / _PROPOSALS:
        raise ValueError(f"Expected {_PROPOSALS} in this checkout")
    with _directory(_PROPOSALS) as parent:
        yield parent


@contextmanager
def promotion_audit_directory(path: Path):
    """Pin the one append-only audit destination to this checkout."""
    if path.absolute() != _CHECKOUT / PROMOTION_AUDIT_PATH:
        raise ValueError(f"Expected {PROMOTION_AUDIT_PATH} in this checkout")
    reject_reserved_learning_target(path)
    with _directory(PROMOTION_AUDIT_PATH.parent) as parent:
        yield parent


def _same_file(parent: int, name: str, expected: bytes) -> bool:
    info = os.stat(name, dir_fd=parent, follow_symlinks=False)
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size != len(expected):
        return False
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(name, flags, dir_fd=parent), "rb") as stream:
        actual = os.fstat(stream.fileno())
        return (
            os.path.samestat(info, actual)
            and actual.st_nlink == 1
            and stream.read(len(expected) + 1) == expected
        )


def publish_learning_output(path: Path, content: str, *, manifest: bool, suffix: str) -> None:
    """Publish once. Identical retries succeed without replacing the existing file."""
    root = _MANIFESTS if manifest else _SNIPPETS
    target = path.absolute()
    if (
        not target.is_relative_to(_CHECKOUT / root)
        or ".." in target.parts
        or suffix not in _FILE_SUFFIXES[root]
        or target.suffix != suffix
    ):
        raise ValueError(f"Learning output must be a {suffix} file below {root}: {path}")

    try:
        _publish_once(target, content.encode("utf-8"), allow_identical=True)
    except OSError as exc:
        raise ValueError(f"Learning output refused: {path} ({exc.strerror})") from exc


def publish_lineage_ref(path: Path, content: str, *, fail_closed_if_exists: bool) -> None:
    """The legacy opt-out permits byte-identical retries only, never replacement."""
    target = path.absolute()
    root = _CHECKOUT / _LINEAGE_REFS
    if not target.is_relative_to(root) or ".." in target.parts or target.suffix != ".json":
        raise ValueError(f"Expected a JSON file below reports/lineage_refs: {path}")
    _publish_once(target, content.encode("utf-8"), allow_identical=fail_closed_if_exists is False)


def publish_lineage_manifest(path: Path, content: str) -> None:
    """Keep candidate manifests separate from both references and config patches."""
    target = path.absolute()
    root = _CHECKOUT / _LINEAGE_MANIFESTS
    if not target.is_relative_to(root) or ".." in target.parts or target.suffix != ".json":
        raise ValueError(f"Expected a JSON file below reports/lineage_manifests: {path}")
    _publish_once(target, content.encode("utf-8"), allow_identical=True)


def reject_reserved_learning_target(target: Path, *, directory: bool = False) -> None:
    # A missing configured state blocks execution. Publishing even a new file
    # at that address could turn a research payload into a release decision.
    from unicodedata import normalize

    from src.ops.gates.risk_gate import (
        DEFAULT_KILL_SWITCH_STATE_PATH,
        KILL_SWITCH_STATE_PATH_ENV_VARS,
    )

    def identity(path: Path) -> str:
        # Also cover dangling redirects and case-insensitive macOS volumes.
        try:
            return normalize("NFC", str(path.resolve())).casefold()
        except (OSError, RuntimeError) as exc:
            raise ValueError("Cannot verify kill-switch separation") from exc

    from src.core.peak_config import resolve_config_path

    output = Path(identity(target))

    def overlaps(path: Path) -> bool:
        for location in (path, _CHECKOUT / path):
            reserved = Path(identity(location))
            if reserved == output or (directory and reserved.is_relative_to(output)):
                return True
        return False

    configured = resolve_config_path()
    if overlaps(configured) or output.is_relative_to(Path(identity(_CHECKOUT / "config"))):
        raise ValueError("Reserved configuration path")
    paths = [DEFAULT_KILL_SWITCH_STATE_PATH]
    paths.extend(os.getenv(key, "").strip() for key in KILL_SWITCH_STATE_PATH_ENV_VARS)
    for raw in paths:
        if not raw:
            continue
        path = Path(raw)
        if overlaps(path):
            raise ValueError("Reserved kill-switch state path")


def _publish_once(target: Path, body: bytes, *, allow_identical: bool) -> None:
    # The audit and proposal owners have their own append and bundle contracts.
    directory = target.parent.relative_to(_CHECKOUT)
    if not any(
        directory.is_relative_to(root) and target.suffix in suffixes
        for root, suffixes in _FILE_SUFFIXES.items()
    ):
        raise ValueError(f"Unsupported research file: {target}")
    reject_reserved_learning_target(target)
    with _directory(directory) as parent:

        def check_existing() -> None:
            if not allow_identical:
                raise ValueError(f"output path already exists (fail-closed): {target}")
            if not _same_file(parent, target.name, body):
                raise ValueError(f"Learning output conflict: {target}")

        try:
            os.stat(target.name, dir_fd=parent, follow_symlinks=False)
        except FileNotFoundError:
            pass
        else:
            check_existing()
            return

        temporary = f".learning-{secrets.token_hex(16)}.tmp"
        fd = os.open(temporary, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600, dir_fd=parent)
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(body)
                stream.flush()
                os.fsync(stream.fileno())
            # Unlike replace(), link() fails if another writer already published.
            try:
                os.link(
                    temporary,
                    target.name,
                    src_dir_fd=parent,
                    dst_dir_fd=parent,
                    follow_symlinks=False,
                )
            except FileExistsError:
                check_existing()
        finally:
            os.unlink(temporary, dir_fd=parent)
