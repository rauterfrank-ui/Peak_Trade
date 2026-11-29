from copy import deepcopy

import pytest

from src.evaluation.golden_vectors.integration.domain_result_binding_v1 import binding_digest_v1
from src.evaluation.golden_vectors.integration.offline_window_receipt_v1 import (
    WINDOW_CLAIM,
    WINDOW_KIND,
    WINDOW_ROLES,
    WINDOW_SCHEMA,
    window_differences_v1,
)
from src.experiments.canonical_meta_learning_v1 import (
    _offline_replication_question,
    derive_meta_parameter_region_digest_v1,
)


def _receipt(net):
    arms = {
        role: {
            "experiment_id": role,
            "parameters": {"fast_window": 10, "slow_window": slow},
            "net_pnl_usdt": value,
        }
        for (role, slow), value in zip(WINDOW_ROLES.items(), net, strict=True)
    }
    body = {
        "schema_version": WINDOW_SCHEMA,
        "claim": WINDOW_CLAIM,
        "authority": "NONE",
        "known_at": "2026-11-29T15:00:00Z",
        "arms": arms,
        "differences": window_differences_v1(arms),
    }
    return {"id": binding_digest_v1(WINDOW_KIND, body), "body": body}, [
        {"experiment_id": k, "parameter_region": v["parameters"]}
        for k, v in arms.items()
        if k != "reference"
    ]


@pytest.mark.parametrize(
    ("net", "winner"),
    [
        ((-1, -2, -3), "panel_selection"),
        ((-2, -1, -3), "single_selection"),
        ((-2, -3, -1), None),
        ((-3, -2, -1), None),
        ((2, 2, 1), None),
        ((1, 2, 2), None),
    ],
)
def test_window_replication_requires_two_distinct_strict_comparisons(net, winner):
    receipt, units = _receipt(net)
    question = _offline_replication_question(receipt, units, receipt["body"]["known_at"])
    assert question["claim_type"] == "NONE" and question["window_sample_size"] == 1
    proposals = question["research_proposals"]
    if winner is None:
        assert proposals == []
    else:
        (proposal,) = proposals
        assert proposal["target"] == derive_meta_parameter_region_digest_v1(
            receipt["body"]["arms"][winner]["parameters"]
        )
        assert proposal["authority"] == "RESEARCH_ONLY"


def test_window_rejects_lookahead_swapped_differences_and_wrong_unit():
    receipt, units = _receipt([5, 2, 4])
    at = receipt["body"]["known_at"]
    with pytest.raises(ValueError, match="WINDOW_META_RECEIPT"):
        _offline_replication_question(receipt, units, "2026-11-29T14:59:59Z")
    wrong = deepcopy(receipt)
    wrong["body"]["differences"]["panel_minus_reference_usdt"] = 3
    wrong["id"] = binding_digest_v1(WINDOW_KIND, wrong["body"])
    with pytest.raises(ValueError, match="WINDOW_META_RECEIPT"):
        _offline_replication_question(wrong, units, at)
    with pytest.raises(ValueError, match="WINDOW_META_RECEIPT"):
        _offline_replication_question(receipt, units[:1], at)


def test_full_meta_record_retains_verified_window_question():
    from src.experiments.canonical_experiment_memory_v1 import derive_experiment_id_v1
    from src.experiments.canonical_meta_learning_v1 import (
        build_canonical_meta_learning_v1,
        validate_canonical_meta_learning_v1,
    )
    from tests.experiments.test_canonical_meta_learning_v1 import _identity, _request, _unit

    receipt, _ = _receipt([2, 3, 1])
    body = receipt["body"]
    units = []
    for role in ("panel_selection", "single_selection"):
        arm = body["arms"][role]
        identity = _identity(strategy_params=arm["parameters"])
        arm["experiment_id"] = derive_experiment_id_v1(identity["identity_digest"])
        units.append(_unit(identity, parameter_region=arm["parameters"], later_outcome=None))
    receipt["id"] = binding_digest_v1(WINDOW_KIND, body)
    request = _request(
        units=units,
        created_at=body["known_at"],
        failure_records=(),
        reality_gap_records=(),
        offline_pair_receipt=receipt,
    )
    record = build_canonical_meta_learning_v1(request)
    validate_canonical_meta_learning_v1(record)
    question = record["questions"][-1]
    assert question["offline_pair_receipt"]["id"] == receipt["id"]
    assert question["research_proposals"][0]["authority"] == "RESEARCH_ONLY"
