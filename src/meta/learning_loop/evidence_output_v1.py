"""Exclusive publication of offline evidence bundles in an existing archive parent."""

import os
import secrets
import stat
import sys
from contextlib import contextmanager, ExitStack
from pathlib import Path
from unicodedata import normalize

from src.governance.promotion_loop.proposal_output_v1 import _publish as _rename_exclusive
from src.meta.learning_loop import learning_output_v1


@contextmanager
def stage_evidence(
    staging: Path, destination: Path, error: type[ValueError], *, nested: bool = False
):
    """Clean up only our unpublished staging tree. Never remove the destination."""
    if (
        staging.parent != destination.parent
        or staging == destination
        or ".." in destination.parts
        or not destination.name
        or not staging.name.startswith(".")
        or staging.name in ("..", ".git")
    ):
        raise error("Invalid evidence directory")
    # Archives can live outside the checkout. Refuse writes into system trees
    # even if a different worktree or a redirection was supplied.
    parent = destination.parent.resolve(strict=True)
    target = parent / destination.name
    for root in target.parents:
        if root == learning_output_v1._CHECKOUT or (root / ".git").exists():
            if target.relative_to(root).parts[0].casefold() in {
                ".git",
                "config",
                "runtime",
                "src",
                "scripts",
            }:
                raise error("Evidence cannot be published inside a system directory")
    if parent != destination.parent.absolute():
        raise error("Redirected evidence parent")

    flags = os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW
    parent_fd = os.open(parent, flags)
    try:
        try:
            os.mkdir(staging.name, mode=0o700, dir_fd=parent_fd)
        except FileExistsError as exc:
            raise error(f"staging directory collision: {staging}") from exc
        folder = os.open(staging.name, flags, dir_fd=parent_fd)
        identity = os.fstat(folder)
        published = False

        def same_tree(name: str) -> bool:
            try:
                current = os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
            except FileNotFoundError:
                return False
            return os.path.samestat(identity, current)

        def publish() -> None:
            nonlocal published
            if published or not same_tree(staging.name):
                raise error("Staging directory changed")
            try:
                _rename_exclusive(parent_fd, staging.name, destination.name)
            except OSError as exc:
                raise error(f"Evidence publication refused: {destination}") from exc
            published = True

        try:
            yield publish
            if not published or not same_tree(destination.name):
                raise error("Evidence publication unconfirmed")
        finally:
            try:
                if not published and same_tree(staging.name):
                    _clear_staging(folder, nested=nested)
                    os.rmdir(staging.name, dir_fd=parent_fd)
            finally:
                os.close(folder)
    finally:
        os.close(parent_fd)


def _clear_staging(fd: int, *, nested: bool) -> None:
    for name in os.listdir(fd):
        if nested and stat.S_ISDIR(os.stat(name, dir_fd=fd, follow_symlinks=False).st_mode):
            child = os.open(name, os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW, dir_fd=fd)
            try:
                _clear_staging(child, nested=True)
            finally:
                os.close(child)
            os.rmdir(name, dir_fd=fd)
        else:
            os.unlink(name, dir_fd=fd)


def _physical(path: Path) -> Path:
    # Darwin exposes the system temporary roots via /var and /tmp.
    absolute = path.absolute()
    if sys.platform == "darwin" and absolute.parts[1:2] in {("var",), ("tmp",)}:
        alias = Path("/", absolute.parts[1])
        if alias.resolve() == Path("/private") / alias.name:
            return Path("/private", *absolute.parts[1:])
    return absolute


def _identity(path: Path) -> Path:
    return Path(normalize("NFC", str(path.resolve())).casefold())


def require_separate_outputs(first: Path, second: Path) -> None:
    a, b = _identity(first), _identity(second)
    if a.is_relative_to(b) or b.is_relative_to(a):
        raise ValueError("Overlapping research outputs")


