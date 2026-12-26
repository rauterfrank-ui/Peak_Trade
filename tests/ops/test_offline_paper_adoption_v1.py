"""Real FLAT comparison, paired test accounts and the next forecast, all on fixtures."""

import shutil
from hashlib import sha256

import pytest
from nacl.signing import SigningKey

from scripts.ops import offline_paper_adoption_v1 as adoption
from src.ops.filegate_recovery_authority_v1 import _signed
from tests.ops.test_offline_flat_paper_v1 import (
    D,
    fixture,
    holdout,
    originals,
    paper,
    sample,
    setup,
)

START = fixture.C1


def tape(offset, close):
    return holdout(offset)[:-1] + [sample(offset + 33, price=D(close))]


def history():
    return {name: tape(112 + i * 40, D(".2088") + i * D(".0001")) for i, name in enumerate("abcd")}


def fresh(close=".2088"):
    return {"trial-1": tape(280, close), "trial-2": tape(320, close), "readback": holdout(360)[:3]}


def inventory(root):
    return {
        p.relative_to(root): sha256(p.read_bytes()).hexdigest()
        for p in root.rglob("*")
        if p.is_file()
    }


@pytest.fixture(scope="module")
def study(tmp_path_factory):
    root = tmp_path_factory.mktemp("study").resolve()
    key, training, _ = setup(root)
    for i, close in enumerate([".198", ".198", ".22"]):
        training[f"train{i}"][-1] = sample(36 * i + 31, price=D(close))
    sessions = {**training, **history()}
    anchors = {k: originals.tape_key(k, v) for k, v in sessions.items()}
    pin = paper.compare(root, key, sessions, anchors=anchors)
    signers = {r: SigningKey.generate() for r in adoption.study.ROLES}
    keys = {r: bytes(k.verify_key).hex() for r, k in signers.items()}
    params = dict(keys=keys, issued=START + 600, expires=START + 950)
    before = inventory(root)
    order = adoption.request(root, pin, **params)
    assert inventory(root) == before

    def sign(body, *roles):
        return {r: _signed(dict(body, role=r), signers[r]) for r in roles}

    def inputs(tapes):
        packet = adoption.receipt(order, tapes)
        return dict(
            **params,
            approval=sign(order, "mandate", "reviewer"),
            holdouts=history(),
            tapes=tapes,
            confirmation=sign(packet, "producer", "reviewer"),
            now=START + 900,
            revoked_at=None,
        )

    return root, pin, order, sign, inputs


@pytest.mark.parametrize("case", ["keep", "loss", "open", "drawdown", "uncertain"])
def test_selected_model_is_actually_consumed(tmp_path, study, case):
    source, pin, order, _, inputs = study
    root = shutil.copytree(source, tmp_path / "copy")
    original = inventory(root)
    tapes = fresh(dict(loss=".206", drawdown=".19").get(case, ".2088"))
    if case == "open":
        tapes["trial-1"].pop()
    if case == "uncertain":
        tapes["trial-2"] = tape(320, ".20675")
    args = inputs(tapes)
    key = adoption.run(root, pin, **args)
    folder = root / "adoption.v1"
    result = originals.checked(folder / "result.json", key)
    verdict = originals.checked(folder / "measurement.json", result["measurement"])
    reader = result["reader"]
    keep = case == "keep"
    assert verdict["outcome"] == ("KEEP_IN_TEST" if keep else "ROLLBACK")
    assert verdict["authority"] == result["authority"] == "NONE"
    assert verdict["training_target"] is False
    assert reader["model"] == verdict["selected"] == order["candidate" if keep else "previous"]
    assert reader["gross"] == pytest.approx(0.08 / 3 if keep else -0.01)
    assert reader["decision"] == ("enter_long" if keep else "no_action")
    assert reader["index"] == 2
    phase = verdict["phase"]
    if case in ("drawdown", "open"):
        assert verdict["skipped"] == ["trial-2"] and not (folder / "trial-2").exists()
        if case == "open":
            assert "trial-1:after:OPEN" in phase["reasons"] and not phase["included"]
        else:
            assert "trial-1:DRAWDOWN" in phase["reasons"]
            assert D(phase["deltas"]["wait"][0]) < 0
    else:
        assert phase["included"] == list(adoption.PAIRS)
        for k in ("before", "wait"):
            assert phase["stats"][k]["above_minimum"] is keep
            if case == "loss":
                assert all(D(x) < 0 for x in phase["deltas"][k])
            if case == "uncertain":
                assert D(phase["stats"][k]["mean"]) > 0 > D(phase["stats"][k]["lower"])
    assert inventory(source) == original
    journal = adoption.recovery.JOURNAL
    assert (root / journal / "generation.json").is_file()
    assert {
        k: v for k, v in inventory(root).items() if k.parts[0] not in ("adoption.v1", journal)
    } == original
    if case == "loss":
        state = inventory(root)
        assert adoption.read(root, key, pin, **args) == (verdict, reader)
        assert adoption.run(root, pin, **args) == key
        with pytest.raises(ValueError, match="^OFFLINE_FLAT_ANCHOR$"):
            adoption.run(root, pin, **inputs(fresh()))
        assert state == inventory(root)
    if keep:
        (folder / "trial-2" / "2.after.owner").unlink()
        state = inventory(root)
        with pytest.raises(FileNotFoundError):
            adoption.read(root, key, pin, **args)
        assert state == inventory(root)


