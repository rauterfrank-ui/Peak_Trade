"""Isolated API replies and temporary custody. No network, signer service or activation."""

from copy import deepcopy
import json

import pytest

from scripts.ops import offline_schedule_evidence_v1 as evidence
from tests.learning.test_stunde_null_schedule_providers_v1 import (
    prepared as prepared,
    feed as feed,
    lab as lab,
    pressure as pressure,
    n1_path_reservation as n1_path_reservation,
)

s, q, duty = evidence.s, evidence.q, evidence.duty


def responses(head, base, merged, number, run_id):
    time = "2026-01-02T03:04:05Z"
    branch = dict(repo=dict(full_name=evidence.REPOSITORY))
    pr = dict(
        number=number,
        state="closed",
        merged_at=time,
        created_at=time,
        merge_commit_sha=merged,
        base=dict(branch, sha=base, ref="main"),
        head=dict(branch, sha=head, ref="feature"),
    )
    run = dict(
        id=run_id,
        head_sha=head,
        head_branch="feature",
        run_attempt=1,
        event="pull_request",
        path=".github/workflows/learning-owner-go.yml",
        repository=branch["repo"],
        head_repository=branch["repo"],
        created_at=time,
        updated_at=time,
        status="completed",
        conclusion="success",
    )
    names = ("scope", "Owner-Go für " + head, "Live and Learning owner scope")
    jobs = [
        dict(
            id=i,
            run_id=run_id,
            run_attempt=1,
            head_sha=head,
            name=name,
            status="completed",
            conclusion="success",
            started_at=time,
            completed_at=time,
        )
        for i, name in enumerate(names, 1)
    ]
    approval = dict(
        user=dict(login="rauterfrank-ui"),
        state="approved",
        environments=[dict(name="learning-owner-go")],
    )
    return [
        [pr],
        dict(total_count=1, workflow_runs=[run]),
        dict(total_count=3, jobs=jobs),
        [approval],
    ]


@pytest.mark.parametrize(
    "bad,reason",
    [
        ("other_head", "PR"),
        ("wrong_merge", "MERGE"),
        ("workflow", "WORKFLOW"),
        ("duplicate", "RUN"),
        ("old_attempt", "JOB"),
        ("skipped", "JOB"),
        ("late", "JOB"),
        ("substitute", "OWNER"),
        ("rejected", "OWNER"),
        ("environment", "OWNER"),
        ("missing", "APPROVAL"),
    ],
)
def test_foreign_or_missing_owner_evidence(monkeypatch, bad, reason):
    replies = responses("a" * 40, "b" * 40, "c" * 40, 71, 22)
    pr, runs, jobs, decisions = replies
    if bad == "other_head":
        pr[0]["head"]["sha"] = "f" * 40
    if bad == "wrong_merge":
        pr[0]["merge_commit_sha"] = "e" * 40
    if bad == "workflow":
        runs["workflow_runs"][0]["event"] = "push"
    if bad == "duplicate":
        runs["workflow_runs"] *= 2
    if bad == "old_attempt":
        jobs["jobs"][1]["run_attempt"] = 2
    if bad == "skipped":
        jobs["jobs"][1]["conclusion"] = "skipped"
    if bad == "late":
        jobs["jobs"][1]["completed_at"] = "2026-01-02T03:04:06Z"
    if bad == "substitute":
        decisions[0]["user"]["login"] = "another"
    if bad == "rejected":
        decisions[0]["state"] = "rejected"
    if bad == "environment":
        decisions[0]["environments"][0]["name"] = "unrelated"
    if bad == "missing":
        decisions.clear()
    monkeypatch.setattr(evidence, "_github", lambda _: replies.pop(0))
    with pytest.raises(ValueError, match="EVIDENCE_" + reason):
        evidence._owner("c" * 40, "b" * 40, "a" * 40)


