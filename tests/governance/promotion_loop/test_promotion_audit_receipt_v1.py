"""The promotion verdict and proof of its audit entry have separate meanings."""

import hashlib
import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from src.governance.promotion_loop import (
    DecisionStatus,
    PromotionCandidate,
    SafetyConfig,
    filter_candidates_for_live,
    load_safety_config_from_toml,
)
from src.meta.learning_loop.models import ConfigPatch, PatchStatus

LOG = Path("reports/promotion_audit/promotion_audit.jsonl")


@pytest.fixture
def checkout(tmp_path, monkeypatch):
    root = tmp_path / "checkout"
    root.mkdir()
    monkeypatch.chdir(root)
    monkeypatch.setattr("src.meta.learning_loop.learning_output_v1._CHECKOUT", root)
    return root


def _judge(key="case", *, eligible=False, target="research.window", value=8, config=None):
    patch = ConfigPatch(
        id=key,
        target=target,
        old_value=3,
        new_value=value,
        status=PatchStatus.APPLIED_OFFLINE,
        source_experiment_id="experiment-1",
    )
    candidate = PromotionCandidate(patch, eligible_for_live=eligible)
    return filter_candidates_for_live([candidate], safety_config=config or SafetyConfig())[0]


def _verify(decision):
    receipt = decision.audit_receipt
    assert receipt is not None
    assert receipt.path == str(LOG)
    with LOG.open("rb") as stream:
        stream.seek(receipt.offset_bytes)
        line = stream.readline()
    assert line.endswith(b"\n")
    assert len(line) == receipt.length_bytes
    assert hashlib.sha256(line).hexdigest() == receipt.sha256
    row = json.loads(line)
    assert row["patch_id"] == decision.candidate.patch.id
    assert row["decision_status"] == decision.status.value
    assert row["decision_reasons"] == decision.reasons
    assert row["safety_flags"] == decision.candidate.safety_flags
    assert row["source_experiment_id"] == "experiment-1"
    return receipt


def test_each_verdict_points_to_its_own_line_after_later_decisions(checkout):
    decisions = [
        _judge(),
        _judge(eligible=True),
        _judge(eligible=True, config=SafetyConfig(blacklist_targets=["research"])),
        _judge(eligible=True, target="portfolio.leverage", value=4.0),
    ]
    assert [d.status for d in decisions] == [
        DecisionStatus.REJECTED_BY_POLICY,
        DecisionStatus.ACCEPTED_FOR_PROPOSAL,
        DecisionStatus.REJECTED_BY_POLICY,
        DecisionStatus.REJECTED_BY_SANITY_CHECK,
    ]
    offset = 0
    for decision in decisions:
        receipt = _verify(decision)
        assert receipt.offset_bytes == offset
        offset += receipt.length_bytes
    assert LOG.stat().st_size == offset
    assert not Path("config").exists()


@pytest.mark.parametrize("kind", ["file", "directory", "hardlink", "explicit", "cwd", "toml"])
def test_redirected_audit_leaves_foreign_data_and_verdict_untouched(
    checkout, tmp_path, monkeypatch, capsys, kind
):
    other = tmp_path / "other"
    marker = other / LOG
    marker.parent.mkdir(parents=True)
    marker.write_bytes(b'{"prior": true}\n')
    config = SafetyConfig()
    if kind == "file":
        LOG.parent.mkdir(parents=True)
        LOG.symlink_to(marker)
    elif kind == "directory":
        Path("reports").symlink_to(other / "reports", target_is_directory=True)
    elif kind == "hardlink":
        LOG.parent.mkdir(parents=True)
        os.link(marker, LOG)
    elif kind == "explicit":
        config = SafetyConfig(audit_log_path=marker)
    elif kind == "cwd":
        monkeypatch.chdir(other)
    else:
        source = checkout / "policy.toml"
        source.write_text(f'[promotion_loop.governance]\naudit_log_path = "{marker}"\n')
        config = load_safety_config_from_toml(source)
    decision = _judge(config=config)
    assert decision.status is DecisionStatus.REJECTED_BY_POLICY
    assert marker.read_bytes() == b'{"prior": true}\n'
    assert decision.audit_receipt is None
    assert "WARNING" in capsys.readouterr().out
    if kind in ("explicit", "cwd", "toml"):
        assert not (checkout / LOG).exists()


def test_partial_prior_entry_is_preserved_and_no_receipt_is_issued(checkout):
    LOG.parent.mkdir(parents=True)
    LOG.write_bytes(b'{"incomplete":')
    decision = _judge()
    assert LOG.read_bytes() == b'{"incomplete":'
    assert decision.audit_receipt is None
    assert decision.status is DecisionStatus.REJECTED_BY_POLICY


@pytest.mark.parametrize("foreign", [b'{"other":true}\n', b"[]\n", b"unrelated\n", b"\n"])
def test_newline_alone_does_not_make_an_existing_file_an_audit(checkout, foreign):
    LOG.parent.mkdir(parents=True)
    LOG.write_bytes(foreign)
    decision = _judge()
    assert LOG.read_bytes() == foreign
    assert decision.audit_receipt is None
    assert decision.status is DecisionStatus.REJECTED_BY_POLICY


def test_mixed_audit_boundaries_are_not_extended(checkout):
    _verify(_judge())
    row = LOG.read_bytes()
    foreign = b'{"other":true}\n'
    for existing in (foreign + row, row + foreign):
        LOG.write_bytes(existing)
        assert _judge().audit_receipt is None
        assert LOG.read_bytes() == existing


def test_variable_length_audit_line_survives_reopen_and_later_append(checkout):
    from io import DEFAULT_BUFFER_SIZE

    records = [_judge("first"), _judge("middle"), _judge("x" * (2 * DEFAULT_BUFFER_SIZE))]
    records.append(_judge("last"))
    assert len(LOG.read_bytes().splitlines()) == len(records)
    for decision in records:
        _verify(decision)


def test_readback_failure_is_visible_even_if_a_line_exists(checkout, monkeypatch, capsys):
    monkeypatch.setattr(os, "pread", lambda *args: b"bad readback")
    decision = _judge()
    assert LOG.is_file()
    assert decision.audit_receipt is None
    assert decision.status is DecisionStatus.REJECTED_BY_POLICY
    assert "WARNING" in capsys.readouterr().out


def test_concurrent_rejections_can_be_read_back_independently(checkout):
    with ThreadPoolExecutor(max_workers=4) as pool:
        decisions = list(pool.map(_judge, [f"case-{i}" for i in range(12)]))
    receipts = [_verify(d) for d in decisions]
    assert len({r.offset_bytes for r in receipts}) == len(decisions)
    assert len(LOG.read_bytes().splitlines()) == len(decisions)


@pytest.mark.parametrize("existing", [False, True])
def test_switch_collision_never_appends_or_confirms_audit(checkout, monkeypatch, existing):
    if existing:
        _verify(_judge("prior"))
    before = LOG.read_bytes() if existing else None
    monkeypatch.setenv("PEAK_KILL_SWITCH_STATE_PATH", str(LOG))
    for _ in range(2):
        decision = _judge()
        assert decision.audit_receipt is None
        assert (LOG.read_bytes() if LOG.exists() else None) == before
