"""One real feature choice, frozen Paper forecasts and separate synthetic B/C replies."""

import json
import subprocess
from copy import deepcopy

import pytest

from scripts.ops import offline_trial_meta_c_v1 as c
from tests.ops import test_offline_trial_cycle_v1 as b
from tests.ops.test_double_play_forecast_loop_v1 import sample
from tests.ops.test_offline_trial_cycle_v1 import offline_cycle as offline_cycle

digest = c.digest
T = int(c._utc("2026-09-02T18:10:00Z").timestamp())
INSTRUMENT = "okx_eea:linear_perpetual:ETH:USDT:USDT:eth-usdt-swap"


def point(offset, net, spread, ratio):
    p, source, target = sample(T + offset, net, spread=spread, ratio=ratio)
    p.update(instrument=INSTRUMENT, currency="USDT", funding_deadline=T + 1000)
    source.update(deadline=p["funding_deadline"], windows={"60": source["windows"]["60"]})
    return [p, source, target]


def design(parent, feature="spread"):
    return dict(
        source=c.trial.SOURCE,
        role="DEVELOPMENT",
        authority="NONE",
        ack22=digest("ack"),
        b_plan=parent,
        seed=17,
        seconds=60,
        frozen_ns=(T - 1) * c.NS,
        training=[point(-300, 2, 1, 1), point(-200, -4, 3, 3)],
        review=point(-100, 1, 3, 1) if feature == "spread" else point(-100, 1, 1, 3),
        packet=point(0, 0, 1, 1)[0],
    )


def reply(parent, net):
    _, source, target = point(0, net, 1, 1)
    return dict(parent=parent, source=source, target=target)


def freeze(root, d):
    return c.freeze(root, d, trusted_design=digest(d))


def settle(root, data):
    return c.settle(root, data, trusted_freeze=data["parent"], trusted_outcome=digest(data))


def isolated(root, arm="spread"):
    # Narrow unit fixture only. The integration below uses the actual native plan.
    plan = dict(
        schema="offline_trial_meta_b.v1",
        source=c.trial.SOURCE,
        lane="B",
        authority="NONE",
        implementation=c.search._implementation(),
        shadow=dict(
            underlying="ETH-USDT",
            native="ETH-USDT-SWAP",
            registered="2026-09-02T18:02:00Z",
            question=dict(instrument=INSTRUMENT),
        ),
    )
    work = c.trial._root(root)
    c.trial.store.save(work / "meta-b/plan.json", plan)
    return design(digest(plan), arm)


@pytest.mark.parametrize("arm", ["spread", "scope"])
def test_same_prefix_one_contribution_opposite_results(tmp_path, arm):
    snapshots = []
    for net in (1, -1, 0):
        root = tmp_path.resolve() / str(net)
        d = isolated(root, arm)
        pin = freeze(root, d)
        w = c.trial._root(root) / "meta-c"
        before = c.read_v1(w / "frozen.json")
        assert pin == digest(before) == freeze(root, d)
        assert before["arm"] == arm
        body = before["frozen"]["body"]
        assert set(body["models"]) == {"base", arm}
        assert [x["decision"] for x in body["training"]] == [str(T - 300), str(T - 200)]
        assert body["models"]["base"]["fit"]["probability"] == 0.5
        assert body["models"][arm]["fit"]["probability"] == 1
        assert before["request"]["body"]["read"] == before["pairs"][arm]["finding"]["sha256"]
        result = settle(root, reply(pin, net))
        saved = c.read_v1(w / "result.json")
        assert result == digest(saved) == settle(root, reply(pin, net))
        assert saved["pair"]["request"] == before["request"]
        f = saved["pair"]["finding"]["body"]
        assert f["base"]["brier"] == "0.25" and f["variant"]["brier"] == ("0" if net > 0 else "1")
        assert f["brier_reduction"] == ("0.25" if net > 0 else "-0.75")
        assert f["independent_improvement"] is None
        assert (
            saved["choices"]["base"]["candidate"] == "CLOSE"
            and saved["choices"][arm]["candidate"] == "TURN"
        )
        assert c.read_v1(w / "frozen.json") == before
        snapshots.append(pin)
    assert len(set(snapshots)) == 1