@pytest.mark.parametrize("change", ["none", "moved", "candidate", "pr"])
def test_observation_chain(monkeypatch, change):
    previous, proof, target, candidate, head, revision = [c * 40 for c in "abcdef"]
    ref = dict(ref="refs/heads/main", object=dict(type="commit", sha=revision))
    replies = [
        deepcopy(ref),
        *responses(proof, previous, target, 13, 51),
        *responses(head, target, revision, 12, 52),
        ref,
    ]
    if change == "moved":
        ref["object"]["sha"] = previous
    paths = []

    def get(path):
        paths.append(path)
        return replies.pop(0)

    monkeypatch.setattr(evidence, "_github", get)

    def git(root, *args):
        if args[0] == "rev-parse":
            return revision.encode()
        if args[0] == "diff":
            return b""
        if args[0] == "show" and "-s" in args:
            return {
                target: previous + " " + proof,
                revision: target + " " + head,
                head: candidate + " " + target,
            }[args[-1]].encode()
        return json.dumps(
            dict(
                candidate_source_commit=previous if change == "candidate" else candidate,
                pull_request=15 if change == "pr" else 12,
            )
        ).encode()

    monkeypatch.setattr(q.boundary, "_git", git)
    calls = []
    monkeypatch.setattr(q, "_release", lambda r, v: calls.append((r, v)))
    if change != "none":
        with pytest.raises(
            ValueError,
            match={
                "moved": "EVIDENCE_MAIN",
                "candidate": "EVIDENCE_PARENTS",
                "pr": "EVIDENCE_CHAIN",
            }[change],
        ):
            evidence.observe()
        return
    packet = evidence.observe()
    body = s.read(packet, packet["sha256"])
    assert calls == [(revision, body["release"])] and body["status"] == "SOURCE_ONLY"
    assert [v["head"] for v in body["release"]["approvals"]] == [proof, head]
    assert paths[0] == paths[-1] == "git/ref/heads/main" and not replies


@pytest.mark.parametrize(
    "change",
    [
        "none",
        "reverse",
        "second_success",
        "failed",
        "pending",
        "other_branch",
        "other_head",
        "other_repo",
        "other_workflow",
        "duplicate_id",
        "newer",
        "after_merge",
        "retry",
        "partial",
        "nonempty",
        "missing_jobs",
        "approved",
        "rejected",
        "missing_decisions",
        "winner_rejected",
        "winner_job_skipped",
    ],
)
def test_empty_cancelled_predecessor(monkeypatch, change):
    replies = responses("a" * 40, "b" * 40, "c" * 40, 71, 22)
    pr, runs, jobs, decisions = replies
    pr[0]["created_at"] = "2026-01-02T03:04:00Z"
    run = runs["workflow_runs"][0]
    run.update(workflow_id=7, run_number=12, created_at="2026-01-02T03:04:03Z")
    old = dict(
        run,
        id=21,
        run_number=11,
        conclusion="cancelled",
        created_at="2026-01-02T03:04:01Z",
        updated_at="2026-01-02T03:04:04Z",
    )
    runs.update(total_count=2, workflow_runs=[run, old])
    prior_jobs = dict(total_count=0, jobs=[])
    prior_decisions = []
    changes = {
        "second_success": dict(conclusion="success"),
        "failed": dict(conclusion="failure"),
        "pending": dict(status="in_progress"),
        "other_branch": dict(head_branch="other"),
        "other_head": dict(head_sha="d" * 40),
        "other_repo": dict(head_repository=dict(full_name="different/repo")),
        "other_workflow": dict(workflow_id=8),
        "duplicate_id": dict(id=22),
        "newer": dict(created_at=run["created_at"]),
        "after_merge": dict(updated_at="2026-01-02T03:04:06Z"),
        "retry": dict(run_attempt=2),
    }
    old.update(changes.get(change, {}))
    if change == "reverse":
        runs["workflow_runs"].reverse()
    elif change == "partial":
        runs["total_count"] = 3
    elif change == "nonempty":
        prior_jobs.update(total_count=1, jobs=[dict(id=1)])
    elif change == "missing_jobs":
        prior_jobs = {}
    elif change in ("approved", "rejected"):
        prior_decisions = [dict(state=change)]
    elif change == "missing_decisions":
        prior_decisions = None
    elif change == "winner_rejected":
        decisions[0]["state"] = "rejected"
    elif change == "winner_job_skipped":
        jobs["jobs"][1]["conclusion"] = "skipped"
    paths = []

    def get(path):
        paths.append(path)
        if path == "actions/runs/21/jobs?per_page=100&filter=all":
            return prior_jobs
        if path == "actions/runs/21/approvals":
            return prior_decisions
        return replies.pop(0)

    monkeypatch.setattr(evidence, "_github", get)
    args = ("c" * 40, "b" * 40, "a" * 40)
    if change not in ("none", "reverse"):
        with pytest.raises(ValueError, match="EVIDENCE_"):
            evidence._owner(*args)
        return
    receipt = evidence._owner(*args)
    assert receipt["run"] == 22 and receipt["approval"]["head"] == args[2]
    assert paths[2:] == [
        "actions/runs/21/jobs?per_page=100&filter=all",
        "actions/runs/21/approvals",
        "actions/runs/22/jobs?per_page=100&filter=latest",
        "actions/runs/22/approvals",
    ]


