"""I16. Read the pinned Git objects without importing or starting the inspected system."""

from __future__ import annotations

import ast
import csv
import hashlib
import json
import re
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BASE = "73f133cf809dd308dc506da0cc5b2f6448677dcb"
REGISTER = ROOT / "docs/ops/specs/LEARNING_INVENTORY_I16_V1.tsv"
LEGACY = ("src/meta/learning_loop/", "src/governance/promotion_loop/")
LABELS = {"KEEP_AND_HARDEN", "REUSE_AS_RESEARCH_ONLY", "DEPRECATE_REMOVE_LATER", "UNKNOWN"}
REFERENCES = re.compile(
    rb"learning_loop|promotion_loop|learning_snippets|learning_manifests|learning\.override"
    rb"|live_overrides|learning_apply_cycle|promotion_proposal_cycle|config_patch_manifest"
    rb"|lineage_refs|lineage_manifests|promotion_audit|live_promotion|config/auto/"
    rb"|bounded_live\.toml|PEAK_TRADE_CONFIG_PATH|emit_learning_snippet|normalize_patches"
    rb"|topn_promotion|top_candidates\.toml|auto_apply|learning_surfaces\.toml|apply_proposals_to_live_overrides",
    re.I,
)
IO = {
    "open",
    "fdopen",
    "write",
    "writelines",
    "write_text",
    "write_bytes",
    "touch",
    "rename",
    "replace",
    "link",
    "symlink",
    "unlink",
    "remove",
    "rmtree",
    "renameat2",
    "mkdir",
    "makedirs",
    "dump",
    "to_csv",
    "to_json",
    "execute",
    "commit",
    "fsync",
}
DYNAMIC = {"__import__", "import_module", "getattr", "exec", "eval", "run_module", "run_path"}


def git(*args, data=None):
    return subprocess.check_output(["git", "--no-replace-objects", *args], cwd=ROOT, input=data)


def tree():
    result = {}
    for entry in git("ls-tree", "-r", "-z", BASE).split(b"\0"):
        if entry:
            info, path = entry.decode().split("\t", 1)
            mode, kind, oid = info.split()
            if kind != "blob" or mode not in {"100644", "100755"}:
                raise ValueError(f"Unreviewed object: {path}")
            result[path] = oid
    return result


def sources(files):
    paths = list(files)
    for start in range(0, len(paths), 256):
        batch = paths[start : start + 256]
        raw = git("cat-file", "--batch", data="".join(files[p] + "\n" for p in batch).encode())
        offset = 0
        for path in batch:
            end = raw.index(b"\n", offset)
            oid, kind, size = raw[offset:end].split()
            offset = end + 1 + int(size)
            if oid.decode() != files[path] or kind != b"blob" or raw[offset : offset + 1] != b"\n":
                raise ValueError(path)
            yield path, raw[end + 1 : offset]
            offset += 1
        if offset != len(raw):
            raise ValueError("Trailing bytes")


def register(files):
    if (
        hashlib.sha256(REGISTER.read_bytes()).hexdigest()
        != "2de39478243857e3ffb5df9eed2dd43bc21b0d853f192969c7f9291a26340969"
    ):
        raise ValueError("Unreviewed register")
    rows = {}
    with REGISTER.open(encoding="utf-8", newline="") as stream:
        for row in csv.DictReader(stream, delimiter="\t"):
            path = row.pop("path")
            if (
                path in rows
                or row["decision"] not in LABELS
                or not row["reason"]
                or row["blob"] != files.get(path)
                or None in row
            ):
                raise ValueError(f"Invalid or changed review: {path}")
            rows[path] = row
    missing = [
        p
        for p in files
        if p.startswith(
            (
                *LEGACY,
                "src/learning/",
                "src/experiments/",
                "src/meta/",
                "config/auto/",
                "config/live_overrides/",
            )
        )
        and p not in rows
    ]
    if missing:
        raise ValueError(f"Missing decisions: {missing}")
    return rows


def module(path):
    return path[:-3].replace("/", ".").removesuffix(".__init__")


def dotted(node):
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        base = dotted(node.value)
        return base + "." + node.attr if base else None
    return None