@pytest.mark.parametrize(
    "case",
    [
        "none",
        "single",
        "same_role",
        "other_keys",
        "production",
        "testnet",
        "candidate",
        "previous",
        "foreign_revision",
        "scope",
        "late",
        "revoked",
        "future",
        "reordered",
        "duplicate",
        "prior",
        "swapped",
        "incomplete",
        "producer",
        "history",
        "misbound",
        "other_pin",
        "unsigned",
    ],
)
def test_no_write_without_exact_release_and_receipt(study, case):
    root, pin, order, sign, inputs = study
    before = inventory(root)
    tapes = fresh()
    if case == "duplicate":
        tapes["trial-2"] = tapes["trial-1"]
    if case == "prior":
        tapes["trial-1"] = history()["d"]
    if case == "reordered":
        tapes["readback"], tapes["trial-2"] = tapes["trial-2"], tapes["readback"]
    args = inputs(tapes)
    if case == "none":
        args["approval"] = {}
    if case == "single":
        args["approval"].pop("reviewer")
    if case == "same_role":
        args["keys"] = dict(args["keys"], mandate=args["keys"]["reviewer"])
    if case == "other_keys":
        args["keys"] = dict(args["keys"], mandate="0" * 64)
    changes = dict(
        production=dict(authority="LIVE"),
        testnet=dict(source="TESTNET"),
        candidate=dict(candidate=order["previous"]),
        previous=dict(previous=order["candidate"]),
        foreign_revision=dict(revision="a" * 40),
        scope=dict(pairs=["trial-1"]),
    )
    if case in changes:
        args["approval"] = sign(dict(order, **changes[case]), "mandate", "reviewer")
    if case == "late":
        args["now"] = order["expires"]
    if case == "revoked":
        args["revoked_at"] = args["now"]
    if case == "future":
        args["now"] = START + 700
    if case == "swapped":
        tapes["trial-1"] = tape(280, ".207")
    if case == "incomplete":
        tapes.pop("trial-2")
    if case == "producer":
        args["confirmation"] = args["approval"]
    if case == "history":
        args["holdouts"].pop("a")
    if case == "misbound":
        args["holdouts"]["a"] = args["holdouts"]["b"]
    if case == "other_pin":
        pin = "0" * 64
    if case == "unsigned":
        args["confirmation"]["producer"]["signature"] = "0" * 128
    with pytest.raises(ValueError):
        adoption.run(root, pin, **args)
    assert inventory(root) == before


@pytest.mark.parametrize("issued,expires", [(592.26, 950), (600, 600), (600, 7801), (True, 950)])
def test_window_after_replication_only(study, issued, expires):
    root, pin, order, _, inputs = study
    keys = inputs(fresh())["keys"]
    with pytest.raises(ValueError, match="WINDOW"):
        adoption.request(
            root,
            pin,
            keys=keys,
            issued=issued if issued is True else START + issued,
            expires=START + expires,
        )


@pytest.mark.parametrize("change", ["failed", "authority", "statistics", "missing", "redirect"])
def test_rebuild_even_if_new_report_is_pinned(tmp_path, study, change):
    source, pin, _, _, inputs = study
    root = shutil.copytree(source, tmp_path / "copy")
    path = root / "comparison.json"
    report = originals.checked(path, pin)
    if change == "failed":
        report["proposal_only"] = False
    if change == "authority":
        report["authority"] = "GRANTED"
    if change == "statistics":
        report["phases"]["replication"]["stats"]["wait"]["lower"] = "99"
    if change == "missing":
        (root / "d" / "3.account").unlink()
    if change == "redirect":
        (root / "adoption.v1").symlink_to(tmp_path)
    path.unlink()
    new = originals.retain(path, report)
    before = inventory(root)
    with pytest.raises((ValueError, FileNotFoundError)):
        adoption.run(root, new, **inputs(fresh()))
    assert before == inventory(root)
    assert not (tmp_path / "bound.json").exists()


def test_missing_next_decision_preserves_loss_without_claiming_readback(tmp_path, study):
    source, pin, order, _, inputs = study
    root = shutil.copytree(source, tmp_path / "copy")
    tapes = fresh(".206")
    tapes["readback"] = tapes["readback"][:1]
    args = inputs(tapes)
    with pytest.raises(ValueError, match="NO_READER"):
        adoption.run(root, pin, **args)
    folder = root / "adoption.v1"
    assert not (folder / "result.json").exists()
    measurement = originals.study.read_v1(folder / "measurement.json")
    assert measurement["outcome"] == "ROLLBACK" and measurement["selected"] == order["previous"]
    assert all(D(x) < 0 for x in measurement["phase"]["deltas"]["wait"])


def test_blocked_opening_disqualifies_trial(tmp_path):
    key, training, anchors = setup(tmp_path, limit="2")
    dev = originals.develop(tmp_path, key, training, anchors=anchors)
    plan = originals.checked(tmp_path / "plan.json", key)
    versions = originals.models(tmp_path, key, dev)
    name = adoption.PAIRS[0]
    rows = holdout()
    result = adoption._session(
        tmp_path,
        dict(plan=key, development=dev),
        plan,
        versions,
        name,
        rows,
        originals.tape_key(name, rows),
        None,
    )
    assert "BLOCKED" in result["arms"]["before"]["problems"]
    assert adoption.stop_trial(plan, result["arms"])


def test_completed_pre_journal_choice_remains_audit_only(tmp_path, study):
    source, pin, order, _, inputs = study
    root = shutil.copytree(source, tmp_path / "copy")
    folder = root / "adoption.v1"
    folder.mkdir(mode=0o700)
    tapes = fresh()
    args = inputs(tapes)
    bound = {key: args[key] for key in ("approval", "confirmation", "now", "revoked_at")}
    bound.update(order=order, receipt=adoption.receipt(order, tapes))
    key = adoption._measure(root, folder, bound, tapes, None)
    before = inventory(root)
    assert adoption.run(root, pin, **args) == key
    assert inventory(root) == before
    assert not (root / adoption.recovery.JOURNAL).exists()
