"""Read the independent GitHub originals and prepare a dormant offline research intake."""

from datetime import datetime, timezone
from pathlib import Path
import json
import re
import subprocess

from scripts.ops import offline_schedule_providers_v1 as providers

inputs, duty, q, check, s = (
    providers.inputs,
    providers.duty,
    providers.q,
    providers.check,
    providers.s,
)
VERSION = "s4.schedule.evidence.v1"
REPOSITORY = "rauterfrank-ui/Peak_Trade"
WORKFLOW = "learning-owner-go.yml"


def _github(path):
    """Fixed public GitHub host, authenticated read only. Never return CLI diagnostics or tokens."""
    result = subprocess.run(
        [
            "gh",
            "api",
            "--hostname",
            "github.com",
            "--method",
            "GET",
            "repos/" + REPOSITORY + "/" + path,
        ],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        timeout=30,
        check=True,
    )
    return json.loads(result.stdout)


def _time(value):
    return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")


def _owner_run(runs, pr, head):
    """Allow one superseded run only if it never produced a job or a decision."""
    rows = runs["workflow_runs"]
    check(
        s.stamp(runs["total_count"]) and runs["total_count"] == len(rows) in (1, 2),
        "EVIDENCE_RUN",
    )
    for row in rows:
        check(
            s.stamp(row["id"])
            and row["head_sha"] == head
            and row["head_branch"] == pr["head"]["ref"]
            and row["event"] == "pull_request"
            and row["path"] == ".github/workflows/" + WORKFLOW
            and row["repository"]["full_name"] == row["head_repository"]["full_name"] == REPOSITORY
            and row["status"] == "completed"
            and _time(pr["created_at"])
            <= _time(row["created_at"])
            <= _time(row["updated_at"])
            <= _time(pr["merged_at"]),
            "EVIDENCE_WORKFLOW",
        )
    if len(rows) == 1:
        check(rows[0]["conclusion"] == "success", "EVIDENCE_WORKFLOW")
        return rows[0]

    old, run = sorted(rows, key=lambda row: _time(row["created_at"]))
    check(
        old["conclusion"] == "cancelled"
        and run["conclusion"] == "success"
        and old["id"] != run["id"]
        and all(
            s.stamp(row.get(field))
            for row in rows
            for field in ("run_attempt", "run_number", "workflow_id")
        )
        and old["workflow_id"] == run["workflow_id"]
        and old["run_attempt"] == run["run_attempt"] == 1
        and old["run_number"] < run["run_number"]
        and _time(old["created_at"])
        < _time(run["created_at"])
        <= _time(old["updated_at"])
        <= _time(run["updated_at"]),
        "EVIDENCE_RUN",
    )
    prior = f"actions/runs/{old['id']}"
    jobs = _github(prior + "/jobs?per_page=100&filter=all")
    check(
        isinstance(jobs, dict)
        and type(jobs.get("total_count")) is int
        and jobs["total_count"] == 0
        and jobs.get("jobs") == []
        and _github(prior + "/approvals") == [],
        "EVIDENCE_RUN",
    )
    return run


