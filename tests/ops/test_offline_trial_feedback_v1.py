"""Both real research readers and the isolated test owner with controlled outcomes."""

from copy import deepcopy
from dataclasses import replace

import pytest

from scripts.ops import offline_trial_feedback_v1 as reader
from tests.ops import test_offline_learning_returns_v1 as past
from tests.ops.test_double_play_test_recovery_v1 import (
    NS,
)
from tests.ops.test_double_play_test_recovery_v1 import (
    bundles as bundles,
)
from tests.ops.test_double_play_test_recovery_v1 import (
    proof as proof,
)
from tests.ops.test_double_play_test_recovery_v1 import (
    trial as trial,
)

digest = past.digest


def sequence(root, lane, mp, tied):
    k, f, label, (plan, history), kw = past.trial(root, lane, mp)
    label["value"] = 0
    if tied:
        for p in f["predictions"].values():
            p["probability"] = "0.5"
        label["freeze"] = digest(f)
    when = label["known_ns"] + 1
    refs = {lane: {k: past.complete(root, k, f, label)}}
    head = past.run(root, past.request(when, refs))
    ((key, task),) = past.returns.reopen(root, head)["questions"].items()
    body = dict(plan["body"], frozen_ns=when + 1)
    if lane == "B":
        kw.update(
            request=replace(kw["request"], created_at="2026-08-18T16:04:00Z"),
            created_at="2026-08-18T16:03:00Z",
        )
        body.update(feedback21=digest(task), search=digest(past.choices.plain(kw["request"])))
    else:
        history = past.sealed(
            dict(history["body"], plan=digest(body), cutoff_ns=when + 2, feedback21=digest(task))
        )
        kw["trusted_evidence"] = history["sha256"]
    kw["trusted_plan"] = digest(body)

    def select():
        return reader.select(root, head, key, past.sealed(body), history, **kw)

    result = select()
    assert select() == result
    choice = result["body"]
    assert choice["control"] != choice["proposed"]
    assert choice["selected"] == choice["proposed" if tied else "control"]
    agenda = choice["agenda"]
    spec = reader.read_v1(reader.meta.path(root, agenda, "agenda"))["body"]
    t = spec["cutoff_ns"]
    frozen = dict(
        f,
        agenda=agenda,
        target=digest(["future", agenda]),
        registered_ns=t + 1,
        predictions={
            d["sha256"]: dict(
                registration=digest(["forecast", d["sha256"]]),
                probability="0.8" if d["body"]["with_meta"] else "0.2",
            )
            for d in spec["drafts"]
        },
    )
    selected = reader.forecasts(
        root, agenda, frozen, trusted_selection=result["sha256"], trusted=digest(frozen)
    )
    new = dict(
        label,
        freeze=digest(frozen),
        value=1,
        target=frozen["target"],
        observed_ns=t + 2,
        known_ns=t + 3,
        source=digest(["new", agenda]),
    )

    def close():
        return reader.close(
            root, head, agenda, new, trusted_forecasts=selected["sha256"], trusted=digest(new)
        )

    observed, child = close()
    assert close() == (observed, child)
    ((key, task),) = past.returns.reopen(root, child)["questions"].items()
    assert task["action"] == "NEEDS_INDEPENDENT_TEST"
    return selected["body"]["rows"], observed["body"]["selected_brier_sum"], child, key, task


@pytest.mark.parametrize("lane", ["B", "C"])
def test_choice_affects_measured_prediction(tmp_path, monkeypatch, lane):
    a = sequence(tmp_path.resolve() / "loss", lane, monkeypatch, False)
    b = sequence(tmp_path.resolve() / "tie", lane, monkeypatch, True)
    assert a[0][0]["target"] != b[0][0]["target"]
    assert a[1] == "0.64" and b[1] == "0.04"


@pytest.mark.parametrize(
    "status,expected",
    [("CONFIRMED", "SEPARATE_TEST_REVIEW"), ("REFUTED", "KEEP_BASELINE"), ("INCONCLUSIVE", "WAIT")],
)
@pytest.mark.parametrize("lane", ["B", "C"])
def test_review_only(tmp_path, monkeypatch, status, expected, lane):
    root = tmp_path.resolve()
    _, _, child, key, task = sequence(root, lane, monkeypatch, False)
    t = task["issued_ns"]
    plan = dict(
        role="INDEPENDENT_VALIDATION",
        loop=lane,
        issued=t + 1,
        start=t + 2,
        session="new",
        development_session=past.SCOPE["session"],
        version=task["source"],
        parent=digest(task),
        authority="NONE",
    )
    answer = dict(
        plan=digest(plan),
        loaded=plan,
        training_used=False,
        frozen=t + 2,
        observed=t + 3,
        known=t + 4,
        measurement=digest("value"),
        gvef=digest("gvef"),
        uncertainty="controlled",
        status=status,
    )

    def review(reply):
        return reader.review(
            root,
            child,
            key,
            plan,
            reply,
            trusted_plan=digest(plan),
            trusted_receipt=digest(reply) if reply else None,
        )

    assert review(None)["status"] == "WAITING_FOR_INDEPENDENT_MEASUREMENT"
    with pytest.raises(ValueError):
        review(dict(answer, training_used=True))
    result = review(answer)
    assert (
        result == review(answer) and result["action"] == expected and not result["training_allowed"]
    )


@pytest.mark.parametrize("gross,expected", [("3", "REVIEW"), ("2", "WAIT"), ("1", "STOP")])
def test_authorized_read_measure_and_recover(trial, gross, expected):
    trial.switch()
    d = trial.read(530, "candidate")["decision"]
    assert d["changed"] and d["first"]["action"] == "CLOSE" and d["original_action"] == "TURN"
    trial.clock[0] = 553

    def outcome(value, arm, action):
        return dict(
            gross=value, fees="0.3", funding_cost="-0.1", source=digest(arm), arm=arm, action=action
        )

    m = dict(
        head=trial.head,
        generation=trial.body["generation"],
        decision=digest(d),
        data=d["first"]["data"],
        currency=trial.body["pair"]["body"]["compatibility"]["currency"],
        candidate=outcome(gross, d["first"]["arm"], "CLOSE"),
        baseline=outcome("2", d["original_arm"], "TURN"),
        observed_ns=552 * NS,
        known_ns=553 * NS,
        authority="NONE",
        role="ISOLATED_REHEARSAL",
    )
    for bad in (
        dict(m, decision=digest("wrong")),
        dict(m, currency="OTHER"),
        dict(m, known_ns=554 * NS),
    ):
        with pytest.raises(ValueError):
            reader.monitor(trial.path, bad, trusted=digest(bad))
    result = reader.monitor(trial.path, m, trusted=digest(m))
    assert result["action"] == expected
    trial.head = result["head"]
    if expected == "STOP":
        assert trial.body["stage"] == "STOP"
        assert reader.monitor(trial.path, m, trusted=digest(m), current_head=trial.head) == result
        trial.send(554, "AUTHORIZE", release=trial.release(500))
        trial.send(555, "RESUME")
        assert trial.body["result"]["status"] == "WAIT_FOR_COOLDOWN"
        trial.send(557, "RESUME")
        y = trial.read(560)["decision"]
        assert y["original_arm"] == d["original_arm"] and y["first"]["action"] == "TURN"
        assert trial.body["stage"] == "RESTORED"
    else:
        altered = deepcopy(m)
        altered["candidate"]["fees"] = "0.5"
        with pytest.raises(ValueError):
            reader.monitor(trial.path, altered, trusted=digest(altered))
