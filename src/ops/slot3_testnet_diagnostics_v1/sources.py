"""Read the terminal Slot 3 journal and immutable evidence. No host start or recovery."""

from collections import defaultdict
from contextlib import closing, contextmanager
from datetime import datetime
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
import re
import sqlite3

from src.ops.btc_demo_session_control_v1 import (
    BoundedDemoSessionRegistrationV1,
    SLOT3_TESTNET_DURATION_SECONDS,
)
from src.ops.portfolio_capital_reservation_budget_v1.durable_store_v1 import digest
from src.ops.slot3_demo_ranked_binding_v1 import (
    RankedDemoBoundV1,
    validate_ranked_budget_binding_v1,
)


class Invalid(ValueError):
    """Fixed codes only. Do not copy raw input into job logs."""


class OtherRevision(Invalid):
    """Only an intact ranking witness can identify a candidate for historical readback."""

    def __init__(self, revision, registration):
        super().__init__("REVISION_OR_SESSION")
        self.revision = revision
        self.registration = registration


def require(condition, code):
    if not condition:
        raise Invalid(code)


def unique(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs), "DUPLICATE_KEY")
    return result


def decode(raw):
    return json.loads(raw, object_pairs_hook=unique)


def token(value, size=64):
    require(
        isinstance(value, str) and re.fullmatch(r"[a-f0-9]{%d}" % size, value), "INVALID_DIGEST"
    )
    return value


def utc(value):
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    require(dt.tzinfo is not None, "UTC_REQUIRED")
    return dt.timestamp()


def number(value):
    n = Decimal(str(value))
    require(n.is_finite(), "NON_FINITE")
    return n


def one(rows, code):
    require(len(rows) == 1, code)
    return rows[0]


def check_file(path):
    if not path.exists() and not path.is_symlink():
        raise FileNotFoundError("SOURCE_PENDING")
    require(
        path.is_file() and path.resolve() == path and path.stat().st_nlink == 1, "SOURCE_REDIRECTED"
    )
    return path


def checkpointed(path):
    for suffix in ("-wal", "-journal"):
        sidecar = path.with_name(path.name + suffix)
        if sidecar.exists() or sidecar.is_symlink():
            require(check_file(sidecar).stat().st_size == 0, "DATABASE_BUSY")