def _owner(merge, base, head):
    pulls = _github(f"commits/{merge}/pulls?per_page=100")
    matches = [p for p in pulls if p["merge_commit_sha"] == merge]
    check(len(pulls) < 100 and len(matches) == 1, "EVIDENCE_MERGE")
    pr = matches[0]
    check(
        s.stamp(pr["number"])
        and pr["state"] == "closed"
        and pr["merged_at"]
        and pr["base"]["sha"] == base
        and pr["base"]["ref"] == "main"
        and pr["head"]["sha"] == head
        and all(pr[k]["repo"]["full_name"] == REPOSITORY for k in ("head", "base")),
        "EVIDENCE_PR",
    )
    runs = _github(
        f"actions/workflows/{WORKFLOW}/runs?head_sha={head}&event=pull_request&per_page=100"
    )
    run = _owner_run(runs, pr, head)
    rid = run["id"]
    merged = _time(pr["merged_at"])
    jobs = _github(f"actions/runs/{rid}/jobs?per_page=100&filter=latest")
    rows = jobs["jobs"]
    required = {"Owner-Go für " + head, "Live and Learning owner scope", "scope"}
    check(
        jobs["total_count"] == len(rows) == len(required)
        and {j["name"] for j in rows} == required
        and s.stamp(run["run_attempt"])
        and all(
            j["run_id"] == rid
            and j["run_attempt"] == run["run_attempt"]
            and j["head_sha"] == head
            and j["status"] == "completed"
            and j["conclusion"] == "success"
            and _time(run["created_at"])
            <= _time(j["started_at"])
            <= _time(j["completed_at"])
            <= merged
            for j in rows
        ),
        "EVIDENCE_JOB",
    )
    approvals = _github(f"actions/runs/{rid}/approvals")
    check(len(approvals) == 1, "EVIDENCE_APPROVAL")
    row = approvals[0]
    decision = dict(
        head=head,
        reviewer=row["user"]["login"],
        state=row["state"],
        environments=[env["name"] for env in row["environments"]],
    )
    check(
        decision["reviewer"] == "rauterfrank-ui"
        and decision["state"] == "approved"
        and decision["environments"] == ["learning-owner-go"],
        "EVIDENCE_OWNER",
    )
    return dict(
        pull_request=pr["number"],
        merge=merge,
        base=base,
        head=head,
        merged_at=pr["merged_at"],
        run=rid,
        attempt=run["run_attempt"],
        jobs={j["name"]: j["id"] for j in rows},
        approval=decision,
    )


def _current(revision):
    ref = _github("git/ref/heads/main")
    check(
        ref["ref"] == "refs/heads/main"
        and ref["object"]["type"] == "commit"
        and ref["object"]["sha"] == revision,
        "EVIDENCE_MAIN",
    )


def observe():
    """Only the required revision for future signal, reader and copy. No observed run or activation."""
    duty.h.attribution._offline()
    root = q.ready.watch.intake.host.REPO

    def git(*args):
        return q.boundary._git(root, *args).decode().strip()

    revision = git("rev-parse", "HEAD")
    check(
        re.fullmatch("[0-9a-f]{40}", revision)
        and revision == git("rev-parse", "refs/remotes/origin/main"),
        "EVIDENCE_CHECKOUT",
    )
    _current(revision)
    target, head = git("show", "-s", "--format=%P", revision).split()
    before, evidence = git("show", "-s", "--format=%P", target).split()
    receipt = json.loads(git("show", target + ":" + q.boundary.TRANSITION))
    check(
        git("show", "-s", "--format=%P", head).split()
        == [receipt["candidate_source_commit"], target]
        and not git("diff", "--name-only", before, revision, "--", ".github/workflows/" + WORKFLOW),
        "EVIDENCE_PARENTS",
    )
    proof = _owner(target, before, evidence)
    source = _owner(revision, target, head)
    check(
        source["pull_request"] == receipt["pull_request"]
        and source["pull_request"] != proof["pull_request"]
        and proof["run"] != source["run"]
        and _time(proof["merged_at"]) <= _time(source["merged_at"]),
        "EVIDENCE_CHAIN",
    )
    release = dict(
        main=revision,
        signal=revision,
        reader=revision,
        copy=revision,
        target=target,
        head=head,
        receipt=s.dg(receipt),
        pull_request=source["pull_request"],
        approvals=[proof["approval"], source["approval"]],
        authority="NONE",
    )
    q._release(revision, release)
    _current(revision)
    return s.sealed(
        dict(
            schema=VERSION,
            status="SOURCE_ONLY",
            authority="NONE",
            release=release,
            evidence=proof,
            source=source,
        )
    )


