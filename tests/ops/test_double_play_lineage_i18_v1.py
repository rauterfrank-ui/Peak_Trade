"""I18. Re-sealing an inventory cannot justify an unrelated parent or OPT choice."""

from copy import deepcopy
import shutil

import pytest

from scripts.ops import verify_double_play_lineage_i18_v1 as audit
from src.experiments import canonical_experiment_memory_v1 as memory
from src.experiments import double_play_learning_intake_v1 as intake
from src.experiments.double_play_learning_intake_v1 import digest
from tests.experiments.test_canonical_experiment_memory_v1 import _identity, _request
from tests.ops.test_double_play_learning_intake_v1 import batch


def sample():
    rows = batch(2)["body"]["rows"]
    original = next(iter(rows.values()))
    parent = original["key"]
    identity = _identity(parent_lineage_ref="ddo-learning-evidence:sha256:" + parent)
    record = memory.canonical_record_payload(
        memory.build_canonical_experiment_memory_record_v1(_request(identity))
    )
    item = {k: record[k] for k in ("hypothesis_id", "hypothesis_fingerprint", "strategy_family")}
    item.update(record=record, artifact=digest("sample"))
    key = record["experiment_id"]
    trial = dict(kind="EXPERIMENT", key=key, parent=parent, value=item)
    rows[digest(["EXPERIMENT", key])] = trial
    return rows, original, trial


@pytest.mark.parametrize(
    "reason",
    ["TRIAL_PARENT", "TRIAL_IDENTITY", "LEARNING_PARENT", "ADMISSION_PARENT", "MISSING_PARENT"],
)
def test_verify_before_write_and_on_receipt(reason):
    rows, original, trial = sample()
    good = intake.pack(deepcopy(rows))
    if reason == "TRIAL_PARENT":
        other = batch(5)["body"]["rows"]
        rows.update(other)
        trial["parent"] = next(iter(other.values()))["key"]
    elif reason == "TRIAL_IDENTITY":
        trial["value"]["hypothesis_id"] = "other"
    elif reason == "LEARNING_PARENT":
        original["value"]["state"] = "other"
    elif reason == "ADMISSION_PARENT":
        original["parent"] = digest("other")
    else:
        trial["parent"] = digest("missing")
    bad = intake.pack(rows)
    folder = intake.create()
    try:
        with pytest.raises(ValueError, match="INTAKE_" + reason):
            intake.consume(folder, bad, trusted=bad["sha256"])
        receipt = intake.consume(folder, good, trusted=good["sha256"])
        assert receipt["body"]["jobs_started"] == 0
        with pytest.raises(ValueError, match="INTAKE_" + reason):
            intake._receipt(dict(batch=bad, ack={}), bad["sha256"])
    finally:
        shutil.rmtree(folder)


def choices():
    steps, measurements, trials, used = [], [], {}, {}
    for i, stage in enumerate(("FIRST", "NEXT", "FOLLOW_UP")):
        eid, artifact = digest(["id", i]), digest(["artifact", i])
        m = dict(
            experiment_id=eid,
            artifact_id=artifact,
            parameters={"p": i},
            research_loop_status="DONE",
        )
        measurements.append(m)
        trials[eid] = dict(
            record={"experiment_id": eid}, artifact=artifact, region={"p": i}, loop_status="DONE"
        )
        steps.append(
            dict(
                stage=stage,
                archive=used.copy(),
                measurement=deepcopy(m),
                actual=eid,
                source=("FIRST", "NATIVE", "RECONSTRUCTED")[i],
                meta=bool(i),
                control=eid if i else None,
                changed=False if i else None,
                additional_benefit=None,
            )
        )
        used[eid] = artifact
    return {"measurements": measurements}, {"steps": steps}, trials


def test_separate_control_does_not_count_as_trial():
    case, search, trials = choices()
    step = search["steps"][-1]
    step.update(control=digest("other"), changed=True)
    assert audit._searches(case, search, trials) == {k: v["artifact"] for k, v in trials.items()}


@pytest.mark.parametrize(
    "field",
    [
        "archive",
        "stage",
        "measurement",
        "actual",
        "source",
        "changed",
        "additional_benefit",
        "artifact",
        "region",
        "control",
        "reuse",
    ],
)
def test_reject_inconsistent_search_history(field):
    case, search, trials = choices()
    first, second, last = search["steps"]
    if field in ("artifact", "region"):
        trials[last["actual"]][field] = "other"
    elif field == "control":
        first[field] = first["actual"]
    elif field == "reuse":
        case["measurements"][2] = deepcopy(second["measurement"])
        last.update(
            measurement=second["measurement"], actual=second["actual"], control=second["actual"]
        )
    else:
        last[field] = {
            "archive": {},
            "changed": True,
            "measurement": second["measurement"],
            "additional_benefit": 1,
        }.get(field, "other")
    with pytest.raises(ValueError, match="I18_"):
        audit._searches(case, search, trials)


def verify(rows):
    packet = intake.pack(rows)
    intake._verified(packet, packet["sha256"])


@pytest.mark.parametrize("index", [1, 2, 3])
def test_state_binds_measured_outcome_attribution_and_counterfactual(index):
    rows, original, _ = sample()
    value = original["value"]
    slot = digest("slot")
    source = digest("delivery")
    original["parent"] = slot
    rows[digest(["DELIVERY_A", slot])] = dict(
        kind="DELIVERY_A",
        key=slot,
        parent=source,
        value=dict(session=value["binding"]["session"], source=source, measurement=None),
    )
    records = [dict(id=str(i), content=digest(i)) for i in range(5)]
    records[0]["id"] = value["binding"]["decision"]
    fp = intake.compute_evaluation_bundle_fingerprint_v1(
        outcome_content_hash=records[1]["content"],
        attribution_content_hash=records[2]["content"],
        counterfactual_content_hash=records[3]["content"],
    )
    opt = value["optimization"]
    state = intake.derive_learning_state_record_id_v1(
        state_scope_id=opt["state_scope_id"], fingerprint=fp
    )
    records[-1]["id"] = value["state"] = opt["source_learning_state_record_ref"] = state
    value["ddo"] = dict(decision=records[0]["id"], records=records, fingerprint=fp)
    verify(rows)
    records[index]["content"] = digest("unrelated")
    with pytest.raises(ValueError, match="INTAKE_DDO_BUNDLE"):
        verify(rows)


def test_separate_feedback_and_process_event_parents():
    rows, _, trial = sample()
    event = dict(binding=dict(source="case", purpose="purpose", recipient="owner"))
    key = digest(["case", "purpose"])
    receipt = dict(key=key, digest=digest(event), recipient="owner")
    rows[digest(["FEEDBACK", key])] = dict(
        kind="FEEDBACK", key=key, parent=digest(event), value=dict(event=event, receipt=receipt)
    )
    data = dict(parent=trial["key"], source="original", gate="gate")
    ref = digest(data)
    row = dict(kind="PROCESS_EVENT", key=ref, parent=trial["key"], value=data)
    rows[digest(["PROCESS_EVENT", ref])] = row
    verify(rows)
    data["source"] = "other"
    with pytest.raises(ValueError, match="INTAKE_EVENT_KEY"):
        verify(rows)
    data["source"] = "original"
    event["binding"]["recipient"] = "other"
    with pytest.raises(ValueError, match="INTAKE_FEEDBACK_PARENT"):
        verify(rows)
