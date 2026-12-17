"""I18. Resolve real persisted ancestors, not a self-reported list of IDs."""

import pytest

from src.experiments import canonical_experiment_memory_v1 as memory
from src.experiments.canonical_experiment_memory_store_v1 import CanonicalExperimentMemoryStoreV1
from tests.experiments.test_canonical_experiment_memory_v1 import _identity, _request


def make(seed, *, parent=None, ancestors=None, at="2026-01-01T00:00:00Z", **identity):
    values = {"parent_lineage_ref": parent, **identity}
    return memory.build_canonical_experiment_memory_record_v1(
        _request(
            _identity(seed=seed, **values),
            parent_experiment=parent,
            lineage_ancestors=ancestors,
            created_at=at,
        )
    )


def test_append_and_cold_read_full_chain(tmp_path):
    store = CanonicalExperimentMemoryStoreV1(tmp_path)
    root = store.append(make(1))["experiment_id"]
    child = store.append(make(2, parent=root))["experiment_id"]
    final = make(3, parent=child, ancestors=[child, root])
    leaf = store.append(final)["experiment_id"]
    reopened = CanonicalExperimentMemoryStoreV1(tmp_path)
    assert reopened.append(final) == reopened.get(leaf) == final
    store._record_path(root).unlink()
    for read in (lambda: reopened.get(leaf), lambda: store.append(final), reopened.list_metadata):
        with pytest.raises(memory.ExperimentMemoryValidationError, match="not found"):
            read()


def test_unresolved_child_leaves_no_directory(tmp_path):
    store = CanonicalExperimentMemoryStoreV1(tmp_path)
    with pytest.raises(memory.ExperimentMemoryValidationError, match="not found"):
        store.append(make(1, parent="a" * 64))
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("fault", ["truncated", "swapped", "disagrees", "unbound"])
def test_claimed_ancestors_must_match_parent(tmp_path, fault):
    store = CanonicalExperimentMemoryStoreV1(tmp_path)
    root, other = [store.append(make(i))["experiment_id"] for i in [1, 2]]
    parent = store.append(make(3, parent=root))["experiment_id"]
    ancestors = {"truncated": [parent], "swapped": [parent, other]}.get(fault, [parent, root])
    child = make(
        4,
        parent=parent,
        ancestors=ancestors,
        parent_lineage_ref={"unbound": None, "disagrees": other}.get(fault, parent),
    )
    with pytest.raises(memory.ExperimentMemoryValidationError, match="ancestry|bind parent"):
        store.append(child)
    assert not (tmp_path / child["experiment_id"]).exists()


@pytest.mark.parametrize("alias", ["file", "directory", "hardlink"])
def test_redirected_parent_cannot_supply_history(tmp_path, alias):
    store = CanonicalExperimentMemoryStoreV1(tmp_path)
    root = store.append(make(1))["experiment_id"]
    path = store._record_path(root)
    if alias == "hardlink":
        (tmp_path / "alias").hardlink_to(path)
    else:
        if alias == "directory":
            path = path.parent
        target = path.rename(tmp_path / "other")
        path.symlink_to(target)
    with pytest.raises(memory.ExperimentMemoryValidationError, match="linked"):
        store.append(make(2, parent=root))


def test_nanosecond_order_no_rounding(tmp_path):
    store = CanonicalExperimentMemoryStoreV1(tmp_path)
    root = store.append(make(1, at="2026-01-01T00:00:00.100000001Z"))["experiment_id"]
    with pytest.raises(memory.ExperimentMemoryValidationError, match="after"):
        store.append(make(2, parent=root, at="2026-01-01T00:00:00.1Z"))
    assert store.append(make(3, parent=root, at="2026-01-01T00:00:00.100000002Z"))


@pytest.mark.parametrize("stamp", ["2026-02-31T12:15:00Z", "2026-12-01T24:00:00Z"])
def test_invalid_calendar_time(stamp):
    with pytest.raises(memory.ExperimentMemoryValidationError, match="calendar"):
        make(1, at=stamp)


def test_external_parent_is_not_a_claim_of_experiment_ancestry(tmp_path):
    store = CanonicalExperimentMemoryStoreV1(tmp_path)
    for i, ref in enumerate(("ddo-learning-evidence:sha256:" + "a" * 64, "b" * 64)):
        item = store.append(make(i, parent_lineage_ref=ref))
        assert item["lineage"]["kind"] == "ROOT"
        assert item["experiment_identity"]["parent_lineage"]["parent_lineage_ref"] == ref


@pytest.mark.parametrize(
    "field", ["parent_experiment", "rejection_reason", "supersedes_experiment_id", "artifacts"]
)
def test_resealed_missing_reference(field):
    item = memory.canonical_record_payload(make(1))
    item.pop("integrity")
    if field == "artifacts":
        item[field][0]["ref"] += " "
    else:
        del item[field]
    item["integrity"] = {"content_sha256": memory.compute_content_sha256(item)}
    with pytest.raises(memory.ExperimentMemoryValidationError):
        memory.validate_canonical_experiment_memory_record_v1(item)