def custody(*, trusted, origin, veto, progress=None, resume=False, packet=None):
    """Reopen only a separately pinned pair. No initialization or recovery on absence."""
    duty.h.attribution._offline()

    def guard():
        check(veto() is False, "EVIDENCE_VETO")

    guard()
    if trusted is None:
        check(origin is None, "EVIDENCE_UNTRUSTED")
        return inputs._pending("AWAITING_CUSTODY", ["independent_origin"])
    check(s.pin(trusted) and origin is not None, "EVIDENCE_ORIGIN")
    policy = s.read(origin, trusted)
    check(
        policy["schema"] == inputs.api.custody.VERSION and policy["authority"] == "NONE",
        "EVIDENCE_CUSTODY",
    )
    if progress is None:
        return inputs._pending("AWAITING_CUSTODY", ["independent_progress"])
    check(type(progress) is inputs.api.custody.proof.Progress, "PROGRESS_REQUIRED")
    archive = inputs.api.custody.Archive(
        Path(policy["root"][0]),
        Path(policy["witness"][0]),
        policy["cycle"],
        trusted,
        guard,
        progress,
    )
    check(type(resume) is bool and (resume or packet is None), "PROGRESS_RECOVERY")
    if resume:
        archive.resume(packet=packet)
    archive.verify()
    guard()
    return archive