class Session:
    def __init__(self, root: Path, revision: str):
        self.root = root.absolute()
        require(self.root.resolve() == self.root and self.root.is_dir(), "SESSION_REDIRECTED")
        self.hashes = {}
        self.collections = {}
        self.gaps = set()
        self.lost_plan_observations = set()
        self.obs = self.root / "slot3-observations"
        self.lane = self.root / "testnet-state/LANE_3"
        self.progress = self.read(self.root / "bounded-host-progress.json")
        p = self.progress
        require(
            p["schema"] == "btc_demo_bounded_host_progress.v1"
            and p["status"]
            in {"CONFIRMED_CLOSED", "CONFIRMED_NO_ENTRY", "CLOSE_UNCONFIRMED_HOLD_RETAINED"},
            "NOT_TERMINAL",
        )
        profile = self.read(self.root / "btc-lane3-testnet.json")
        require(
            (profile["lane"], profile["environment"]) == ("LANE_3", "TESTNET")
            and profile["roots"]["lane"] == str(self.lane),
            "PROFILE_SCOPE",
        )
        with self.database(
            self.root / "testnet-state/budget-owner/owner/reservations.sqlite3"
        ) as db:
            self.revisions = {}
            previous = ""
            seq = 0
            probe = None
            windows = []
            clock_digest = None
            for index, parent, checksum, raw in db.execute(
                "SELECT seq,previous,digest,payload FROM states ORDER BY seq"
            ):
                seq += 1
                state = decode(raw)
                require(
                    index == seq
                    and previous == parent
                    and digest(dict(seq=seq, previous=parent, state=state)) == checksum,
                    "JOURNAL_CHAIN",
                )
                control = state.get("bounded_demo_session_control") or {}
                record = control.get("registration", {})
                if probe is not None or record.get("single_signal_probe"):
                    current = BoundedDemoSessionRegistrationV1(**record)
                    require(
                        current.single_signal_probe
                        and current.digest_v1() == control["registration_digest"],
                        "PROBE_REGISTRATION",
                    )
                    if probe is None:
                        require(
                            current.first_booking_utc is None and control["phase"] == "RUNNING",
                            "PROBE_INITIAL",
                        )
                    elif current != probe:
                        require(
                            current.digest_v1() == probe.digest_v1()
                            and probe.first_booking_utc is None
                            and current.first_booking_utc is not None
                            and control["phase"] == "RUNNING",
                            "PROBE_CLOCK_HISTORY",
                        )
                        linked = one(
                            [
                                link
                                for link in state["execution_links"].values()
                                if (link.get("reconciliation") or {}).get("snapshot_digest")
                                == current.first_booking_source
                            ],
                            "PROBE_CLOCK_LINK",
                        )
                        require(
                            linked["reconciliation"]["matched"] is True
                            and linked["reconciliation"]["decision"]["outcome"]
                            == "CONFIRMED_FILLED",
                            "PROBE_CLOCK_FILL",
                        )
                    probe = current
                if windows or record.get("interruptions"):
                    current = BoundedDemoSessionRegistrationV1(**record)
                    if len(current.interruptions) != len(windows):
                        proof = self.sealed(
                            self.root / "scheduled-recovery" / f"exit-{len(windows)}.json"
                        )
                        require(
                            control["phase"] == "RUNNING"
                            and proof
                            == dict(
                                registration=current.digest_v1(),
                                clock=clock_digest,
                                at=current.interruptions[-1][0],
                                head=parent,
                            )
                            and current.interruptions[-1][2] == parent,
                            "SLOT3_CLOCK_PROOF",
                        )
                        windows.append(current.interruptions[-1])
                        clock_digest = current.clock_digest
                    require(
                        current.interruptions == tuple(windows)
                        and current.clock_digest == clock_digest,
                        "SLOT3_CLOCK_HISTORY",
                    )
                self.revisions[(seq, checksum)] = state.get("execution_links", {})
                previous = checksum
            require(seq > 0, "EMPTY_JOURNAL")
        self.state = state
        control = self.control = state["bounded_demo_session_control"]
        reg = self.reg = BoundedDemoSessionRegistrationV1(**control["registration"])
        require(
            (p["status"], control["phase"])
            in {
                ("CONFIRMED_CLOSED", "CLOSED"),
                ("CONFIRMED_NO_ENTRY", "COMPLETED_NO_ENTRY"),
                ("CLOSE_UNCONFIRMED_HOLD_RETAINED", "CLOSING"),
                ("CLOSE_UNCONFIRMED_HOLD_RETAINED", "RUNNING"),
            },
            "TERMINAL_CONTRADICTION",
        )
        self.registration = reg.digest_v1()
        require(
            reg.duration_seconds == SLOT3_TESTNET_DURATION_SECONDS == 7200,
            "NOT_CURRENT_TWO_HOUR_SESSION",
        )
        require(
            self.registration == control["registration_digest"] == p["registration_digest"]
            and reg.session_id == p["session_id"]
            and p["operator_start_digest"] == reg.operator_start_digest
            and reg.native_id == profile["instrument"]
            and state["execution_environment"] == "TESTNET"
            and state["account_identity"] == reg.account_identity
            and set(state["lane_bindings"]) == {"LANE_3"},
            "SESSION_SCOPE",
        )
        binding = state["lane_bindings"]["LANE_3"]
        bound = RankedDemoBoundV1(**binding["bound"])
        require(
            binding["lane_id"] == "LANE_3"
            and validate_ranked_budget_binding_v1(bound, account=reg.account_identity)
            and bound.venue_native_id == reg.native_id
            and bound.instrument_id == reg.instrument_id
            and bound.selection_integrity_digest == profile["selection_digest"],
            "RANK_BINDING",
        )
        self.witness = decode(bound.upstream_rank_order_witness)
        self.revision = token(revision, 40)
        require(
            self.witness["session"] == reg.session_id
            and self.witness.get("manual_selection", {}).get("testnet_root", str(self.root))
            == str(self.root),
            "REVISION_OR_SESSION",
        )
        recorded = token(self.witness["revision"], 40)
        if recorded != self.revision:
            raise OtherRevision(recorded, self.registration)
        policy = state["entry_budget_policy"]
        allocation = state["slot_capital_allocation"]
        require(
            policy["currency"] == "USDC"
            and policy["allowed_slot_ids"] == ["LANE_3"]
            and number(policy["per_entry_notional_limit"])
            == number(policy["per_slot_reserved_notional_limit"])
            == 25
            and number(allocation["declaration"]["initial_usdc_by_slot"]["LANE_3"]) == 25,
            "BUDGET",
        )
        self.identity = dict(
            session=reg.session_id,
            lane="LANE_3",
            environment="TESTNET",
            registration_digest=self.registration,
            instrument=reg.native_id,
            selection_digest=bound.selection_integrity_digest,
        )
        self.events = self.rows(self.obs / "events")
        self.by_cycle = defaultdict(list)
        for event in self.events:
            self.by_cycle[(event["stage"], event.get("cycle"))].append(event)
        self.notices = self.rows(self.obs / "stream/events")
        for row in self.events + self.notices:
            require(all(row[k] == v for k, v in self.identity.items()), "FOREIGN_EVENT")
        if not self.events:
            self.gaps.add("NO_OBSERVATIONS")
        self.closedir = self.lane / "session-close" / self.registration

    def lost_plan_in_process(self, mark, clock):
        """Check the host receipt against the independently bound N1 decision."""
        binding = dict(
            registration_digest=self.registration,
            process_clock=token(clock, 32),
            envelope=mark["assessed"]["envelope"],
            cycle=mark["cycle"],
            signal=mark["source_digest"],
        )
        return digest(binding) in self.lost_plan_observations

    def paths(self, folder):
        require(folder.resolve() == folder, "FOREIGN_DIRECTORY")
        paths = sorted(folder.glob("*.json"))
        self.collections[folder] = paths
        return paths

    def rows(self, folder):
        return [self.read(path) for path in self.paths(folder)]

    def _bytes(self, path):
        require(path.is_relative_to(self.root) and ".." not in path.parts, "SOURCE_PATH")
        data = check_file(path).read_bytes()
        key = str(path.relative_to(self.root))
        sha = sha256(data).hexdigest()
        require(self.hashes.setdefault(key, sha) == sha, "SOURCE_CHANGED")
        return data

    def read(self, path):
        return decode(self._bytes(path))

    def sealed(self, path, key="body"):
        obj = self.read(path)
        require(obj["sha256"] == digest(obj[key]), "PACKET_CHECKSUM")
        return obj[key]

    @contextmanager
    def database(self, path):
        # immutable=1 prevents SQLite creating SHM/WAL sidecars on retained WAL databases.
        checkpointed(path)
        self._bytes(path)
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
            db.execute("PRAGMA query_only=ON")
            db.execute("PRAGMA trusted_schema=OFF")
            require(db.execute("PRAGMA quick_check").fetchall() == [("ok",)], "DATABASE_INVALID")
            yield db

    def recheck(self):
        for folder, files in self.collections.items():
            require(sorted(folder.glob("*.json")) == files, "SOURCE_SET_CHANGED")
        for name in self.hashes:
            f = self.root / name
            if name.endswith(".sqlite3"):
                checkpointed(f)
            self._bytes(f)
        return digest(self.hashes)
