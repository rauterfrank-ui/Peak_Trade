"""I12. Read only the pinned archive and creation receipts. No new session or training."""

import argparse
import gzip
import json
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

from scripts.ops import prepare_double_play_paper_pair_v1 as paper
from scripts.ops import prepare_double_play_shadow_signal_v1 as signals
from src.experiments import double_play_independent_study_v1 as study
from src.experiments.double_play_comparison_lock_v1 import pin, read, sealed, stamp

PINS = {
    "I07": "8d14f82ef73d9e4d7d901cfb73405462c75695299c557a7d0df823a2eb87d942",
    "I11": "d89d6a8a54f0bd62801fbe14e260910d8948b2a223138ca6628d30bb6eaa71c1",
    "24": study.registration.REPORT24,
    "25": "014fc01266b59178f4ad22d028fe7364ccaf6c0189c03ab761d28dd4c2246474",
    "26": "db4a064cdcb920cf3e657ab389c6ef2c7874bb80a9d38dc78fac7f7d16cf64a6",
}
GENERATIONS = {
    "49335646858": "c31cfc222ffac0eb064ddf8337719132a744b24111af6364908f18ec35b9d197",
    "49590594194": "21c4c7ca6fa55ed6e794524ccb0190e70b52441a3be6506e4ba8a6ffa3eb4390",
    "8372691855028772": "22355f8ac40e1b5592d869aa9d445c5dcd7d19e75cb77a99aec9ad4546ec6972",
    "50100783401": "38779c99c479356ce6626f3778a87f7018e545780006210d6f38b358fb976634",
}


def generation(raw, run):
    study.require(sha256(raw).hexdigest() == GENERATIONS[run], "GENERATION")
    value = json.loads(raw)
    identity = json.loads(value["identity"])
    selections = value["selections"]
    study.require(
        str(identity[5]) == run
        and stamp(identity[7])
        and pin(value["ranking"])
        and set(selections) == {f"LANE_{k}" for k in study.lock.SLOTS}
        and all(pin(v) for v in selections.values()),
        "SELECTIONS",
    )
    return dict(
        run=run,
        created_ns=identity[7] * 10**9,
        revision=identity[6],
        ranking=value["ranking"],
        generation=GENERATIONS[run],
        slots=[
            dict(
                slot=k,
                mode=mode,
                role=role,
                selection=selections[f"LANE_{k}"],
                session=f"scheduled-{run}-s{k}",
                status="NO_PRIOR_I12_ORDER",
                training_allowed=False,
            )
            for k, (mode, role) in study.lock.SLOTS.items()
        ],
    )


def settle_verified(
    state,
    commit,
    outcome,
    *,
    trusted_state,
    trusted_commit,
    trusted_outcome,
    reference=None,
    trusted_reference=None,
):
    """Require the original, typed slot manifest and decision at the local reader."""
    c = read(commit, trusted_commit)
    session = c["selection"]["session"]
    root = Path.home() / ".local/state/peak_trade/scheduled-test-slots-v1/receiver"
    folder = root / session
    study.require(folder.parent == root and folder.name == session, "PATH")
    rec, pred = c["record"], c["prediction"]
    proof = signals.verified_return(
        folder,
        rec,
        pred,
        outcome,
        trusted_record=rec["sha256"],
        trusted_prediction=pred["sha256"],
        trusted_outcome=trusted_outcome,
        reference=reference,
        trusted_reference=trusted_reference,
    )
    return study.settle_signal(
        state,
        commit,
        outcome,
        trusted_state=trusted_state,
        trusted_commit=trusted_commit,
        trusted_outcome=trusted_outcome,
        verified_result=proof["sha256"],
        reference=reference,
        trusted_reference=trusted_reference,
    )


def prepare(root):
    def one(pattern):
        (p,) = root.glob(pattern)
        study.require(p.resolve() == p and p.is_file(), "PATH")
        return p

    def load(n):
        pattern = {"I07": "I07-*.json", "I11": "I11-*.json.gz"}.get(n, f"Schritt-{n}-*.json")
        p = one(pattern)
        raw = p.read_bytes()
        return read(json.loads(gzip.decompress(raw) if p.suffix == ".gz" else raw), PINS[n])

    static = load("24")
    prior = load("I07")
    meta = load("I11")
    study.require(
        static["order"] is None
        and not static["independent_test_allowed"]
        and prior["independent_test_allowed"] is False
        and meta["role"] == "ARCHIVE_DIAGNOSTIC"
        and meta["registration_allowed"] is meta["training_allowed"] is False,
        "AUTHORITY",
    )
    drafts = {}
    for q in study.registration.QUESTIONS:
        d = prior["drafts"][q]
        b = read(d, d["sha256"])
        study.require(
            b["protocol"] == study.registration.protocol(q)
            and b["order"] is None
            and b["independent_test_allowed"] is False,
            "DRAFT",
        )
        drafts[q] = dict(pin=d["sha256"], status=b["status"])
    shadow = load("25")
    base = Path.home() / ".local/state/peak_trade/scheduled-test-slots-v1"
    for r in shadow["sessions"]:
        study.require(
            study.paper.series(r["session"]) in study.registration.INSPECTED
            and signals.inspect(base / "receiver" / r["session"], shadow["historical_instruments"])
            == r,
            "SHADOW",
        )
    args = SimpleNamespace(
        plan=one("Schritt-11-*.json"),
        comparison=one("Schritt-13-*.json.gz"),
        forecast=one("Schritt-14-*.json.gz"),
        paths=one("Schritt-15-*.json.gz"),
        review=one("Schritt-17-*.json.gz"),
        lock=one("Schritt-24-*.json"),
        shadow=one("Schritt-25-*.json"),
        trusted_shadow=PINS["25"],
    )
    old = read(paper.prepare(args), PINS["26"])
    study.require(
        old == load("26")
        and old["registered_pairs"] == shadow["orders"] == shadow["measurements"] == 0
        and set(study.EXCLUDED) == set(GENERATIONS),
        "ARCHIVE",
    )
    inventory = [
        generation(signals.raw(base / "inputs" / run / "generation.json"), run)
        for run in study.EXCLUDED
    ]
    return sealed(
        dict(
            schema=study.VERSION,
            scope="HISTORICAL_INVENTORY_ONLY",
            inputs=PINS,
            implementation=study.implementation(),
            drafts=drafts,
            unresolved=static["unresolved"],
            inventory=inventory,
            shadow=shadow["sessions"],
            paper=old["sessions"],
            registered_measurements=0,
            registered_pairs=0,
            started=0,
            next="WAIT_FOR_SEPARATE_DEVELOPMENT_ORDER",
            independent_improvement=None,
            **study.LIMITS,
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--verify", type=Path)
    args = parser.parse_args()
    report = prepare(args.archive.resolve(strict=True))
    if args.verify:
        read(json.loads(args.verify.read_bytes()), report["sha256"])
        print(json.dumps(dict(verified=report["sha256"])))
    else:
        print(json.dumps(report, sort_keys=True, allow_nan=False, separators=(",", ":")))