def test_absent_or_untrusted_pair():
    result = evidence.custody(trusted=None, origin=None, veto=lambda: False)
    assert result["body"] == dict(
        status="AWAITING_CUSTODY", missing=["independent_origin"], authority="NONE"
    )
    with pytest.raises(ValueError, match="EVIDENCE_UNTRUSTED"):
        evidence.custody(trusted=None, origin={}, veto=lambda: False)
    with pytest.raises(ValueError, match="EVIDENCE_VETO"):
        evidence.custody(trusted=None, origin=None, veto=lambda: True)


@pytest.fixture
def registered(prepared, monkeypatch):
    t = prepared
    pair = json.loads((t.archive.root / "origin.json").read_bytes())
    t.pair = pair
    t.archive = evidence.custody(
        trusted=t.archive.trusted, origin=pair, veto=lambda: t.veto, progress=t.archive.progress
    )
    t.row = t.raw(t.catalogue)["body"]
    del t.row["schema"], t.row["release"]
    t.row["directory"] = t.directory.public
    t.merged = "1970-01-01T00:00:00Z"
    release = dict(main=t.row["revision"], authority="NONE")

    def observe():
        return s.sealed(
            dict(
                schema=evidence.VERSION,
                authority="NONE",
                status="SOURCE_ONLY",
                release=release,
                source=dict(merged_at=t.merged),
            )
        )

    def verify(rev, packet):
        assert rev == release["main"] and packet == release

    monkeypatch.setattr(evidence, "observe", observe)
    monkeypatch.setattr(q, "_release", verify)
    monkeypatch.setattr(evidence, "_current", lambda revision: verify(revision, release))

    def register():
        t.pin = s.dg(t.row)
        s.publish_v1(t.raw.root / (t.pin + ".json"), t.row)

    t.register = register
    register()

    def current(cycle, generation):
        assert cycle == t.archive.cycle and generation == 1
        return t.pin

    def supply(reader=current, originals=t.raw):
        return evidence.supply(
            t.archive,
            directory=t.directory,
            originals=originals,
            destination=t.data,
            signatures=t.sigs,
            current=reader,
            veto=lambda: t.veto,
        )

    t.provision = supply
    return t


@pytest.mark.usefixtures("n1_path_reservation")
def test_independent_inputs_to_idle_commission(registered):
    t = registered
    proposal = t.provision()["body"]
    assert proposal["status"] == "AWAITING_INDEPENDENT_INDEX"
    t.origin = proposal["proposal"]["body"]["index"]
    t.pending = t.provision()
    t.expected = s.dg(t.pending["body"]["case"])
    for role in evidence.inputs.api.mandates.ROLES:
        t.deliver(role)
    assert t.provision()["body"]["missing"] == ["independent_head"]
    t.active = t.expected
    owner = t.provision()
    order, _ = owner._request()
    assert order["release"]["main"] == t.row["revision"]
    assert t.archive.lookup("commission/request") is None and not t.observations
    assert t.provision(lambda *_: pytest.fail("reissued")).trusted == owner.trusted
    context = t.archive._current()["mandate"]
    assert context == dict(
        case=t.expected, revision=order["revision"], generation=1, request=owner.trusted
    )
    t.active = None
    with pytest.raises(ValueError, match="MANDATE"):
        t.provision()


