"""Separate, non-trading jobs for the Slot 3 evidence handoff."""

import os
from hashlib import sha256
from pathlib import Path
import plistlib
import subprocess
import tempfile
import time

from src.ops.portfolio_capital_reservation_budget_v1.durable_store_v1 import canonical

from .archive import BRANCH, VERSION, lock, read, reconcile, scan
from .sources import check_file, digest, require, token

INTERVAL_SECONDS = 900
REPO = Path(__file__).resolve().parents[3]


def require_checkout(revision):
    def git(*args):
        return subprocess.check_output(
            ["git", "--no-optional-locks", *args], cwd=REPO, text=True, stderr=subprocess.DEVNULL
        ).strip()

    require(
        git("rev-parse", "HEAD") == token(revision, 40)
        and not git("status", "--porcelain", "--untracked-files=all"),
        "CHECKOUT_DRIFT",
    )


def launch_agent(revision):
    """Render only. Installation and loading are separate operating decisions."""
    return plistlib.dumps(
        dict(
            Label="local.peaktrade.slot3-testnet-diagnostics-v1",
            WorkingDirectory=str(REPO),
            ProgramArguments=[
                str(REPO / "scripts/pt"),
                "-B",
                "-m",
                "scripts.ops.diagnose_slot3_testnet_v1",
                "publish",
                "--approved-sha",
                token(revision, 40),
            ],
            StartInterval=INTERVAL_SECONDS,
            RunAtLoad=True,
            ProcessType="Background",
            Umask=0o077,
        )
    )


def inventory(inbox):
    # The receiver checks the exact set before and after readback. The
    # per-record digests and market/identity continuity are checked separately.
    return digest(
        [
            [p.relative_to(inbox).as_posix(), sha256(check_file(p).read_bytes()).hexdigest()]
            for p in sorted(inbox.glob("*/*.json"))
        ]
    )


def publish_batch(sources, delivery, revision):
    """Only sealed projections leave the private host's trading tree."""
    revision = token(revision, 40)
    with lock(delivery):
        inbox = delivery / "inbox"
        counts = scan(sources, inbox, revision)
        body = dict(
            branch=BRANCH,
            version=VERSION,
            revision=revision,
            observed=int(time.time()),
            counts=counts,
            inventory=inventory(inbox),
        )
        # Only the readiness marker is replaceable. Projections are immutable.
        with tempfile.NamedTemporaryFile(dir=delivery, delete=False) as out:
            tmp = Path(out.name)
            try:
                out.write(canonical(dict(body=body, sha256=digest(body))).encode())
                out.flush()
                os.fchmod(out.fileno(), 0o400)
                os.fsync(out.fileno())
                os.replace(tmp, delivery / "ready.json")
            finally:
                tmp.unlink(missing_ok=True)
        require(read(delivery / "ready.json") == body, "DELIVERY_READBACK")
        return counts


def read_batch(delivery, reports, revision):
    """Run on a separate reader with a read-only mount of this delivery only."""
    require(
        delivery.resolve() == delivery
        and delivery.is_dir()
        and not reports.resolve().is_relative_to(delivery)
        and not delivery.is_relative_to(reports.resolve()),
        "DELIVERY_SCOPE",
    )
    marker = delivery / "ready.json"
    manifest = read(marker)
    inbox = delivery / "inbox"
    require(
        manifest["branch"] == BRANCH
        and manifest["version"] == VERSION
        and manifest["revision"] == token(revision, 40)
        and type(manifest["observed"]) is int
        and 0 <= time.time() - manifest["observed"] <= 3 * INTERVAL_SECONDS,
        "DELIVERY_STALE",
    )
    counts = manifest["counts"]
    require(
        set(counts) == {"staged", "waiting", "excluded", "blocked"}
        and all(type(value) is int and value >= 0 for value in counts.values()),
        "DELIVERY_COUNTS",
    )
    require(
        inbox.resolve() == inbox and inventory(inbox) == manifest["inventory"],
        "DELIVERY_INCOMPLETE",
    )
    totals = reconcile(inbox, reports, revision)
    require(
        manifest == read(marker) and inventory(inbox) == manifest["inventory"], "DELIVERY_CHANGED"
    )
    totals["blocked"] += counts["blocked"]
    totals["waiting"] = counts["waiting"]
    totals["excluded"] = counts["excluded"]
    return totals
