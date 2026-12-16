"""Exclusive publication of offline evidence bundles in an existing archive parent."""

import os
from contextlib import contextmanager
from pathlib import Path

from src.governance.promotion_loop.proposal_output_v1 import _publish as _rename_exclusive
from src.meta.learning_loop import learning_output_v1


@contextmanager
def stage_evidence(staging: Path, destination: Path, error: type[ValueError]):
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
                # The five bundles contain only files, never subtrees.
                if not published and same_tree(staging.name):
                    for name in os.listdir(folder):
                        os.unlink(name, dir_fd=folder)
                    os.rmdir(staging.name, dir_fd=parent_fd)
            finally:
                os.close(folder)
    finally:
        os.close(parent_fd)
