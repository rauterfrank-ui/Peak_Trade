"""I39. Restartable, isolated Paper window consumer. The parent retains the last receipt."""

from contextlib import closing, contextmanager
from decimal import Decimal
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3

from src.experiments import double_play_effect_portfolio_v1 as portfolio
from src.experiments import double_play_test_recovery_v1 as journal
from src.experiments.double_play_comparison_lock_v1 import digest, encode, pin, sealed, stamp
from src.ops.productive_futures_accounting_runtime_binding_v1.models_v1 import ContractMetadataV1

VERSION = "double_play_window_worker.i39.v1"
DATABASE = "i39-windows.sqlite"
APPLICATION_ID = 0x49333901


def require(ok, reason):
    if not ok:
        raise ValueError("I39_" + reason)


def _engine():
    modules = (
        portfolio,
        portfolio.risk,
        portfolio.risk.costs,
        portfolio.effect,
        portfolio.effect.first,
    )
    return digest(
        {
            "worker": sha256(Path(__file__).read_bytes()).hexdigest(),
            **{m.__name__: sha256(Path(m.__file__).read_bytes()).hexdigest() for m in modules},
        }
    )


def start(
    *,
    proof,
    trusted_first,
    portfolio,
    plan,
    trusted_plan,
    continuation,
    trusted_continuation,
    statement=None,
    trusted_statement=None,
    saved=None,
):
    """Adapt the first I38 snapshot. Never transport a derived cache or a write path."""
    fixed = dict(proof)
    del fixed["root"]
    at = fixed.pop("as_of_ns")
    fixed["contract"] = fixed["contract"].to_dict()
    return json.loads(
        encode(
            dict(
                origin=dict(
                    proof=fixed,
                    trusted_first=trusted_first,
                    portfolio=portfolio,
                    plan=plan,
                    trusted_plan=trusted_plan,
                    engine=_engine(),
                ),
                **update(
                    at,
                    continuation=continuation,
                    trusted_continuation=trusted_continuation,
                    statement=statement,
                    trusted_statement=trusted_statement,
                ),
            )
        )
    )


def update(
    as_of_ns,
    *,
    continuation=None,
    trusted_continuation=None,
    statement=None,
    trusted_statement=None,
):
    """Only changed evidence is needed. A missing field retains its previous value."""
    require(stamp(as_of_ns), "TIME")
    event = dict(as_of_ns=as_of_ns)
    for name, packet, anchor in (
        ("continuation", continuation, trusted_continuation),
        ("statement", statement, trusted_statement),
    ):
        require((packet is None) == (anchor is None), "PIN")
        if packet is not None:
            require(
                pin(anchor)
                and set(packet) == {"body", "sha256"}
                and digest(packet["body"]) == packet["sha256"] == anchor,
                "SEAL",
            )
            event[name] = packet
            event["trusted_" + name] = anchor
    require(len(event) > 1, "EMPTY")
    return json.loads(encode(event))


@contextmanager
def _store(root, create):
    # Let the journal accept a stop during replay. Lock it only at final readback.
    with closing(journal._connect(root)) as source:
        require(source.execute("PRAGMA journal_mode").fetchone() == ("delete",), "JOURNAL_MODE")
        path = root / DATABASE
        if create:
            try:
                path.touch(mode=0o600, exist_ok=False)
            except FileExistsError:
                pass
        for suffix in ("", "-journal", "-wal", "-shm"):
            p = Path(str(path) + suffix)
            require(not p.is_symlink(), "PATH")
            if suffix and not p.exists():
                continue
            require(
                p.is_file()
                and p.stat().st_uid == os.getuid()
                and p.stat().st_nlink == 1
                and not p.stat().st_mode & 0o077,
                "PATH",
            )
        with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, timeout=0.25)) as db, db:
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("BEGIN IMMEDIATE")
            application = db.execute("PRAGMA application_id").fetchone()[0]
            if create and application == 0:
                require(not db.execute("SELECT 1 FROM sqlite_master").fetchone(), "FOREIGN_DB")
                db.execute(f"PRAGMA application_id={APPLICATION_ID}")
                db.execute("CREATE TABLE events(seq INTEGER PRIMARY KEY, payload BLOB NOT NULL)")
            else:
                require(application == APPLICATION_ID, "FOREIGN_DB")
            db.execute(
                "CREATE TABLE IF NOT EXISTS latest(id INTEGER PRIMARY KEY CHECK(id=1), result BLOB NOT NULL)"
            )
            yield db, source


