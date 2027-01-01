"""Finite offline cycle storage. No service, market I/O, selection or activation."""

from dataclasses import dataclass
import os
import json
from pathlib import Path

from scripts.ops.autonomy_control_v1 import ressourcen as ledger
from scripts.ops import offline_schedule_signal_v1 as signals
from scripts.ops import offline_schedule_archive_v1 as layout
from src.learning import stunde_null_schedule_v1 as s

check = s._check
VERSION = "s4.schedule.storage.v1"
# Upper bounds for one entire day including extensions, not average observed sizes.
ROLES = ("shadow1", "paper2", "slot3", "shadow4", "paper5")
LEARNING = (
    "learning_a",
    "learning_b",
    "meta",
    "gvef",
    "models",
    "followup",
    *(f"universe{i}" for i in range(1, 7)),
    *(f"ring{i}" for i in range(1, 9)),
)
BOUNDS = (
    "packet",
    "fit_row",
    "calibration",
    "qualification",
    "records",
    "register",
    "originals",
    "witness",
    "office",
    "vault",
    "ledger",
    "staging",
    "recovery",
    *ROLES,
    *LEARNING,
)


def _identity(name):
    path = Path(name)
    check(path.is_absolute() and path.resolve() == path, "STORAGE_PATH")
    st = path.stat()
    check(
        str(path) == name
        and path.is_dir()
        and st.st_uid == os.getuid()
        and not st.st_mode & 0o077
        and not os.path.lexists(path / "PAUSE"),
        "STORAGE_PATH",
    )
    return [name, st.st_dev, st.st_ino]


def _future(name):
    path = Path(name)
    check(path.is_absolute() and path.resolve() == path, "STORAGE_PATH")
    check(str(path) == name and not path.is_symlink(), "STORAGE_PATH")
    if path.exists():
        check(_identity(name)[1] == path.parent.stat().st_dev, "STORAGE_MOUNT")
    return _identity(str(path.parent))


def progress_reserve(reservation, *, create=False, preview=False):
    """Separate whole-life claim on the same ledger as studies and the learning cycle."""
    check(
        set(reservation) == {"cycle", "grant", "budget", "bytes"}
        and s.pin(reservation["cycle"])
        and s.pin(reservation["grant"])
        and s.stamp(reservation["bytes"])
        and not (create and preview),
        "STORAGE_PROGRESS",
    )
    name, dev, _ = reservation["budget"]
    root = Path(name)
    signals._layout(root)
    check(_identity(name) == reservation["budget"], "STORAGE_PROGRESS_IDENTITY")
    key = s.dg(["s4.progress.reserve.v1", reservation["cycle"]])
    claim = dict(binding=s.dg(reservation), bytes={str(dev): reservation["bytes"]})
    state = ledger._inspect(
        root,
        {str(dev): root},
        key,
        claim,
        extra={},
        commit=create,
        require_existing=not (create or preview),
    )
    check(state == "OK", "STORAGE_PROGRESS_" + state)
    return state


def _progress(profile):
    reservation = profile.get("custody", {}).get("progress")
    if reservation is not None:
        check(
            reservation["cycle"] == profile["cycle"]
            and reservation["budget"][0] == profile["budget"],
            "STORAGE_PROGRESS_SCOPE",
        )
        progress_reserve(reservation)


