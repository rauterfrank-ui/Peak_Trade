"""Reproduce the scoped final audit from pinned local evidence, without dispatch."""

from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
import gzip
import json
import re
import sys
import subprocess
from scripts.ops import prepare_double_play_feedback_v1 as feedback
from scripts.ops import prepare_double_play_decision_cycle_v1 as cycle
from scripts.ops import prepare_double_play_portfolio_effect_v1 as portfolio
from src.experiments.double_play_final_audit_v1 import audit
from src.experiments.double_play_regime_v1 import digest, sealed, require

BASE = "57c47f7424c7340467d5a3b4ef18246cd72b544c"
ORIGIN = "cdafbedd4787062477a32bbb2a971d443872d88b"
ROOT = "992b4005aaac658f85a6a748aaf77a70a81608611f954c332e577dfbf89e6191"


def sources(a, s, b):
    files = {
        p.name: p
        for p in a.glob("Schritt-*.json*")
        if p.name.split("-")[1] in {f"{i:02}" for i in range(6, 39)} | {"31a", "31b"}
    }
    files.update(
        {
            p.name: p
            for p in (
                s / "Stufenplan.md",
                s / "Schritte-00-01-Schreibwege.md",
                s / "Register.md",
                s / "Pruefbericht.md",
                b,
            )
        }
    )
    return files, {k: sha256(p.read_bytes()).hexdigest() for k, p in files.items()}


def recover(files):
    docs = {}
    paths = {}
    pins = {}
    for name, p in sorted(files.items()):
        if not name.startswith("Schritt-"):
            continue
        n = name.split("-")[1]
        record = json.loads(
            gzip.decompress(p.read_bytes()) if p.suffix == ".gz" else p.read_bytes()
        )
        if "body" in record:
            require(digest(record["body"]) == record["sha256"], "DIGEST")
            pins[n] = record["sha256"]
            record = record["body"]
            require(
                record.get("authority", "NONE") == "NONE"
                and record.get("productive_apply_authorized", False) is False,
                "RIGHTS",
            )
        if n in ("15", "16", "29") and (
            "spec" in record and "issued_ns" in record or "runs" in record
        ):
            continue
        require(n not in docs, "DUPLICATE")
        docs[n] = record
        paths[n] = p
    keys = "step06 step07 step08 step09 plan memory comparison forecast paths review gaps regime portfolio feedback meta lock shadow paper".split()
    kw = dict(
        zip(
            keys,
            [paths[n] for n in "06 07 08 09 11 12 13 14 15 17 18 19 20 21 23 24 25 26".split()],
            strict=True,
        )
    )
    args = SimpleNamespace(
        **kw,
        trusted_paper=pins["26"],
        trusted_meta=pins["23"],
        trusted_gaps=pins["18"],
        trusted_regime=pins["19"],
        trusted_portfolio=pins["20"],
        trusted_feedback=pins["21"],
        verify=paths["21"],
    )
    require(feedback.prepare(args)["status"] == "FEEDBACK_VERIFIED", "FEEDBACK")
    require(cycle.prepare(args) == sealed(docs["27"]), "CYCLE")
    require(portfolio.prepare(paths["38"].parent, 1797474978) == sealed(docs["38"]), "PORTFOLIO")
    return docs


def values(register, blueprint):
    rows = []
    for line in register:
        head = re.match(r"#### B (\d+) · \[(.*?)\]", line)
        if head:
            n, path = head.groups()
            require(f"`{path}`" in blueprint[int(n) - 1], "FILE")

            def lines(revision):
                return subprocess.check_output(
                    ["git", "show", revision + ":" + path], text=True
                ).splitlines()

            original, current = lines(ORIGIN), lines(BASE)
        hit = re.fullmatch(r"\| (\d+) → (\d+) \| `([^`]+)` \| `([^`]+)` \|", line)
        if hit:
            start, actual, value, snippet = hit.groups()
            text = original[int(actual) - 1].strip()
            require(text == snippet.replace("\\|", "|"), "SNIPPET_" + path + "_" + actual)
            rows.append(
                dict(
                    path=path,
                    requested=int(start),
                    line=int(actual),
                    value=value,
                    source=text,
                    same_line=current[int(actual) - 1].strip() == text
                    if len(current) >= int(actual)
                    else False,
                    occurrences=[i for i, l in enumerate(current, 1) if l.strip() == text],
                    runtime_use="UNPROVEN_BY_TEXT",
                )
            )
    require(len(rows) == 204 and len({r["path"] for r in rows}) == 66, "VALUES")
    return rows


def prepare(a, s, b):
    files, h = sources(a, s, b)
    require(digest(h) == ROOT, "SOURCE")
    register = (s / "Register.md").read_text().splitlines()
    blueprint = b.read_text().splitlines()
    inventory = values(register, blueprint)
    docs = recover(files)
    result = audit(docs, register, blueprint)
    require(sources(a, s, b)[1] == h, "READBACK")
    return sealed(
        dict(
            schema="double_play_final_audit.v1",
            revision=BASE,
            original=ORIGIN,
            archive="0bd684e8dcdbf98837c08b5b3d0a36b32c643116",
            sources=h,
            values=inventory,
            authority="NONE",
            training_allowed=False,
            productive_apply_authorized=False,
            **result,
        )
    )


if __name__ == "__main__":
    print(
        json.dumps(
            prepare(*map(Path, sys.argv[1:])),
            sort_keys=True,
            allow_nan=False,
            separators=(",", ":"),
        )
    )