def _inputs(root, events):
    origin = events[0]["origin"]
    require(origin["engine"] == _engine(), "ENGINE")
    fixed = dict(origin["proof"])
    contract = fixed.pop("contract")
    native = ContractMetadataV1(
        **{
            k: v if k in {"symbol", "quote_currency", "contract_type"} else Decimal(v)
            for k, v in contract.items()
        }
    )
    require(native.to_dict() == contract, "CONTRACT")
    continuation = receipt = None
    for i, event in enumerate(events):
        fields = dict(event)
        if i == 0:
            del fields["origin"]
        require(
            set(fields)
            <= {
                "as_of_ns",
                "continuation",
                "trusted_continuation",
                "statement",
                "trusted_statement",
            }
            and fields == update(**fields),
            "FIELDS",
        )
        if "continuation" in fields:
            continuation = fields["continuation"], fields["trusted_continuation"]
        require(continuation is not None, "TAPE")
        if "statement" in fields:
            current = fields["statement"], fields["trusted_statement"]
            require(receipt is None or current == receipt, "STATEMENT_CHANGED")
            receipt = current
        yield (
            dict(
                proof=dict(**fixed, root=root, contract=native, as_of_ns=fields["as_of_ns"]),
                trusted_first=origin["trusted_first"],
                continuation=continuation[0],
                trusted_continuation=continuation[1],
            ),
            receipt,
        )


def _chain(parent, event):
    return digest(dict(schema=VERSION, parent=parent, event=event))


def _project(root, events):
    origin = events[0]["origin"]
    require(
        set(origin) == {"proof", "trusted_first", "portfolio", "plan", "trusted_plan", "engine"},
        "ORIGIN",
    )
    shared = {k: origin[k] for k in ("portfolio", "plan", "trusted_plan")}
    stream = portfolio.follow(_inputs(root, events), **shared)
    result = next(stream)
    for replacement in stream:
        result = replacement
    return result


def _replace(db, raw):
    db.execute("INSERT OR REPLACE INTO latest VALUES (1, ?)", (raw,))


def advance(root, *, trusted, event=None):
    """Replay from originals. A lost acknowledgement permits only exact last-message retry."""
    root = Path(root)
    require(trusted is None or pin(trusted), "PIN")
    if event is not None:
        event = json.loads(encode(event))
        require(type(event) is dict, "EVENT")
        if trusted is None:
            require("origin" in event, "ORIGIN")
    with _store(root, trusted is None and event is not None) as (db, source):
        events = []
        previous = head = None
        for seq, payload in db.execute("SELECT seq,payload FROM events ORDER BY seq"):
            item = json.loads(payload)
            require(seq == len(events) + 1 and payload == encode(item), "LOG")
            events.append(item)
            previous, head = head, _chain(head, item)
        duplicate = bool(events and event is not None and encode(events[-1]) == encode(event))
        require(head == trusted or (duplicate and previous == trusted), "HEAD")
        fresh = event is not None and not duplicate
        if fresh:
            require(("origin" in event) == (trusted is None), "ORIGIN")
            events.append(event)
            head = _chain(head, event)
        require(events, "EMPTY")
        result = _project(root, events)
        raw = encode(result)
        row = db.execute("SELECT result FROM latest WHERE id=1").fetchone()
        if fresh:
            db.execute("INSERT INTO events VALUES (?,?)", (len(events), encode(event)))
        if row != (raw,):
            _replace(db, raw)
        source.execute("BEGIN")
        expected = events[0]["origin"]["proof"]["expected"]
        require(journal._audit(source)[-1]["sha256"] == expected, "JOURNAL_CHANGED")
        receipt = sealed(
            dict(
                schema=VERSION,
                head=head,
                delivery=digest(events[-1]),
                sequence=len(events),
                result=digest(result),
                status=result["report"]["body"]["status"],
                upstream=result["costs"]["body"]["status"],
                decision=result["report"]["body"]["decision"],
                authority="NONE",
            )
        )
        return dict(
            receipt=receipt, result=result, fresh=fresh, repaired=not fresh and row != (raw,)
        )