def project(entries, timing, profile):
    """Price all options before choice, then one set of five roles for each scheduled day."""
    check(
        set(profile) - {"custody"}
        == {"cycle", "basis", "budget", "office", "vault", "effects", "days", "bytes"}
        and s.pin(profile["cycle"])
        and s.pin(profile["basis"])
        and set(profile["days"]) == {r["day"] for r in timing["days"]},
        "STORAGE_PROFILE",
    )
    b = profile["bytes"]
    check(set(b) == set(BOUNDS) and all(s.stamp(x) for x in b.values()), "STORAGE_BOUNDS")
    locations = {}
    amounts = {}
    detail = []
    roots = []

    def add(name, n, *, future=False):
        # Run the complete non-live path check on actual destinations at admission.
        # Subsequent telemetry must never recursively scan every archive per request.
        signals._layout(Path(name))
        identity = _future(name) if future else _identity(name)
        locations[name] = [future, identity]
        dev = str(identity[1])
        amounts[dev] = amounts.get(dev, 0) + n
        roots.append(s._identity(Path(name)))

    # Scratch/rollback peaks coexist with retained data. No compression credit.
    scratch = b["staging"] + b["recovery"]
    n = len(entries)
    for k, cost in (
        ("budget", b["ledger"]),
        ("office", b["office"]),
        ("vault", b["vault"]),
        ("effects", sum(b[k] for k in LEARNING)),
    ):
        add(profile[k], n * cost + scratch)
    if "custody" in profile:
        # Whole-commission bounds include checkpoints and both receipt streams.
        escrow = profile["custody"]
        check(
            set(escrow) - {"progress"} == {"primary", "witness", "primary_bytes", "witness_bytes"}
            and all(s.stamp(escrow[k + "_bytes"]) for k in ("primary", "witness")),
            "STORAGE_CUSTODY",
        )
        _progress(profile)
        for role in ("primary", "witness"):
            add(escrow[role], escrow[role + "_bytes"] + scratch)
    if "handoff" in timing:
        # Private claim, terminal references and the optional initial evidence list.
        marker = timing["handoff"]
        size = len(json.dumps([marker, timing.get("failure_memory")]).encode())
        size += sum(len(json.dumps(entry["root"]).encode()) for entry in entries)
        if "custody" in marker:
            # At most the extra training attempts plus the terminal rejection per day.
            count = sum(
                len(e["universe"]) * r["retry_reserve"] + 1
                for e, r in zip(entries, timing["days"], strict=True)
            )
            size += 80 * count
            if "checkpoints" in marker["custody"]:
                # Claim and receipt each require one intention and one confirmation.
                add(marker["custody"]["checkpoints"][0], 4 * b["ledger"] + scratch)
            # Initial diagnostics are stored byte-for-byte, base64 encoded once.
            initial = (
                0
                if marker["index"]
                else sum(
                    4 * ((Path(ref["receipt"]).stat().st_size + 2) // 3)
                    for ref in timing.get("failure_memory", [])
                    if ref["kind"] == "diagnostic"
                )
            )
            add(
                marker["custody"]["root"][0],
                n * b["ledger"] + size + scratch + initial + count * b["packet"],
            )
        add(marker["location"][0], n * b["ledger"] + size + scratch)
    for entry, row in zip(entries, timing["days"], strict=True):
        day = row["day"]
        spec = entry["draft"]
        options = len(entry["universe"])
        packets = row["estimate"]["packets"]
        # One table at freeze. Packet includes references, calibration the compact close.
        tables = 1 if layout.compact(timing) else entry["constraints"]["minimum"] * options + 3
        archive = packets * b["packet"] + tables * options * b["fit_row"] + b["calibration"]
        if "followup" in row:
            # One bound question set in the private plan. No duplicate public payloads.
            archive += len(json.dumps({"followup": row["followup"]}, sort_keys=True).encode())
        work = profile["days"][day]
        add(entry["root"], archive + scratch, future=True)
        add(
            work,
            options * b["qualification"]
            + sum(b[k] for k in ROLES)
            + b["originals"]
            + b["witness"]
            + scratch,
            future=True,
        )
        for k in ("records", "register"):
            check(k in spec, "STORAGE_TARGET")
            add(spec[k], b[k] + scratch)
        detail.append(
            dict(
                day=day,
                work=work,
                archive=entry["root"],
                records=spec["records"],
                register=spec["register"],
                universe=s.dg(entry["universe"]),
                packets=packets,
                archive_bytes=archive,
                options=options,
            )
        )
    for i, root in enumerate(roots):
        check(
            all(not root.is_relative_to(r) and not r.is_relative_to(root) for r in roots[:i]),
            "STORAGE_OVERLAP",
        )
    return s.sealed(
        dict(
            schema=VERSION,
            authority="NONE",
            profile=profile,
            timing=s.dg(timing),
            locations=locations,
            volumes=amounts,
            days=detail,
        )
    )


def _access(
    ticket, *, create=False, preview=False, terminal=None, terminal_pin=None, telemetry=None
):
    """Never recreate a lost reservation on readback. A stopped cycle stays charged."""
    body = s.read(ticket, ticket["sha256"])
    check(body["schema"] == VERSION and body["authority"] == "NONE", "STORAGE_TICKET")
    volumes = {}
    for name, (future, identity) in body["locations"].items():
        current = _future(name) if future else _identity(name)
        check(current == identity, "STORAGE_IDENTITY")
        volumes[str(current[1])] = Path(current[0])
    profile = body["profile"]
    _progress(profile)
    key = s.dg([VERSION, profile["cycle"]])
    claim = dict(binding=ticket["sha256"], bytes=body["volumes"])
    state = ledger._inspect(
        Path(profile["budget"]),
        volumes,
        key,
        claim,
        extra={},
        commit=create or terminal is not None,
        require_existing=not (create or preview),
        release=terminal is not None,
        terminal=terminal,
        cycle=True,
        terminal_pin=terminal_pin,
        telemetry=telemetry,
    )
    if telemetry is not None:
        return state
    check(state == ("RELEASED" if terminal else "OK"), "STORAGE_" + state.removeprefix("STORAGE_"))
    return state


def snapshot(ticket):
    """Report actual host telemetry including other studies under the shared read lock."""
    telemetry = {}
    state = _access(ticket, telemetry=telemetry)
    return dict(authority="NONE", status=state, volumes=telemetry, ticket=ticket["sha256"])


@dataclass(frozen=True)
class Guard:
    veto: object
    programme: str
    body: dict

    def __post_init__(self):
        check(s.dg(self.body) == self.programme, "STORAGE_GUARD")

    @property
    def ticket(self):
        return self.body["storage"]

    def __call__(self):
        self.veto()
        monitor(self.ticket)


def monitor(ticket):
    """Read the actual shared reservations and capacity of every target volume."""
    return _access(ticket)


def bind(ticket, root, spec):
    (day,) = spec["windows"]
    rows = [row for row in ticket["body"]["days"] if row["day"] == day]
    check(
        len(rows) == 1
        and rows[0]["work"] == str(root)
        and all(rows[0][k] == spec[k] for k in ("records", "register"))
        and rows[0]["universe"] == s.dg(sorted(spec["qualification"]["days"][day])),
        "STORAGE_DAY",
    )
    monitor(ticket)


def check_programme(plan):
    """A ticketed programme cannot silently add an unpriced successor or change volumes."""
    days = plan["days"]
    tickets = [e["proposal"]["body"]["study"].get("storage") for e in days]
    if all(t is None for t in tickets):
        return None
    ticket = tickets[0]
    check(ticket and all(t == ticket for t in tickets), "STORAGE_MIXED")
    body = ticket["body"]
    check(
        [r["day"] for r in body["days"]] == [str(e["preview"]["body"]["open_ns"]) for e in days]
        and all(plan[k][0] == body["profile"][k] for k in ("office", "vault")),
        "STORAGE_SCOPE",
    )
    monitor(ticket)
    return ticket


def complete(ticket, *, keeper, trusted, programme=None, archive=None):
    """Release only after independent, immutable terminal custody and a full cold read."""
    body = s.read(ticket, ticket["sha256"])
    address = VERSION + "/" + body["profile"]["cycle"] + "/terminal"
    check(s.pin(trusted) and keeper.lookup(address) == trusted, "STORAGE_TERMINAL")
    terminal = keeper.original(trusted)
    record = s.read(terminal, trusted)
    if archive is not None:
        from scripts.ops import offline_schedule_cycle_archive_v1 as cold

        check(type(archive) is cold.CycleArchive and record["status"] == "DONE", "COLD_TERMINAL")
        archive.guard()
    check(
        record["ticket"] == ticket["sha256"]
        and record["authority"] == "NONE"
        and s.pin(record["evidence"])
        and record["quiescent"] is True,
        "STORAGE_TERMINAL",
    )
    # A previous attempt can have committed its closure before the ledger mirror.
    # Only the very same externally held terminal receipt may finish that transition.
    root = Path(body["profile"]["budget"])
    closed = root / ("closed-" + s.dg([VERSION, body["profile"]["cycle"]]) + ".json")
    if record["status"] == "DONE":
        from scripts.ops import offline_schedule_continuity_v1 as continuity

        receipts = record["readbacks"]
        check(
            s.pin(record["programme"])
            and s.pin(record["next_effect"])
            and type(receipts) is list
            and len(receipts) == len(body["days"])
            and all(s.pin(pin) for pin in receipts),
            "STORAGE_EFFECT",
        )
        if not os.path.lexists(closed):
            check(
                type(programme) is continuity.Programme
                and programme.keeper is keeper
                and record["programme"] == programme.trusted
                and check_programme(programme._plan()) == ticket,
                "STORAGE_PROGRAMME",
            )
            actual = [programme.readback(int(row["day"]))["sha256"] for row in body["days"]]
            check(receipts == actual, "STORAGE_EFFECT")
        held_effect = keeper.original(record["next_effect"])
        effect = s.read(held_effect, record["next_effect"])
        check(
            effect["ticket"] == ticket["sha256"]
            and effect["programme"] == record["programme"]
            and effect["readbacks"] == receipts
            and effect["authority"] == "NONE"
            and s.pin(effect["evidence"])
            and effect["evidence"] == record["evidence"],
            "STORAGE_EFFECT",
        )
    elif record["status"] == "INCOMPLETE":
        from scripts.ops import offline_schedule_continuity_v1 as continuity

        check(
            set(record) == {"status", "programme", "ticket", "evidence", "authority", "quiescent"}
            and s.pin(record["programme"]),
            "STORAGE_INCOMPLETE",
        )
        series = s.read(keeper.original(record["evidence"]), record["evidence"])
        check(
            series["policy"] == continuity._CLOSURE
            and series["programme"] == record["programme"]
            and series["status"] == "INCOMPLETE"
            and series["authority"] == "NONE"
            and series["learning_effect_confirmed"] is False
            and [str(d["open_ns"]) for d in series["days"]] == [d["day"] for d in body["days"]]
            and any(d["status"] != "MEASURED" for d in series["days"]),
            "STORAGE_INCOMPLETE",
        )
        if not os.path.lexists(closed):
            check(
                type(programme) is continuity.Programme
                and programme.keeper is keeper
                and programme.trusted == record["programme"]
                and check_programme(programme._plan()) == ticket,
                "STORAGE_PROGRAMME",
            )
            check(programme.series_close()["sha256"] == record["evidence"], "STORAGE_INCOMPLETE")
    else:
        check(record["status"] == "STOP" and record["abandoned"] is True, "STORAGE_TERMINAL")
    if archive is not None:
        receipt = archive._before_release(
            ticket, terminal, held_effect, already_closed=os.path.lexists(closed)
        )

    def final():
        if archive is not None:
            archive.guard()
        return keeper.lookup(address) == trusted

    state = _access(ticket, terminal=final, terminal_pin=trusted)
    return state if archive is None else receipt