class Index(ast.NodeVisitor):
    """Candidates only. Retain all alias bindings, including conflicting local imports."""

    def __init__(self, path):
        self.name = module(path)
        self.package = self.name if path.endswith("/__init__.py") else self.name.rpartition(".")[0]
        self.scope = []
        self.aliases = defaultdict(set)
        self.imports = []
        self.calls = []
        self.defs = {}
        self.io = []
        self.dynamic = []
        self.cli = []
        self.moves = []

    def bind(self, node, key, target):
        self.aliases[key].add(target)
        self.imports.append((node.lineno, key, target))
        if key == "*":
            self.dynamic.append((node.lineno, "star", target))

    def visit_Assign(self, node):
        if isinstance(node.value, ast.Attribute) or isinstance(node.value, ast.Name):
            source = dotted(node.value)
            if source:
                key, _, tail = source.partition(".")
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        for option in tuple(self.aliases.get(key, ())):
                            self.aliases[target.id].add(option + ("." + tail if tail else ""))
        self.generic_visit(node)

    def visit_Import(self, node):
        for item in node.names:
            key = item.asname or item.name.split(".")[0]
            self.bind(node, key, item.name)
            if not item.asname:
                self.aliases[key].remove(item.name)
                self.aliases[key].add(key)

    def visit_ImportFrom(self, node):
        base = node.module or ""
        if node.level:
            prefix = self.package.split(".")
            base = ".".join(prefix[: len(prefix) + 1 - node.level] + ([base] if base else []))
        for item in node.names:
            self.bind(node, item.asname or item.name, base + "." + item.name)

    def visit_FunctionDef(self, node):
        self.scope.append(node.name)
        name = ".".join(self.scope)
        self.defs.setdefault(name, []).append((node.lineno, node.end_lineno))
        self.generic_visit(node)
        self.scope.pop()

    visit_AsyncFunctionDef = visit_ClassDef = visit_FunctionDef

    def visit_Call(self, node):
        name = dotted(node.func)
        leaf = name.split(".")[-1] if name else getattr(node.func, "attr", "")
        at = (".".join(self.scope) or "<module>", node.lineno)
        if name:
            self.calls.append((*at, name))
        if name == "staging.replace" and node.args:
            self.moves.append((*at, ast.unparse(node.args[0])))
        if leaf in IO or leaf.startswith(("publish_", "write_", "stage_", "persist_", "save_")):
            self.io.append((*at, leaf, dotted(node.args[0]) if node.args else None))
        if leaf in DYNAMIC:
            self.dynamic.append((*at, leaf))
            if leaf in ("import_module", "__import__") and node.args:
                arg = node.args[0]
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                    self.imports.append((node.lineno, "<dynamic>", arg.value))
        if leaf == "add_argument":
            self.cli.extend(
                (node.lineno, a.value)
                for a in node.args
                if isinstance(a, ast.Constant) and isinstance(a.value, str)
            )
        self.generic_visit(node)


def resolve(target, modules, aliases, seen=frozenset()):
    """Follow re-exports, including relative ones, without executing __init__."""
    if target in seen:
        return set()
    if target in modules:
        return {(modules[target], "")}
    prefix = target
    while "." in prefix:
        prefix, _, _ = prefix.rpartition(".")
        if prefix in modules:
            symbol = target[len(prefix) + 1 :]
            key, _, tail = symbol.partition(".")
            options = aliases.get(prefix, {}).get(key, ())
            result = set()
            for option in options:
                result.update(
                    resolve(
                        option + ("." + tail if tail else ""), modules, aliases, seen | {target}
                    )
                )
            return result or {(modules[prefix], symbol)}
    return set()


def calls(index, modules, aliases):
    for scope, line, name in index.calls:
        key, _, tail = name.partition(".")
        candidates = set(index.aliases.get(key, ()))
        if key in index.defs:
            candidates.add(index.name + "." + key)
        for option in sorted(candidates):
            for path, symbol in sorted(
                resolve(option + ("." + tail if tail else ""), modules, aliases)
            ):
                yield path, symbol, scope, line


def domain(path):
    for prefix, group in (
        ("src/learning/deterministic_decision_outcome_v0/", "DDO"),
        ("src/learning/market_intelligence_forecast_calibration_offline_stack_v1/", "MI"),
        ("src/learning/mutation_critical_control_state_storage_v1/", "STATE"),
        ("src/learning/", "LEARNING"),
        ("src/meta/", "META"),
        ("src/governance/", "GOVERNANCE"),
        ("src/experiments/", "EXPERIMENTS"),
        ("src/research/", "RESEARCH"),
        ("src/evaluation/", "EVALUATION"),
        ("src/sweeps/", "SWEEPS"),
        ("src/backtest/", "BACKTEST"),
    ):
        if path.startswith(prefix):
            return group
    if path.startswith(("scripts/", "src/")) and re.search(
        "learn|optim|ddo_|forecast|promotion|comparison|research|calibrat|paper_clock|rejection|meta_|gvef|lineage",
        path,
    ):
        return "INTERFACE"
    return None


