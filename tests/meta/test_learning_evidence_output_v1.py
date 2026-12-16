"""Directory ownership and failure handling at the lineage archive boundary."""

import pytest

from src.meta.learning_loop import learning_output_v1
from src.meta.learning_loop.evidence_output_v1 import stage_evidence


@pytest.mark.parametrize("protected", ["config", "runtime", ".git", "src", "scripts"])
def test_refuse_system_destinations(tmp_path, monkeypatch, protected):
    monkeypatch.setattr(learning_output_v1, "_CHECKOUT", tmp_path)
    parent = tmp_path / protected
    parent.mkdir()
    with pytest.raises(ValueError, match="system directory"):
        with stage_evidence(parent / ".staging", parent / "final", ValueError):
            pytest.fail("unexpected write access")
    assert not list(parent.iterdir())


def test_refuse_redirected_archive_parent(tmp_path):
    parent = tmp_path / "archive"
    parent.symlink_to(tmp_path, target_is_directory=True)
    with pytest.raises(ValueError, match="Redirected"):
        with stage_evidence(parent / ".staging", parent / "final", ValueError):
            pytest.fail("unexpected write access")
    assert list(tmp_path.iterdir()) == [parent]


def test_refuse_another_checkout_config(tmp_path):
    root = tmp_path / "another"
    root.mkdir()
    (root / ".git").touch()
    parent = root / "CONFIG"
    parent.mkdir()
    with pytest.raises(ValueError, match="system directory"):
        with stage_evidence(parent / ".staging", parent / "final", ValueError):
            pytest.fail("unexpected write access")
    assert not list(parent.iterdir())


def test_staging_collision_preserves_earlier_writer(tmp_path):
    stage = tmp_path / ".staging"
    stage.mkdir()
    (stage / "owner").write_bytes(b"keep")
    with pytest.raises(ValueError, match="collision"):
        with stage_evidence(stage, tmp_path / "target", ValueError):
            pytest.fail("unexpected write access")
    assert (stage / "owner").read_bytes() == b"keep"


def test_failed_build_cleans_own_staging_and_keeps_other_result(tmp_path):
    stage = tmp_path / ".staging"
    target = tmp_path / "target"
    with pytest.raises(RuntimeError, match="failed build"):
        with stage_evidence(stage, target, ValueError):
            (stage / "partial").write_bytes(b"mine")
            target.mkdir()
            (target / "other").write_bytes(b"keep")
            raise RuntimeError("failed build")
    assert not stage.exists()
    assert (target / "other").read_bytes() == b"keep"


def test_readback_failure_does_not_remove_new_occupant(tmp_path):
    stage = tmp_path / ".staging"
    target = tmp_path / "target"
    with pytest.raises(ValueError, match="unconfirmed"):
        with stage_evidence(stage, target, ValueError) as publish:
            publish()
            target.rename(tmp_path / "saved")
            target.mkdir()
            (target / "other").write_bytes(b"keep")
    assert (target / "other").read_bytes() == b"keep"
