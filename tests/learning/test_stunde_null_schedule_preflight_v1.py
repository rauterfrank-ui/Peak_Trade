"""Read-only preflight and private capacity ledger. No launch, network or assignment."""

import json
import pytest

from scripts.ops import offline_schedule_operations_v1 as ops
from scripts.ops import offline_schedule_preflight_v1 as pre


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    root = tmp_path.resolve() / "meter"
    root.mkdir(mode=0o700)
    plan = dict(volumes={str(root.stat().st_dev): 12345})
    monkeypatch.setattr(
        pre,
        "dormant",
        lambda reference, veto: (plan, lambda: pre.check(veto() is False, "PRE_VETO")),
    )
    monkeypatch.setattr(pre, "_budget", lambda: root)
    monkeypatch.setattr(
        pre.storage.ledger.store,
        "capacity",
        lambda path, planned: dict(
            status="OK",
            planned_bytes=planned,
            memory_pressure="NORMAL",
            cpu_busy=False,
            load_per_cpu=[0, 0, 0],
        ),
    )
    return root


def test_private_reservation_excludes_second_and_releases_on_error(isolated):
    stop = [False]
    with pytest.raises(ValueError, match="PRE_VETO"):
        with pre.reservation(reference="a" * 64, veto=lambda: stop[0]) as (row, poll):
            assert row["authority"] == "NONE" and "grant" not in row
            assert poll()["planned_bytes"] == 12345
            assert list(pre.storage.ledger._committed(isolated)[0]) == [row["key"]]
            with pytest.raises(BlockingIOError):
                with pre.reservation(reference="a" * 64, veto=lambda: False):
                    pytest.fail("double reservation")
            stop[0] = True
            poll()
    assert pre.storage.ledger._committed(isolated)[0] == {}
    assert json.loads((isolated / "allocations.json").read_bytes()) == {}


def test_abandoned_charge_is_not_released(isolated):
    device = str(isolated.stat().st_dev)
    charge = dict(binding="b" * 64, bytes={device: 555})
    ledger = pre.storage.ledger
    assert (
        ledger._inspect(isolated, {device: isolated}, "a" * 64, charge, commit=True, extra={})
        == "OK"
    )
    with pytest.raises(ValueError, match="PRE_UNCLOSED"):
        with pre.reservation(reference="c" * 64, veto=lambda: False):
            pytest.fail("overwrote a prior charge")
    assert ledger._committed(isolated)[0] == {"a" * 64: charge}


def test_refuse_alias(isolated):
    (isolated / "exclusive").symlink_to(isolated, target_is_directory=True)
    with pytest.raises(ValueError, match="STORAGE_PATH"):
        with pre.reservation(reference="a" * 64, veto=lambda: False):
            pytest.fail("alias")


@pytest.mark.parametrize("method", ["preflight", "preflight_cycle"])
def test_no_operational_context(method):
    with pytest.raises(ValueError, match="PRE_SCOPE"):
        getattr(ops.Operations(lambda: False, custody=ops.Custody({}, "unused")), method)()
    with pytest.raises(ValueError, match="OPERATIONS_VETO"):
        getattr(ops.Operations(lambda: True), method)()


def test_no_unanchored_template_or_delegated_authority(monkeypatch):
    monkeypatch.setattr(pre, "dormant", lambda *a: ({"evidence": {}}, lambda: False))
    with pytest.raises(ValueError, match="PRE_REFERENCE"):
        ops.Operations(lambda: False).preflight_cycle(
            reference=None,
            frozen=b"{}",
            start_ns=None,
            templates=None,
            specimens=None,
            mount=None,
            volume_uuid=None,
        )


def test_tampered_observation_rejected_before_public_read(monkeypatch):
    monkeypatch.setattr(pre, "dormant", lambda *a: ({}, lambda: False))
    with pytest.raises(ValueError):
        pre.acquire(
            pre.s.sealed({}), trusted="0" * 64, reference="", veto=lambda: False, limiter=None
        )


@pytest.mark.parametrize("fault", ["changed", "duplicate", "ordered", "empty"])
def test_catalogue_schema(monkeypatch, fault):
    plan = {"reference_universe": "x"}
    monkeypatch.setattr(pre, "dormant", lambda *a: (plan, lambda: False))
    monkeypatch.setattr(pre.inspector, "_days", lambda *a: [dict(open_ns=i) for i in range(5)])
    templates = [
        dict(plan=dict(study=dict(qualification=dict(days={str(i): {}})))) for i in range(5)
    ]

    def sample(kind):
        raw = '{"code":"0","data":[]}'
        return dict(
            url="instruments?instType=" + kind,
            raw=raw,
            sent=1,
            received=2,
            sha256=pre.hashlib.sha256(raw.encode()).hexdigest(),
        )

    pairs = [[sample("SWAP"), sample("FUTURES")] for _ in range(5)]
    if fault == "changed":
        pairs[0][0]["raw"] += " "
    if fault == "ordered":
        pairs[0].reverse()
    if fault == "empty":
        pairs.pop()
    with pytest.raises(ValueError, match="PRE_(DAYS|CATALOGUE)"):
        pre.prepare_days(
            reference="",
            start_ns=1,
            known_ns=2**62,
            templates=templates,
            catalogues=pairs,
            veto=lambda: False,
        )