def validate_research_target(target: Path, *, error: type[ValueError] = ValueError) -> None:
    """Check the prospective tree, including reserved children that do not exist yet."""
    from src.core.peak_config import resolve_config_path
    from src.ops.gates.risk_gate import (
        DEFAULT_KILL_SWITCH_STATE_PATH,
        KILL_SWITCH_STATE_PATH_ENV_VARS,
    )

    absolute = _physical(target)
    if not target.name or ".." in target.parts:
        raise error("Invalid research path")
    try:
        learning_output_v1.reject_reserved_learning_target(target, directory=True)
        if absolute.resolve() != absolute or absolute.is_symlink():
            raise ValueError("Redirected research path")
        for root in absolute.parents:
            if root == learning_output_v1._CHECKOUT or (root / ".git").exists():
                if absolute.relative_to(root).parts[0].casefold() in {
                    ".git",
                    ".github",
                    ".venv",
                    "config",
                    "runtime",
                    "src",
                    "scripts",
                }:
                    raise ValueError("Reserved system directory")
        # A missing state file must not become a directory through parents=True.
        config = resolve_config_path()
        reserved = [
            config,
            config.with_name("bounded_live.toml"),
            Path(DEFAULT_KILL_SWITCH_STATE_PATH),
        ]
        reserved.extend(
            Path(raw)
            for key in KILL_SWITCH_STATE_PATH_ENV_VARS
            if (raw := os.getenv(key, "").strip())
        )
        output = _identity(absolute)
        for item in reserved:
            for location in (item, learning_output_v1._CHECKOUT / item):
                path = _identity(location)
                if output.is_relative_to(path) or path.is_relative_to(output):
                    raise ValueError("Reserved state or configuration path")
    except (OSError, ValueError, RuntimeError) as exc:
        raise error(str(exc)) from exc


@contextmanager
def _parent(target: Path, error: type[ValueError]):
    validate_research_target(target, error=error)
    parent = _physical(target).parent
    flags = os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW
    with ExitStack() as stack:
        fd = os.open(parent.anchor, flags)
        stack.callback(os.close, fd)
        for part in parent.parts[1:]:
            try:
                child = os.open(part, flags, dir_fd=fd)
            except FileNotFoundError:
                os.mkdir(part, mode=0o700, dir_fd=fd)
                child = os.open(part, flags, dir_fd=fd)
            fd = child
            stack.callback(os.close, fd)
        yield fd


@contextmanager
def stage_research(staging: Path, target: Path, error: type[ValueError]):
    """Recheck the destination at publication, also for direct writer calls."""
    if staging.parent != target.parent or not staging.name.startswith(".") or staging == target:
        raise error("Invalid research staging path")
    validate_research_target(staging, error=error)
    with _parent(target, error) as parent:
        with stage_evidence(_physical(staging), _physical(target), error, nested=True) as publish:

            def commit():
                validate_research_target(staging, error=error)
                validate_research_target(target, error=error)
                if not os.path.samestat(os.fstat(parent), target.parent.stat()):
                    raise error("Research parent changed")
                publish()

            yield commit


def publish_research_file(target: Path, body: bytes) -> None:
    """Publish a complete file exclusively. A competing writer retains its file."""
    with _parent(target, ValueError) as parent:
        name = f".research-{secrets.token_hex(16)}.tmp"
        temporary = target.with_name(name)
        validate_research_target(temporary)
        fd = os.open(
            name, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600, dir_fd=parent
        )
        identity = os.fstat(fd)

        def owned():
            try:
                return os.path.samestat(
                    identity, os.stat(name, dir_fd=parent, follow_symlinks=False)
                )
            except FileNotFoundError:
                return False

        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(body)
                stream.flush()
                os.fsync(stream.fileno())
            validate_research_target(target)
            if not owned() or not os.path.samestat(os.fstat(parent), target.parent.stat()):
                raise ValueError("Research output changed")
            os.link(name, target.name, src_dir_fd=parent, dst_dir_fd=parent, follow_symlinks=False)
        finally:
            if owned():
                os.unlink(name, dir_fd=parent)


def validate_manifest_file(path: Path, error: type[ValueError]) -> None:
    """An existing canonical result may be replayed only from its own regular files."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        return
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise error("Invalid manifest file or link")