@pytest.mark.usefixtures("n1_path_reservation")
@pytest.mark.parametrize(
    "bad",
    [
        "missing",
        "lost",
        "witness",
        "duplicate",
        "owner",
        "move",
        "future",
        "revoke",
        "old",
        "overlap",
        "role_key",
    ],
)
def test_fail_before_publication(registered, bad):
    t = registered
    if bad == "missing":
        assert t.provision(lambda *_: None)["body"]["missing"] == ["registration"]
    elif bad == "lost":
        assert t.provision(lambda *_: s.dg("absent"))["body"]["missing"] == ["registration"]
    elif bad == "witness":
        (t.archive.witness / "origin.json").unlink()
        with pytest.raises((ValueError, FileNotFoundError)):
            t.provision()
    elif bad == "revoke":

        def withdraw(*_):
            if getattr(t, "seen", False):
                return None
            t.seen = True
            return t.pin

        with pytest.raises(ValueError, match="VETO|CHANGED"):
            t.provision(withdraw)
    elif bad == "overlap":
        with pytest.raises(ValueError, match="CUSTODY_OVERLAP"):
            t.provision(originals=t.data)
    else:
        if bad == "duplicate":
            t.row["originals"]["capacity"] = t.row["originals"]["calendar"]
        if bad == "owner":
            t.row["roles"]["reader"] = t.row["roles"]["author"]
        if bad == "move":
            t.row["revision"] = "c" * 40
        if bad == "future":
            t.row["known_ns"] = duty.now() + 1
        if bad == "old":
            t.merged = "2099-01-01T00:00:00Z"
        if bad == "role_key":
            t.row["keys"]["author"] = [t.directory.public]
        t.register()
        with pytest.raises(ValueError, match="EVIDENCE_|COMMISSION_ROLES|CONFIRM_INDEPENDENCE"):
            t.provision()
    assert not list(t.data.root.iterdir()) and not t.observations


@pytest.mark.usefixtures("n1_path_reservation")
def test_catalogue_survives_cut_and_loss_blocks_reopen(registered, monkeypatch):
    t = registered
    write = s.publish_v1

    def cut(path, value):
        write(path, value)
        if value.get("schema") == evidence.providers.VERSION:
            raise OSError("cut")

    with monkeypatch.context() as patch:
        patch.setattr(s, "publish_v1", cut)
        with pytest.raises(OSError, match="cut"):
            t.provision()
    [path] = t.data.root.iterdir()
    stat = path.stat()
    t.origin = t.provision()["body"]["proposal"]["body"]["index"]
    assert t.data(t.origin)["body"]["originals"] == path.stem
    assert path.stat().st_ino == stat.st_ino
    assert t.data(path.stem)["body"]["evidence"]["registration"] == t.pin
    t.pending = t.provision()
    t.expected = s.dg(t.pending["body"]["case"])
    for role in evidence.inputs.api.mandates.ROLES:
        t.deliver(role)
    t.active = t.expected
    owner = t.provision()
    assert owner.trusted == t.provision().trusted
    path.unlink()
    with pytest.raises(ValueError, match="EVIDENCE_CATALOGUE_LOST"):
        t.provision()
    assert not path.exists() and not t.observations


@pytest.mark.usefixtures("n1_path_reservation")
def test_original_known_before_revision_rejected(registered):
    t = registered
    raw = t.raw(t.row["originals"]["capacity"])["body"]
    raw["known_ns"] = 1
    t.merged = "1970-01-01T00:00:01Z"
    t.row["originals"]["capacity"] = s.dg(raw)
    s.publish_v1(t.raw.root / (s.dg(raw) + ".json"), raw)
    t.register()
    with pytest.raises(ValueError, match="EVIDENCE_SOURCE_TIME"):
        t.provision()
    assert not list(t.data.root.iterdir())
