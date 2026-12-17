"""End-to-end producer tests for comparison_ssot.v1."""

from __future__ import annotations

import pytest

pytest_plugins = ["tests.meta.comparison_ssot_v1_fixtures"]

from src.meta.learning_loop.comparison_ssot_v1.comparison_offline_producer_v1 import (
    produce_comparison_offline_v1,
)
from src.meta.learning_loop.comparison_ssot_v1.constants import (
    DEFINITION_ARTIFACT_FILENAME,
    RESULT_ARTIFACT_FILENAME,
)
from src.meta.learning_loop.comparison_ssot_v1.io import read_manifest
from src.meta.learning_loop.comparison_ssot_v1.models import ComparisonSsotError
from src.meta.learning_loop.comparison_ssot_v1.validation import (
    validate_definition_manifest_v1,
    validate_result_manifest_v1,
)
from tests.meta.comparison_ssot_v1_fixtures import produce_two_compatible_backtest_inputs


def test_producer_writes_definition_and_result(tmp_path, ssot_durable_output_dir) -> None:
    metric_root = ssot_durable_output_dir / "metrics"
    metric_root.mkdir()
    first, second = produce_two_compatible_backtest_inputs(tmp_path, metric_root)
    result = produce_comparison_offline_v1(
        input_manifest_paths=[first, second],
        output_root=ssot_durable_output_dir / "out",
        ranking_rule_version="NONE_V1",
    )
    assert result.definition_path.name == DEFINITION_ARTIFACT_FILENAME
    assert result.result_path.name == RESULT_ARTIFACT_FILENAME
    validate_definition_manifest_v1(result.definition_manifest)
    validate_result_manifest_v1(result.result_manifest)


def test_producer_idempotent(tmp_path, ssot_durable_output_dir) -> None:
    metric_root = ssot_durable_output_dir / "metrics"
    metric_root.mkdir()
    first, second = produce_two_compatible_backtest_inputs(tmp_path, metric_root)
    out = ssot_durable_output_dir / "out"
    one = produce_comparison_offline_v1(
        input_manifest_paths=[first, second], output_root=out, ranking_rule_version="NONE_V1"
    )
    two = produce_comparison_offline_v1(
        input_manifest_paths=[first, second], output_root=out, ranking_rule_version="NONE_V1"
    )
    assert one.definition_path == two.definition_path
    assert one.result_path == two.result_path


def test_producer_atomic_no_partial_artifacts(
    tmp_path, ssot_durable_output_dir, monkeypatch
) -> None:
    metric_root = ssot_durable_output_dir / "metrics"
    metric_root.mkdir()
    first, second = produce_two_compatible_backtest_inputs(tmp_path, metric_root)
    out = ssot_durable_output_dir / "out"

    def boom(parent, staging, target):
        raise OSError("simulated publish failure")

    monkeypatch.setattr(
        "src.meta.learning_loop.evidence_output_v1._rename_exclusive",
        boom,
    )
    with pytest.raises(ComparisonSsotError, match="publication refused") as caught:
        produce_comparison_offline_v1(
            input_manifest_paths=[first, second], output_root=out, ranking_rule_version="NONE_V1"
        )
    assert isinstance(caught.value.__cause__, OSError)
    assert "simulated publish failure" in str(caught.value.__cause__)
    assert not out.exists() or not any(out.iterdir())


def test_snapshot_digest_consistency(tmp_path, ssot_durable_output_dir) -> None:
    metric_root = ssot_durable_output_dir / "metrics"
    metric_root.mkdir()
    first, second = produce_two_compatible_backtest_inputs(tmp_path, metric_root)
    produced = produce_comparison_offline_v1(
        input_manifest_paths=[first, second],
        output_root=ssot_durable_output_dir / "out",
        ranking_rule_version="NONE_V1",
    )
    for snap in produced.result_manifest["input_snapshots"]:
        assert (
            snap["source_digest"]
            == read_manifest(
                next(
                    p
                    for p in [first, second]
                    if str(read_manifest(p)["comparison_metric_input_id"])
                    == snap["comparison_metric_input_id"]
                )
            )["source_digest"]
        )


def test_unknown_ranking_version_fail_closed(tmp_path, ssot_durable_output_dir) -> None:
    metric_root = ssot_durable_output_dir / "metrics"
    metric_root.mkdir()
    first, second = produce_two_compatible_backtest_inputs(tmp_path, metric_root)
    with pytest.raises(ComparisonSsotError, match="unknown ranking_rule_version"):
        produce_comparison_offline_v1(
            input_manifest_paths=[first, second],
            output_root=ssot_durable_output_dir / "out",
            ranking_rule_version="bad_rule_v9",
        )


def test_reserved_bundle_member_blocks_before_root_creation(
    tmp_path, ssot_durable_output_dir, monkeypatch
):
    metric_root = ssot_durable_output_dir / "metrics"
    metric_root.mkdir()
    first, second = produce_two_compatible_backtest_inputs(tmp_path, metric_root)

    def produce(root):
        return produce_comparison_offline_v1(
            input_manifest_paths=[first, second], output_root=root, ranking_rule_version="NONE_V1"
        )

    valid = produce(ssot_durable_output_dir / "approved")
    missing = ssot_durable_output_dir / "absent"
    monkeypatch.setenv(
        "PEAK_TRADE_CONFIG_PATH", str(missing / valid.output_dir.name / RESULT_ARTIFACT_FILENAME)
    )
    with pytest.raises(ComparisonSsotError, match="Reserved"):
        produce(missing)
    assert not missing.exists()
    # Existing matching content cannot bypass the same reservation on retry.
    monkeypatch.setenv("PEAK_TRADE_CONFIG_PATH", str(valid.result_path))
    with pytest.raises(ComparisonSsotError, match="Reserved"):
        produce(valid.output_dir.parent)
