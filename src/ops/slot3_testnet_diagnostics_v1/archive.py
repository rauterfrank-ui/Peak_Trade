"""Local handoff, replay and readback. The consumer only reads projected evidence."""

from contextlib import contextmanager
import fcntl
import os
from pathlib import Path
import subprocess
import tempfile

from src.ops.portfolio_capital_reservation_budget_v1.durable_store_v1 import canonical

from .report import BRANCH, VERSION, collect, summarize
from .sources import Invalid, OtherRevision, check_file, decode, digest, require, token


def directory(path):
    require(path.is_absolute() and path.resolve() == path, "STORE_REDIRECTED")
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    require(
        path.stat().st_uid == os.getuid() and path.stat().st_mode & 0o077 == 0, "STORE_NOT_PRIVATE"
    )
    return path


@contextmanager
def lock(folder):
    # No locks on trading paths. Release on process exit even if readback was interrupted.
    fd = os.open(directory(folder), os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def read(path):
    raw = check_file(path).read_bytes()
    packet = decode(raw)
    require(
        not path.stat().st_mode & 0o222
        and set(packet) == {"body", "sha256"}
        and digest(packet["body"]) == packet["sha256"],
        "ARCHIVE_CHANGED",
    )
    return packet["body"]


def publish(path, body):
    """Caller owns the private directory lock. Never replace a previous record."""
    if not path.exists():
        data = canonical(dict(body=body, sha256=digest(body))).encode()
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
            tmp = Path(out.name)
            try:
                out.write(data)
                out.flush()
                os.fchmod(out.fileno(), 0o400)
                os.fsync(out.fileno())
                os.rename(tmp, path)
                fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
                try:
                    os.fsync(fd)
                finally:
                    os.close(fd)
            finally:
                tmp.unlink(missing_ok=True)
    require(read(path) == body, "ARCHIVE_READBACK")


def validate(snapshot, revision):
    identity = snapshot["identity"]
    require(
        snapshot["branch"] == BRANCH
        and snapshot["version"] == VERSION
        and snapshot["revision"] == token(revision, 40)
        and identity["lane"] == "LANE_3"
        and identity["environment"] == "TESTNET"
        and snapshot["duration_seconds"] == 7200
        and snapshot["authority"] == "NONE"
        and snapshot["learning_export"] is False,
        "FOREIGN_SNAPSHOT",
    )
    require(isinstance(identity["session"], str) and identity["session"].strip(), "BAD_SESSION")
    token(identity["registration_digest"])
    token(snapshot["source_digest"])
    return digest([BRANCH, VERSION, identity["lane"], identity["environment"], identity["session"]])


def stage(source, inbox, revision, *, expected_session=None):
    """Producer may see a closed Slot 3 session. No raw database, account or HTTP export."""
    require(
        not inbox.resolve().is_relative_to(source.resolve())
        and not source.resolve().is_relative_to(inbox.resolve()),
        "OVERLAP",
    )
    snapshot = collect(source, revision)
    session = validate(snapshot, revision)
    if expected_session is not None:
        require(snapshot["identity"]["session"] == expected_session, "SESSION_DIRECTORY")
    source_digest = snapshot["source_digest"]
    folder = inbox / session
    with lock(directory(inbox) / session):
        existing = sorted(folder.glob("*.json"))
        for index, path in enumerate(existing, 1):
            prior = read(path)
            require(
                path.name == f"{index:08d}-{prior['source_digest']}.json"
                and validate(prior, revision) == session
                and prior["identity"] == snapshot["identity"]
                and prior["market"] == snapshot["market"],
                "DECISION_OR_SESSION_CHANGED",
            )
            if prior["source_digest"] == source_digest:
                require(prior == snapshot and index == len(existing), "REVISION_OVERWRITE")
                return path
        path = folder / f"{len(existing) + 1:08d}-{source_digest}.json"
        publish(path, snapshot)
        return path


def reconcile(inbox, reports, revision):
    """Rescan every session. Recovery after a missed invocation needs no new start."""
    require(
        inbox.is_dir()
        and inbox.resolve() == inbox
        and not reports.resolve().is_relative_to(inbox)
        and not inbox.is_relative_to(reports.resolve()),
        "SPOOL_SCOPE",
    )
    token(revision, 40)
    totals = dict(sessions=0, open=0, blocked=0)
    directory(reports)
    folders = sorted(inbox.iterdir())
    # A missing prior delivery must not turn a verified report into an empty success.
    totals["blocked"] += len(
        {d.name for d in reports.iterdir() if d.is_dir()} - {f.name for f in folders}
    )
    for folder in folders:
        try:
            require(folder.resolve() == folder and folder.is_dir(), "FOREIGN_INBOX")
            session = token(folder.name)
            with lock(reports / session):
                previous = None
                first = None
                expected = set()
                paths = sorted(folder.glob("*.json"))
                require(paths, "EMPTY_SESSION")
                for index, path in enumerate(paths, 1):
                    snapshot = read(path)
                    require(
                        session == validate(snapshot, revision)
                        and path.name == f"{index:08d}-{snapshot['source_digest']}.json",
                        "WRONG_SESSION",
                    )
                    fingerprint = digest([snapshot["identity"], snapshot["market"]])
                    if first is None:
                        first = fingerprint
                    require(first == fingerprint, "DECISION_CHANGED")
                    key = digest([session, revision, snapshot["source_digest"], VERSION])
                    report = dict(
                        key=key,
                        previous=previous,
                        snapshot_digest=digest(snapshot),
                        snapshot=snapshot,
                        summary=summarize(snapshot),
                    )
                    target = reports / session / (key + ".json")
                    expected.add(target)
                    publish(target, report)
                    previous = digest(report)
                require(set((reports / session).glob("*.json")) == expected, "DELIVERY_ROLLBACK")
                totals["sessions"] += 1
                totals["open"] += int(report["summary"]["status"] == "OPEN")
        except (OSError, ValueError, TypeError, KeyError, IndexError):
            totals["blocked"] += 1
    return totals


def _is_predecessor(recorded, approved):
    """A different SHA, directory prefix or timestamp alone cannot establish ancestry."""
    if token(recorded, 40) == token(approved, 40):
        return False
    result = subprocess.run(
        ["git", "--no-replace-objects", "--no-optional-locks", "merge-base", recorded, approved],
        cwd=Path(__file__).resolve().parents[3],
        env=dict(os.environ, GIT_NO_LAZY_FETCH="1", GIT_ALLOW_PROTOCOL=""),
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        timeout=10,
    )
    return result.returncode == 0 and result.stdout.strip() == recorded


def _stage_current(root, inbox, revision, predecessors):
    try:
        stage(root, inbox, revision, expected_session=root.name)
    except OtherRevision as other:
        # Never pass the prior snapshot to stage or publish. Validate the original
        # session again under its own revision, including close, DDO and readback.
        prior = other.revision
        if prior not in predecessors:
            predecessors[prior] = _is_predecessor(prior, revision)
        require(predecessors[prior], "UNPROVEN_PREDECESSOR")
        snapshot = collect(root, prior)
        validate(snapshot, prior)
        require(
            snapshot["identity"]["registration_digest"] == other.registration
            and snapshot["identity"]["session"] == root.name,
            "SESSION_DIRECTORY",
        )
        # An explicitly recorded plan measurement loss can leave C open even
        # after confirmed settlement. Unresolved execution must stay visible.
        require(
            snapshot["terminal"] in {"CONFIRMED_CLOSED", "CONFIRMED_NO_ENTRY"}
            and set(snapshot["gaps"])
            <= {
                "OBSERVATION_WRITE_FAILED_REVERSAL_PLAN_BOUND",
                "MISSING_REVERSAL_PLAN_OBSERVATION",
            },
            "UNRESOLVED_PREDECESSOR",
        )
        return "excluded"
    return "staged"


def scan(sources, inbox, revision):
    """Private host-side sweep. Never consume a historical source or resume a host."""
    require(sources.resolve() == sources and sources.is_dir(), "SOURCE_SCOPE")
    token(revision, 40)
    directory(inbox)
    predecessors = {}
    counts = dict(staged=0, waiting=0, excluded=0, blocked=0)
    for root in sorted(sources.glob("slot3-demo-*")):
        if not (root / "bounded-host-progress.json").exists():
            continue
        try:
            counts[_stage_current(root, inbox, revision, predecessors)] += 1
        except Invalid as exc:
            if str(exc) in ("NOT_TERMINAL", "DATABASE_BUSY"):
                counts["waiting"] += 1
            elif str(exc) == "NOT_CURRENT_TWO_HOUR_SESSION":
                counts["excluded"] += 1
            else:
                counts["blocked"] += 1
        except Exception:
            counts["blocked"] += 1
    return counts