def supply(archive, *, directory, originals, destination, signatures, current, veto, history=None):
    """One event. The independent register supplies the roster and four published object pins.

    current(cycle, generation) returns the independently published registration digest.
    It receives neither a proposed digest nor any GitHub approval from this caller.
    """
    duty.h.attribution._offline()
    check(
        type(archive) is inputs.api.custody.Archive
        and type(directory) is providers.auth.Directory
        and directory.cycle == archive.cycle
        and directory.public != archive.progress.public
        and s.stamp(directory.generation),
        "EVIDENCE_DIRECTORY",
    )

    def stop():
        return veto() is not False or directory.veto() is not False

    check(not stop(), "EVIDENCE_VETO")
    archive.verify()
    check(
        all(type(box) is inputs.Inbox for box in (originals, destination, signatures)),
        "EVIDENCE_INBOX",
    )
    folders = [originals.root, destination.root, signatures.root, archive.root, archive.witness]
    for i, folder in enumerate(folders):
        for other in folders[:i]:
            inputs.api.custody.files._separate(folder, other)
    saved = archive._load("commission/mandate")
    if saved is not None:
        # Use the signed index on restart, never an expired or substituted source registration.
        case = saved["body"]["case"]
        owner = providers.Suppliers(archive, originals, lambda _: None, destination, veto).poll(
            directory, signatures, history=history
        )
        index = destination(case["origin"])
        check(index is not None, "EVIDENCE_INDEX_LOST")
        address = s.read(index, case["origin"])["originals"]
        stored = destination(address)
        check(stored is not None, "EVIDENCE_CATALOGUE_LOST")
        prior = s.read(stored, address)
        if archive.progress.reservation is not None:
            # Reopen the exact registered raw receipts, even after input expiry.
            pin = prior["originals"]["capacity"]
            original = destination(pin)
            check(original is not None, "EVIDENCE_METER_LOST")
            source = s.read(original, pin)
            order, _ = owner._request()
            profile = order["plan"]["body"]["storage"]["body"]["profile"]
            saved_index = s.read(index, case["origin"])
            roster_pin = saved_index["sources"]["candidates"]
            roster_packet = destination(roster_pin)
            check(roster_packet is not None, "EVIDENCE_METER_LOST")
            roster = s.read(roster_packet, roster_pin)["value"]
            rebuilt = providers.capacity(source["value"], archive, roster, source["known_ns"], pin)
            pin = saved_index["sources"]["capacity"]
            derived = destination(pin)
            check(derived is not None, "EVIDENCE_METER_LOST")
            measured = s.read(derived, pin)["value"]["measurement"]
            check(
                s.dg(rebuilt) == s.dg(derived["body"]["value"])
                and s.dg(measured) == profile["basis"],
                "EVIDENCE_METER_BINDING",
            )
        proof = prior.pop("evidence")
        check(
            prior.pop("schema") == providers.VERSION and proof["directory"] == directory.public,
            "EVIDENCE_DIRECTORY",
        )
        release = prior.pop("release")
        check(
            s.dg(dict(prior, directory=directory.public)) == proof["registration"]
            and prior["revision"] == case["revision"]
            and release == proof["source"]["body"]["release"]
            and observe() == proof["source"]
            and not stop(),
            "EVIDENCE_REOPEN",
        )
        return owner
    check(archive.lookup("commission/request") is None, "MANDATE_MISSING")
    cycle, generation = archive.cycle, directory.generation
    reference = current(cycle, generation)
    check(not stop(), "EVIDENCE_VETO")
    if reference is None:
        return inputs._pending("AWAITING_ORIGINALS", ["registration"])
    check(s.pin(reference), "EVIDENCE_PIN")
    registered = originals(reference)
    if registered is None:
        return inputs._pending("AWAITING_ORIGINALS", ["registration"])
    row = s.read(registered, reference)
    check(
        set(row)
        == {
            "cycle",
            "generation",
            "revision",
            "custody",
            "roles",
            "keys",
            "known_ns",
            "until_ns",
            "authority",
            "originals",
            "directory",
        }
        and row["cycle"] == cycle
        and s.stamp(row["generation"])
        and row["generation"] == generation
        and row["authority"] == "NONE"
        and row["custody"] == archive.trusted
        and row["directory"] == directory.public
        and set(row["originals"]) == set(inputs.SOURCES)
        and all(s.pin(p) for p in row["originals"].values())
        and len(set(row["originals"].values())) == len(inputs.SOURCES)
        and s.stamp(row["known_ns"])
        and s.stamp(row["until_ns"])
        and row["known_ns"] <= duty.now() < row["until_ns"],
        "EVIDENCE_REGISTRATION",
    )
    del row["directory"]
    inputs.api._roles(row["roles"])
    directory.independent(row)
    observed = observe()
    source = s.read(observed, observed["sha256"])
    check(
        source["schema"] == VERSION
        and source["status"] == "SOURCE_ONLY"
        and source["authority"] == "NONE"
        and source["release"]["main"] == row["revision"],
        "EVIDENCE_REVISION",
    )
    merged = _time(source["source"]["merged_at"]).replace(tzinfo=timezone.utc)
    check(int(merged.timestamp()) * duty.NS <= row["known_ns"], "EVIDENCE_KNOWLEDGE")
    proof = dict(source=observed, registration=reference, directory=directory.public)
    catalogue = s.sealed(
        dict(row, schema=providers.VERSION, release=source["release"], evidence=proof)
    )
    pin = catalogue["sha256"]

    def published(requested):
        check(not stop() and requested == cycle, "EVIDENCE_VETO")
        check(current(cycle, generation) == reference, "EVIDENCE_CHANGED")
        check(not stop(), "EVIDENCE_VETO")
        return pin

    def read(address):
        if address == pin:
            return catalogue
        check(address in row["originals"].values(), "EVIDENCE_ADDRESS")
        packet = originals(address)
        if packet is not None:
            value = s.read(packet, address)
            check(
                s.stamp(value["known_ns"])
                and int(merged.timestamp()) * duty.NS <= value["known_ns"],
                "EVIDENCE_SOURCE_TIME",
            )
        return packet

    transferring = True

    def gated():
        # Keep the independent register current through the transfer to the signed mandate.
        if stop():
            return True
        if transferring:
            return current(cycle, generation) != reference
        return False

    result = providers.Suppliers(
        archive, read, published, destination, gated, evidence=s.dg(proof)
    ).poll(directory, signatures, history=history)
    transferring = False
    return result