@pytest.mark.parametrize(
    "fault",
    [
        "authority",
        "role",
        "surface",
        "ack",
        "seed",
        "duplicate",
        "same_time",
        "training",
        "instrument",
        "currency",
        "side",
        "clock",
        "label",
        "budget",
        "mixed",
        "history",
        "model",
        "no_group",
    ],
)
def test_ineligible_prefix(tmp_path, fault):
    root = tmp_path.resolve()
    d = isolated(root)
    p = d["packet"]
    if fault == "authority":
        d["authority"] = "OTHER"
    if fault == "role":
        d["role"] = "VALIDATION"
    if fault == "surface":
        d["source"] = "TESTNET"
    if fault == "ack":
        d["ack22"] = "unknown"
    if fault == "seed":
        d["seed"] = True
    if fault == "duplicate":
        p["decision"] = d["review"][0]["decision"]
    if fault == "same_time":
        d["frozen_ns"] = T * c.NS
    if fault == "training":
        d["training"][-1][2]["known_at"] = T - 100
    if fault == "instrument":
        p["instrument"] = "OTHER"
    if fault == "currency":
        for pkt in [p, d["review"][0], *(row[0] for row in d["training"])]:
            pkt["currency"] = "USD"
    if fault == "side":
        p.update(old="1", target="-1")
    if fault == "clock":
        p["book_time"] = T + 1
    if fault == "label":
        p["turn_minus_exit"] = "4"
    if fault == "budget":
        d["budget"] = 2
    if fault == "mixed":
        d["training"][0][1]["surface"] = "TESTNET"
    if fault == "history":
        d["training"][0][0]["session"] = "wrong"
    if fault == "model":
        d["training"] = d["training"][:1]
    if fault == "no_group":
        d["training"][1] = point(-200, -4, 1, 1)
    with pytest.raises(ValueError):
        freeze(root, d)
    assert not (c.trial._root(root) / "meta-c/frozen.json").exists()


@pytest.mark.parametrize(
    "fault",
    [
        "parent",
        "observed",
        "decision",
        "book",
        "receipt",
        "flows",
        "lag",
        "missing",
        "extra",
        "scope",
        "pin",
        "testnet",
    ],
)
def test_unusable_answer(tmp_path, fault):
    root = tmp_path.resolve()
    d = isolated(root)
    pin = freeze(root, d)
    data = reply(pin, 1)
    w = data["source"]["windows"]["60"]
    if fault == "parent":
        data["parent"] = d["b_plan"]
    if fault == "observed":
        data["target"]["observed"] = T - 1
    if fault == "decision":
        data["target"]["decision"] = "other"
    if fault == "book":
        data["source"]["book_sha256"] = "wrong"
    if fault == "receipt":
        w["receipt"] = T
    if fault == "flows":
        w["flows"]["U"] = "2"
    if fault == "lag":
        w["book_time"] = T + 99
    if fault == "missing":
        data["target"].pop("known_at")
    if fault == "extra":
        data["label"] = 1
    if fault == "scope":
        data["source"]["role"] = "TRAIN"
    if fault == "testnet":
        data["source"]["surface"] = "TESTNET"
    with pytest.raises(ValueError):
        c.settle(
            root, data, trusted_freeze=pin, trusted_outcome=pin if fault == "pin" else digest(data)
        )
    assert not (c.trial._root(root) / "meta-c/result.json").exists()


def test_flat_feature_is_not_a_gain_or_missing(tmp_path):
    root = tmp_path.resolve()
    d = isolated(root)
    d["training"] += [point(-180, -1, 1, 1), point(-170, 1, 3, 3)]
    d["review"] = point(-100, 1, 1, 1)
    pin = freeze(root, d)
    settle(root, reply(pin, 1))
    row = c.read_v1(c.trial._root(root) / "meta-c/result.json")
    f = row["pair"]["finding"]["body"]
    assert f["base"]["brier"] == f["variant"]["brier"] == "0.25"
    assert c.Decimal(f["brier_reduction"]) == 0


def test_replay_protects_design_answer_and_archive_boundary(tmp_path):
    root = tmp_path.resolve()
    d = isolated(root)
    with pytest.raises(ValueError, match="C_DESIGN_PIN"):
        c.freeze(root, d, trusted_design=digest("wrong"))
    with (
        c.offline_test_intake_v1("TESTNET"),
        pytest.raises(ValueError, match="MIXED_TEST_ARCHIVES"),
    ):
        freeze(root, d)
    pin = freeze(root, d)
    with pytest.raises(ValueError, match="IMMUTABLE_CONFLICT"):
        freeze(root, dict(d, seed=d["seed"] + 1))
    value = settle(root, reply(pin, 1))
    with pytest.raises(ValueError, match="IMMUTABLE_CONFLICT"):
        settle(root, reply(pin, -1))
    assert value == settle(root, reply(pin, 1))


def search_plan(offline_cycle):
    root, _, _, key, _, _, profile = offline_cycle
    learning = b.follow_up.export_completed_offline_learning_evidence_v1(
        root, "first", plan_digest=key
    )
    original, provider = b.inputs(learning, profile.instrument_id)
    args = (
        original,
        provider,
        learning,
        b.POLICY,
        profile.protected_digest_baseline,
        "2026-09-02T18:01:00Z",
    )
    result = c.trial.qualify(root, *args, trusted=digest(c.trial.binding(*args)))
    order = c.trial.instruction(
        root,
        dict(
            underlying="ETH-USDT",
            registered="2026-09-02T18:02:00Z",
            first_close="2026-09-02T18:04:00Z",
            tolerance=0.01,
        ),
        trusted_qualification=result["pin"],
    )
    plan = c.trial.dispatch(root, order, trusted=digest(order))
    request = b.next_search(original)
    parent = c.search.freeze(
        root, original, request, trusted_order=digest(order), meta_at="2026-09-03T01:00:00Z"
    )
    return request, parent, plan, digest(order)


