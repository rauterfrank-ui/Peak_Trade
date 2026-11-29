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
