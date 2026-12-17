"""I17. Replay existing identities and report source drift. Read only, JSON stdout."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess

from scripts.ops import prepare_double_play_preregistration_v1 as registration
from src.experiments import double_play_memory_report_v1 as memory
from src.experiments import double_play_preregistration_v1 as plan

I07_SHA256 = "941c990b7702aee8b8c831ac964c89746f06ac38fba96d570125f71099eb10ec"


def _drafts(archive, current):
    (path,) = archive.glob("I07-*.json")
    plan.require(path.is_file() and not path.is_symlink(), "I07_PATH")
    raw = path.read_bytes()
    plan.require(sha256(raw).hexdigest() == I07_SHA256, "I07_BYTES")
    packet = json.loads(raw)
    body = plan.read(packet, packet["sha256"])
    drafts = body["drafts"]
    previous = drafts[plan.REOPEN]["body"]["source"]
    plan.require(set(drafts) == set(plan.QUESTIONS), "QUESTIONS")
    for question, draft in drafts.items():
        plan.require(draft == plan.draft(question, previous), "DRAFT_REPLAY")
    sources = previous["components"]
    plan.require(sources.keys() == current["components"].keys(), "GROUPS")
    files = {}
    for group, members in sources.items():
        now = current["components"][group]
        plan.require(members.keys() == now.keys(), "FILES")
        for name, old in members.items():
            if name not in files:
                blob = subprocess.check_output(
                    ["git", "show", previous["revision"] + ":" + name], cwd=registration.ROOT
                )
                files[name] = dict(original=sha256(blob).hexdigest(), current=now[name], groups=[])
            row = files[name]
            plan.require(row["original"] == old and row["current"] == now[name], "FILE_BINDING")
            row["groups"].append(group)
    return body["history"], dict(
        revision=previous["revision"],
        environment=previous["environment"],
        files=files,
        changed=sorted(k for k, v in files.items() if v["original"] != v["current"]),
        drafts={q: d["sha256"] for q, d in drafts.items()},
    )


def _records(archive):
    path = registration._find(archive, "11")
    raw = path.read_bytes()
    plan.require(sha256(raw).hexdigest() == registration.ORIGINAL, "PLAN11_BYTES")
    sealed = json.loads(raw)
    # This SL02 consumer rebuilds each identity from the original parameters,
    # split, bindings and dataset. Do not write to the experiment store.
    records = memory.planned_records(
        sealed, dict(kind="STORE_RELATIVE", ref=path.name, digest=registration.ORIGINAL)
    )
    return {
        eid: dict(
            session=item["session"],
            role=item["role"],
            identity=item["record"]["experiment_identity"],
            status=item["status"],
        )
        for eid, item in records.items()
    }


def verify(archive):
    current = registration.source()
    prior, report = _drafts(archive, current)
    rebuilt = registration.historical(archive)

    # Present-day drift is a measurement, never an input to an old experiment.
    def evidence(row):
        return {k: v for k, v in row.items() if k != "current_source_drift"}

    plan.require(plan.digest(evidence(prior)) == plan.digest(evidence(rebuilt)), "HISTORY")
    records = _records(archive)
    plan.require(current == registration.source(), "CHANGED")
    return plan.sealed(
        dict(
            history=rebuilt,
            identities=records,
            preregistration=report,
            revision=current["revision"],
            environment=current["environment"],
            status="LOCAL_IDENTITY_REPLAY",
            second_environment_verified=False,
            independent_test_allowed=False,
            training_allowed=False,
            authority="NONE",
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    print(json.dumps(verify(parser.parse_args().archive), sort_keys=True, allow_nan=False))