def inspect_sources(files, reviews):
    modules = {module(p): p for p in files if p.endswith(".py")}
    if len(modules) != sum(p.endswith(".py") for p in files):
        raise ValueError("Ambiguous modules")
    indexes, references = {}, {}
    for path, data in sources(files):
        if REFERENCES.search(data):
            hits = defaultdict(list)
            for line, text in enumerate(data.splitlines(), 1):
                for match in REFERENCES.finditer(text):
                    hits[match.group().decode().lower()].append(line)
            references[path] = dict(hits)
        if path.endswith(".py"):
            index = Index(path)
            index.visit(ast.parse(data, filename=path))
            indexes[path] = index

    aliases = {i.name: i.aliases for i in indexes.values()}
    imports, consumers, internal = defaultdict(list), defaultdict(list), defaultdict(list)
    linked = set()
    for path, index in indexes.items():
        for line, key, name in index.imports:
            for dest, symbol in sorted(resolve(name, modules, aliases)):
                imports[dest].append((path, line, symbol))
                if dest in reviews:
                    linked.add(path)
        for dest, symbol, scope, line in calls(index, modules, aliases):
            if path == dest:
                internal[path].append((scope, line, symbol))
            else:
                consumers[dest].append((path, scope, line, symbol))
                if dest in reviews:
                    linked.add(path)

    components = {}
    for path, index in indexes.items():
        if not (domain(path) or path in reviews or path in references or path in linked):
            continue
        components[path] = dict(
            blob=files[path],
            group=domain(path),
            definitions=index.defs,
            imports=index.imports,
            imported_by=imports[path],
            calls_within=internal[path],
            called_by=consumers[path],
            io_candidates=index.io,
            dynamic=index.dynamic,
            cli=index.cli,
            staging_replace=index.moves,
        )
    return dict(
        python=len(indexes),
        components=components,
        references=references,
        unreviewed_references={p: files[p] for p in references if p not in reviews},
    )


def writer_checks(components):
    # The call and the final move must be in the same function. The validator
    # itself is inspected separately. Neither condition proves branch coverage.
    guard = LEGACY[0] + "learning_output_v1.py"
    reserved = {
        path: line
        for path, fn, line, name in components[guard]["called_by"]
        if fn == "_validate_output_target" and name == "reject_reserved_learning_target"
    }
    rows = {}
    for path, index in components.items():
        if not path.startswith(LEGACY) or not index["staging_replace"]:
            continue
        ((fn, move, destination),) = index["staging_replace"]
        checks = [
            line
            for owner, line, symbol in index["calls_within"]
            if owner == fn and symbol == "_validate_output_target" and line < move
        ]
        rows[path] = dict(
            publisher=fn,
            move=move,
            destination=destination,
            checks=checks,
            reserved_call=reserved.get(path),
        )
    return rows


def inventory():
    files = tree()
    reviews = register(files)
    report = inspect_sources(files, reviews)
    report.update(
        writers=writer_checks(report["components"]),
        base=BASE,
        register_sha256=hashlib.sha256(REGISTER.read_bytes()).hexdigest(),
        tracked=len(files),
        reviewed=reviews,
        auto=[p for p in files if p.startswith("config/auto/")],
        authority="NONE",
        runtime_effect="UNPROVEN",
        second_review=None,
    )
    return report


def main():
    report = inventory()
    body = json.dumps(report, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    if sys.argv[1:] == ["--json"]:
        sys.stdout.buffer.write(body + b"\n")
    elif not sys.argv[1:]:
        print(
            json.dumps(
                dict(
                    base=BASE,
                    python=report["python"],
                    reviewed=len(report["reviewed"]),
                    components=len(report["components"]),
                    sha256=hashlib.sha256(body + b"\n").hexdigest(),
                )
            )
        )
    else:
        raise SystemExit("usage: [--json]")


if __name__ == "__main__":
    main()
