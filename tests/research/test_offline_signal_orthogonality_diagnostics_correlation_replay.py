"""Exact CPU replay of the signal and factor correlation diagnostics."""

import json

import numpy as np
import pytest

from research.linear_evidence import factor_exposure as factors
from research.linear_evidence import signal_orthogonality as signals


def _reference(names, matrix, threshold):
    """Previous scalar extraction, including order and signed coefficients."""
    raw = np.corrcoef(matrix, rowvar=False)
    raw = np.nan_to_num(raw, nan=0.0, posinf=0.0, neginf=0.0)
    table = {
        left: {right: float(raw[i, j]) for j, right in enumerate(names)}
        for i, left in enumerate(names)
    }
    pairs = []
    for i, left in enumerate(names):
        for right in names[i + 1 :]:
            value = table[left][right]
            if abs(value) >= threshold:
                pairs.append(
                    dict(left=left, right=right, correlation=value, abs_correlation=abs(value))
                )
    pairs.sort(key=lambda pair: (-pair["abs_correlation"], pair["left"], pair["right"]))
    return table, pairs


@pytest.mark.parametrize("width", [2, 7, 32, 65, 66, 129])
@pytest.mark.parametrize("threshold", [0.01, 0.85, 0.999])
def test_unrounded_table_and_ordered_pairs(width, threshold):
    random = np.random.default_rng(width)
    matrix = random.standard_normal((width, 301)).T
    matrix[:, -1] = -matrix[:, 0]
    names = tuple(f"s{i}" for i in reversed(range(width)))
    expected = _reference(names, matrix, threshold)
    table, pairs = signals._correlation_diagnostics(names, matrix, threshold)
    assert json.dumps((table, pairs), allow_nan=False) == json.dumps(expected, allow_nan=False)
    assert signals._pairwise_correlations(names, matrix) == table
    assert signals._redundant_pairs(names, table, threshold) == pairs
    assert all(type(value) is float for row in table.values() for value in row.values())


@pytest.mark.parametrize("extra", [0, 70])
def test_boundary_ties_and_upper_triangle_only(monkeypatch, extra):
    names = ("z", "a", "y", "b")
    limit = 0.85
    below, above = np.nextafter(limit, 0.0), np.nextafter(limit, 1.0)
    raw = np.array(
        [[1, -limit, below, above], [1, 1, limit, -below], [1, 1, 1, -limit], [1, 1, 1, 1]]
    )
    if extra:
        names += tuple(f"extra{i}" for i in range(extra))
        raw = np.pad(raw, ((0, extra), (0, extra)))
    monkeypatch.setattr(signals.np, "corrcoef", lambda matrix, rowvar: raw)
    table, pairs = signals._correlation_diagnostics(names, np.ones((8, len(names))), limit)
    assert table["z"]["y"] == below
    assert table["y"]["z"] == 1
    assert [(p["left"], p["right"], p["correlation"]) for p in pairs] == [
        ("z", "b", above),
        ("a", "y", limit),
        ("y", "b", -limit),
        ("z", "a", -limit),
    ]


def test_single_signal_after_filter_has_no_comparison():
    rows, names = signals.make_deterministic_signal_fixture()
    name = names[-1]
    result = signals.analyze_signal_orthogonality(rows, [name])
    assert result.diagnostics["pairwise_correlation"] == {name: {name: 1.0}}
    assert result.diagnostics["redundant_pairs"] == []
    assert result.status == "DIAGNOSTIC_ONLY"
    assert result.authority_effect == result.runtime_effect == "NONE"
    constant = [dict(row, flat=3.0) for row in rows]
    scope = signals.build_signal_orthogonality_scope_artifacts_v0(
        constant, [name, "flat"], fixture_truth_pack_used=True
    )
    assert scope["evidence"]["diagnostics"]["redundant_pairs"] == []
    assert scope["evidence"]["feature_names"] == [name]
    blocked = signals.analyze_signal_orthogonality(constant, ["flat"])
    assert not blocked.diagnostics["computed"]
    assert blocked.diagnostics["pairwise_correlation"] == {}


@pytest.mark.parametrize("missing", [False, True])
def test_complete_evidence_matches_scalar_reader(monkeypatch, missing):
    rows, names = signals.make_deterministic_signal_fixture()
    if missing:
        rows[0][names[0]] = None
        rows[1][names[1]] = float("nan")
    records = factors.make_deterministic_factor_exposure_fixture()

    def evidence():
        signal = signals.analyze_signal_orthogonality(rows[::-1], names[::-1])
        factor = factors.fit_factor_exposure(records, fixture_scaffold=True)
        assert signal.diagnostics["computed"] and factor.diagnostics["computed"]
        if missing:
            assert signal.row_count_after_filter == len(rows) - 2
        return json.dumps([signals.evidence_to_dict(signal), factor.to_dict()])

    actual = evidence()
    monkeypatch.setattr(signals, "_correlation_diagnostics", _reference)
    monkeypatch.setattr(factors, "_correlation_diagnostics", _reference)
    assert actual == evidence()
