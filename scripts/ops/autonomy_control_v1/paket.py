"""Build a version-specific candidate beside the old package. Never grant or launch."""

import hashlib
import json
import os
from pathlib import Path
import plistlib
import runpy
import sys
import tempfile


def paper_adapter(source, check):
    """Upgrade only the known post-publication gate of the private, pinned adapter."""
    old = b'receiver.github("branches/main")["commit"]["sha"] == REV'
    new = b"receiver.dispatch_source(journal, run, REV)"
    check(source.count(old) + source.count(new) == 1, "PAPER_ADAPTER_GATE")
    return source.replace(old, new)


def study_wait_adapter(source, check):
    """Change only the known idle wait of a newly built Paper receiver."""
    before = b"            time.sleep(60)\n"
    after = b"            receiver.study_wait(journal, REV, inputs)\n"
    check(
        source.count(before) + source.count(after) == 1
        and source.count(b"receiver.poll(journal, REV, workers=inputs)") == 1,
        "PAPER_ADAPTER_WAIT",
    )
    return source.replace(before, after)


def build(source, target, root, module, *, paper_only=False, development=False, collection=False):
    data = module["payload"](source)
    sha = module["sha"]
    check = module["check"]
    command = module["command"]
    check(
        target.parent.resolve() == source.parent == target.parent and not os.path.lexists(target),
        "TARGET",
    )
    revision = command("git", "rev-parse", "HEAD", cwd=root)
    check(revision == module["head"]() and root.resolve() == root, "MAIN")
    old = json.loads(data["active-slots.json"])["revision"]
    module["validate"](source, old, module["fingerprint"](data))
    before = module["fingerprint"]({name: data[name] for name in module["files"]()})
    for key in ("active-slots.json", "testnet-v2.json", "receiver_host.py", "lieferkontrolle.py"):
        check(data[key].count(old.encode()) == 1, "REVISION_COUNT")
        data[key] = data[key].replace(old.encode(), revision.encode())
    check(not development or paper_only, "DEVELOPMENT_PAPER_ONLY")
    check(not collection or (paper_only and not development), "COLLECTION_SCOPE")
    if paper_only:
        from scripts.ops.scheduled_test_slots_v1.journal import assignments

        data["receiver_host.py"] = study_wait_adapter(
            paper_adapter(data["receiver_host.py"], check), check
        )
        if development or collection:
            data["receiver_host.py"] = (
                data["receiver_host.py"]
                .replace(
                    b"return receiver.poll(journal, REV, workers=inputs)",
                    b"from scripts.ops.autonomy_control_v1 import entwicklungsbetrieb\n    return entwicklungsbetrieb.poll(journal, REV, inputs)",
                )
                .replace(b"receiver.study_wait(journal, REV, inputs)", b"time.sleep(60)")
            )
            if collection:
                data["receiver_host.py"] = data["receiver_host.py"].replace(
                    b"entwicklungsbetrieb", b"erhebung"
                )
                data["receiver_host.py"] = data["receiver_host.py"].replace(
                    b"class ScheduledInputs:",
                    b"class ScheduledInputs:\n    preview = staticmethod(prepare_inputs)",
                )
                check(
                    data["receiver_host.py"].count(b"erhebung.poll(") == 1
                    and data["receiver_host.py"].count(b"preview = staticmethod(prepare_inputs)")
                    == 1,
                    "COLLECTION_ADAPTER",
                )
            compile(data["receiver_host.py"], "receiver_host.py", "exec")
        data["active-slots.json"] = json.dumps(
            dict(
                revision=revision,
                assignments=assignments(
                    [2] if collection else [1, 2] if development else [1, 2, 4, 5]
                ),
            ),
            sort_keys=True,
        ).encode()
    # Ship the monitor from the same checkout as the verified release.
    monitor = root / "scripts/ops/autonomy_control_v1/lieferkontrolle.py"
    check(monitor.resolve() == monitor and monitor.is_file(), "MONITOR_SOURCE")
    source_bytes = monitor.read_bytes()
    check(source_bytes.count(b"__RELEASE_REVISION__") == 1, "MONITOR_REVISION")
    data["lieferkontrolle.py"] = source_bytes.replace(b"__RELEASE_REVISION__", revision.encode())
    template = json.loads(data["testnet-v2.json"])
    policy = root / "docs/ops/specs/BOUNDED_MULTISLOT_TEST_ENTRY_BUDGET_V11.json"
    check(
        policy.resolve() == policy
        and sha(policy.read_bytes()) == template["entry_budget_policy_sha256"],
        "BUDGET_CHANGED",
    )
    template["entry_budget_policy_path"] = str(policy)
    data["testnet-v2.json"] = json.dumps(template, sort_keys=True, indent=2).encode()
    for label in module["labels"]:
        key = label + ".plist"
        if label == module["labels"][3]:
            if paper_only:
                data[key] = module["disabled_demo"]()
                continue
            check(data[key] != module["disabled_demo"](), "PAPER_ONLY_PREDECESSOR")
        spec = plistlib.loads(data[key])
        args = spec["ProgramArguments"]
        spec["WorkingDirectory"] = str(root)
        args[0] = str(root / "scripts/pt")
        if label == module["labels"][0]:
            args[5] = sha(data["receiver_host.py"])
            env = spec.setdefault("EnvironmentVariables", {})
            if collection:
                env["PEAK_TRADE_COLLECTION_ONLY"] = "1"
            else:
                env.pop("PEAK_TRADE_COLLECTION_ONLY", None)
            if development:
                env["PEAK_TRADE_DEVELOPMENT_ONLY"] = "1"
            else:
                env.pop("PEAK_TRADE_DEVELOPMENT_ONLY", None)
            if paper_only:
                env["PEAK_TRADE_PAPER_ONLY"] = "1"
            else:
                env.pop("PEAK_TRADE_PAPER_ONLY", None)
        elif label == module["labels"][-1]:
            args[2] = str(target / "lieferkontrolle.py")
            for k in ("StandardOutPath", "StandardErrorPath"):
                spec[k] = str(target / Path(spec[k]).name)
        else:
            args[5] = revision
            if label == module["labels"][3]:
                args[7] = str(target / "testnet-v2.json")
        data[key] = plistlib.dumps(spec)
    with tempfile.TemporaryDirectory(dir=target.parent) as temp:
        for name, value in data.items():
            module["save"](Path(temp) / name, value)
        os.rename(temp, target)
    fingerprint = module["fingerprint"](data)
    module["validate"](target, revision, fingerprint)
    check(revision == module["head"](), "MAIN_CHANGED")
    return dict(
        revision=revision,
        path=str(target),
        digest=fingerprint,
        predecessor=before,
        **{"from": before},
        paper_only=paper_only,
        authority="NONE",
    )


if __name__ == "__main__":
    os.umask(0o077)
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("paths", type=Path, nargs=3)
    parser.add_argument("--collection-only", action="store_true")
    parser.add_argument("--development-only", action="store_true")
    parser.add_argument("--paper-only", action="store_true")
    args = parser.parse_args()
    source, target, root = args.paths
    print(
        json.dumps(
            build(
                source,
                target,
                root,
                runpy.run_path(str(Path(__file__).with_name("steuerung.py"))),
                paper_only=args.paper_only or args.development_only or args.collection_only,
                collection=args.collection_only,
                development=args.development_only,
            ),
            indent=2,
        )
    )
