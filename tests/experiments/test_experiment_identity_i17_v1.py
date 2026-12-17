"""I17. Test semantic validation beyond the outer seals, including real SL02 readback."""

import json

import pytest

from src.experiments import canonical_experiment_identity_v1 as identity
from src.experiments import canonical_experiment_memory_v1 as memory
from src.experiments.canonical_experiment_memory_store_v1 import CanonicalExperimentMemoryStoreV1
from tests.experiments.test_canonical_experiment_identity_v1 import _request
from tests.experiments.test_canonical_experiment_memory_v1 import _request as memory_request


def original():
    return memory.canonical_record_payload(
        identity.build_canonical_experiment_identity_v1(_request())
    )


def reseal(record):
    body = {k: v for k, v in record.items() if k not in ("integrity", "identity_digest")}
    body["identity_digest"] = identity.domain_separated_digest("identity", body)
    body["integrity"] = {"content_sha256": identity.compute_content_sha256(body)}
    return body


def test_same_contract_and_existing_id():
    record = original()
    assert len(record) == 38
    assert (
        record["identity_digest"]
        == "8cdcdc7554509820e6e01f74775f7eb926ca63439f027f74ef66a3139078422a"
    )
    identity.validate_canonical_experiment_identity_v1(json.loads(json.dumps(record)))


@pytest.mark.parametrize("key", sorted(original()))
def test_each_missing_field_is_refused_by_memory(key):
    record = original()
    del record[key]
    if key not in ("integrity", "identity_digest"):
        record = reseal(record)
    with pytest.raises(memory.ExperimentMemoryValidationError, match="Phase 1"):
        memory.build_canonical_experiment_memory_record_v1(
            memory_request(original(), experiment_identity=record)
        )


@pytest.mark.parametrize("field", [k for k in original() if k.endswith("_digest")])
def test_malformed_digest_with_trailing_newline(field):
    record = original()
    record[field] += "\n"
    with pytest.raises(identity.CanonicalExperimentIdentityError):
        identity.validate_canonical_experiment_identity_v1(
            record if field == "identity_digest" else reseal(record)
        )


@pytest.mark.parametrize(
    "key,value",
    [
        ("unexpected", True),
        ("git_sha", int("1" * 40)),
        ("seed", False),
        ("parent_lineage", {"kind": "ROOT"}),
        ("parent_lineage", {"kind": "ROOT", "parent_lineage_ref": None, "more": True}),
        ("parent_lineage", {"kind": "PARENT_BOUND", "parent_lineage_ref": "unavailable"}),
        ("environment", {"identity_schema_version": identity.SCHEMA_VERSION}),
        ("environment", dict(original()["environment"], python_version="3.12")),
        ("environment", dict(original()["environment"], hostname="test")),
        ("environment", dict(original()["environment"], identity_schema_version="foreign")),
        ("environment_digest", "1" * 64),
        ("strategy_identity", "other"),
        ("strategy_identity_digest", "1" * 64),
        ("learning_may_research_core_logic_changes", 1),
        ("digest_algorithm", "other"),
        *[(name + "_model_digest", "a" * 64) for name in ("fee", "slippage", "funding", "cost")],
        *[(name + "_digest", "a" * 64) for name in identity._TRADING_DECISION_CORE_COMPONENTS],
    ],
)
def test_resealed_but_inconsistent(key, value):
    with pytest.raises(identity.CanonicalExperimentIdentityError):
        identity.validate_canonical_experiment_identity_v1(reseal(dict(original(), **{key: value})))


def test_integrity_is_an_exact_envelope():
    record = original()
    record["integrity"]["extra"] = True
    with pytest.raises(identity.CanonicalExperimentIdentityError):
        identity.validate_canonical_experiment_identity_v1(record)


def test_mapping_keys_cannot_collapse():
    with pytest.raises(identity.CanonicalExperimentIdentityError):
        identity.build_canonical_experiment_identity_v1(_request(strategy_params={1: 5, "1": 6}))


def test_store_cold_read_refuses_resealed_inconsistent_strategy(tmp_path):
    store = CanonicalExperimentMemoryStoreV1(tmp_path)
    row = memory.build_canonical_experiment_memory_record_v1(memory_request())
    eid = row["experiment_id"]
    store.append(row)
    other = CanonicalExperimentMemoryStoreV1(tmp_path)
    assert other.get(eid) == row
    path = store._record_path(eid)
    saved = json.loads(path.read_bytes())
    changed = reseal(dict(saved["experiment_identity"], strategy_identity="other"))
    saved["experiment_identity"] = changed
    saved.pop("integrity")
    saved["integrity"] = {"content_sha256": identity.compute_content_sha256(saved)}
    path.write_text(json.dumps(saved))
    with pytest.raises(memory.ExperimentMemoryValidationError, match="strategy_identity_digest"):
        other.get(eid)