def test_separate_native_and_feature_replies_in_one_generation(offline_cycle):
    root = offline_cycle[0]
    work = c.trial._root(root)
    request, parent, plan, order = search_plan(offline_cycle)
    d = design(parent, "scope")
    pin = freeze(root, d)
    feature = settle(root, reply(pin, -1))
    rows = [b.minute(plan, i, "flat") for i in range(plan["count"])]
    tape = [digest(x) for x in rows]
    answer = c.trial.supply(
        root, rows, trusted_order=order, trusted_rows=tape, as_of=rows[-1]["close"]
    )
    search = c.search.compare(
        root, request, answer, trusted_plan=parent, trusted_answer=digest(answer), trusted_rows=tape
    )
    t = c._utc(request.created_at).value
    left = dict(lane="B", parent=parent, result=digest(search), received_ns=t + 1)
    right = dict(lane="C", parent=pin, result=feature, received_ns=(T + 65) * c.NS)

    def deliver(*refs, cutoff=t + 2):
        batch = dict(cutoff_ns=cutoff, replies=list(refs))
        return c.next_generation(
            root, batch, request, answer, trusted_batch=digest(batch), trusted_rows=tape
        )

    for refs in (
        (),
        (left,),
        (right,),
        (right, right),
        (left, left, right),
        (dict(left, lane="C"), dict(right, lane="B")),
        (dict(left, parent=pin), dict(right, parent=parent)),
        (dict(left, result=feature), dict(right, result=digest(search))),
        (dict(left, received_ns=t - 1), right),
        (left, dict(right, received_ns=(T + 61) * c.NS)),
        (dict(left, received_ns=t + 2), right),
        (left, dict(right, received_ns=t + 3)),
    ):
        with pytest.raises(ValueError, match="BC_"):
            deliver(*refs)
    path = work / "meta-c/result.json"
    original = path.read_bytes()
    path.unlink()
    with pytest.raises(FileNotFoundError):
        deliver(left, right)
    path.write_bytes(original)
    altered = deepcopy(c.read_v1(path))
    altered["pair"]["finding"]["body"]["brier_reduction"] = "1"
    path.unlink()
    c.trial.store.save(path, altered)
    with pytest.raises(ValueError, match="BC_C"):
        deliver(left, dict(right, result=digest(altered)))
    path.write_bytes(original)
    assert not (work / "meta-c/generation.json").exists()
    result = deliver(left, right)
    assert result == deliver(right, left) == c.read_v1(work / "meta-c/generation.json")
    assert result["search"]["selected"] == search["selected"]
    assert result["search"]["changed_by_reply"] is False
    assert result["search"]["priorities_changed_by_reply"] is True
    assert result["search"]["tied_at_top"] == search["tied_at_top"]
    assert len(result["search"]["tied_at_top"]) == 3
    assert result["prior_feature_review"]["rank"]["failures"] == 1
    assert result["feature_review"]["rank"]["failures"] == 2
    assert result["feature_review"]["rank"]["cost"] == "1.50"
    assert result["feature_review"]["selected"] and not result["feature_review"]["control"]
    assert not result["training_allowed"] and not result["productive_apply_authorized"]
    for lane, recipient, ref in (
        ("B", "SELF_LEARNING_META", left),
        ("C", "LEARNING_RESEARCH", right),
    ):
        receipt = result["receipts"][lane]
        assert receipt["receipt"]["recipient"] == recipient
        assert receipt["event"]["binding"]["context"] == ref["parent"]
        assert receipt["event"]["binding"]["source"] == ref["result"]
    with pytest.raises(ValueError, match="IMMUTABLE_CONFLICT"):
        deliver(left, right, cutoff=t + 3)
    program = """
import sys,json
from pathlib import Path
from tests.ops.test_offline_trial_meta_c_v1 import c,b,digest
root,answer,tape,batch=json.load(sys.stdin)
job=c.read_v1(c.trial._root(Path(root))/'job.json')
request=b.next_search(b.inputs(dict(content_hash=job['learning']),job['instrument'])[0])
result=c.next_generation(Path(root),batch,request,answer,trusted_batch=digest(batch),trusted_rows=tape)
print(digest(result))
"""
    cold = subprocess.run(
        ["./scripts/pt", "-B", "-c", program],
        input=json.dumps([str(root), answer, tape, dict(cutoff_ns=t + 2, replies=[left, right])]),
        text=True,
        capture_output=True,
        timeout=90,
        check=True,
    )
    assert cold.stdout.splitlines()[-1] == digest(result)
