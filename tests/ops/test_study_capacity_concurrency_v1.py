"""Concurrent Paper 5 publication and capacity accounting on disposable real files."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import os
from pathlib import Path
from threading import Event

import pytest

from src.experiments import double_play_study_originals_v2 as originals
from src.experiments import double_play_study_peer_v1 as peer
from src.ops.bounded_peaktrade_system_composition_v1 import slot5_originals_v2 as writer
from src.ops.full_core_live_path_composition_root_v1.natural_enter_cross_session_outcome_closure_v1 import (
    retention_v1 as retention,
)
from tests.ops import _study_delivery_workers_v3 as workers
from tests.ops import test_double_play_study_frame_v4 as frame
from tests.ops.test_double_play_study_originals_v2 import (
    approved,  # noqa: F401
    env,  # noqa: F401
    job,  # noqa: F401
    local,  # noqa: F401
    matching_contract_grid,  # noqa: F401
    policy,
    poll,  # noqa: F401
    queued_job,  # noqa: F401
)


class Files:
    def __init__(self, **ops):
        self.__dict__.update(ops)

    def __getattr__(self, name):
        return getattr(os, name)


@pytest.fixture
def tree(tmp_path):
    root = tmp_path.resolve() / "scheduled-124-s5"
    inputs = root.with_name(root.name + "-inputs")
    capture = root / "public" / ("3" * 32)
    inputs.mkdir()
    capture.mkdir(parents=True)
    return root, inputs, capture


@contextmanager
def publishing(target, data, *, linked=False, replace_at=None, after_replace=None):
    """Pause the real writer until scandir sees the staging entry."""
    assert replace_at in (None, "initial", "refresh") and not (linked and replace_at)
    ready, resume = Event(), Event()
    scans = []
    temporary = []

    def publish(src, dst):
        assert dst == target
        temporary.append(Path(src))
        before = temporary[0].stat()
        if linked:
            os.link(src, dst)
        ready.set()
        assert resume.wait(8)
        if replace_at:
            os.replace(src, dst)
            assert os.path.samestat(before, target.stat())
            if after_replace:
                after_replace()
        elif not linked:
            os.link(src, dst)

    @contextmanager
    def scan(folder):
        scans.append(Path(folder))
        with os.scandir(folder) as entries:

            def rows():
                for entry in entries:
                    moving = Path(entry.path) == temporary[0] and not linked
                    if moving and replace_at != "refresh":
                        finish()
                    yield entry
                    if moving and replace_at == "refresh":
                        finish()

            try:
                yield rows()
            finally:
                if linked and Path(folder) == target.parent:
                    resume.set()
                    future.result(timeout=8)

    with pytest.MonkeyPatch.context() as patch, ThreadPoolExecutor(max_workers=1) as pool:

        def finish():
            resume.set()
            future.result(timeout=8)
            assert not temporary[0].exists()

        patch.setattr(originals, "os", Files(scandir=scan))
        if replace_at:
            patch.setattr(retention, "os", Files(replace=publish))
            future = pool.submit(retention.durable_bytes_v1, target, data)
        else:
            patch.setattr(writer, "os", Files(link=publish))
            future = pool.submit(writer.publish_once, target, data)
        try:
            assert ready.wait(8)
            yield scans
        finally:
            resume.set()
            future.result(timeout=8)
    assert target.read_bytes() == data and target.stat().st_nlink == 1


@pytest.mark.parametrize("linked", [False, True])
def test_publication_recounts_every_capture(tree, linked):
    root, inputs, capture = tree
    with publishing(capture / "receipts.json", b"[]", linked=linked) as scans:
        originals.check_capacity(root, policy())
        assert scans.count(inputs) == scans.count(capture) == 2


@pytest.mark.parametrize("stage", ["initial", "refresh"])
@pytest.mark.parametrize("name", ["result.json", "funding-result.json"])
def test_replace_recounts_before_reserving(tree, monkeypatch, stage, name):
    root, inputs, capture = tree
    target = capture / name
    reservations = []

    def reserve(directory, *, planned):
        assert target.read_bytes() == b"{}"
        reservations.append((directory, planned, scans.count(inputs), scans.count(capture)))

    monkeypatch.setattr(originals.store, "require_capacity", reserve)
    with publishing(target, b"{}", replace_at=stage) as scans:
        originals.check_capacity(root, policy())
    assert reservations == [(root, policy()["originals"]["capture_bytes"], 2, 2)]


@pytest.mark.parametrize("stage", ["initial", "refresh"])
def test_replace_cannot_hide_overflow_on_retry(tree, monkeypatch, stage):
    root, inputs, capture = tree

    def add_result():
        (capture / "result.json").write_bytes(bytes(524289))

    monkeypatch.setattr(originals.store, "require_capacity", lambda *a, **k: pytest.fail("reserve"))
    with publishing(
        capture / "funding-result.json", b"{}", replace_at=stage, after_replace=add_result
    ) as scans:
        with pytest.raises(ValueError, match="STUDY_ORIGINAL_CAPTURE_BYTES"):
            originals.check_capacity(root, policy())
        assert scans.count(inputs) == scans.count(capture) == 2


def test_new_final_is_charged_on_retry(tree):
    root, _, capture = tree
    with publishing(capture / "receipts.json", bytes(524289)):
        with pytest.raises(ValueError, match="STUDY_ORIGINAL_CAPTURE_BYTES"):
            originals.check_capacity(root, policy())


def _review_during_publication():
    """Run in the separate offline key holder. Only schedule one filesystem interleaving."""
    check = originals.check_capacity
    calls = []

    def observe(root, program):
        calls.append(root)
        if len(calls) != 1:
            return check(root, program)
        partial = root / "public" / ("f" * 32)
        partial.mkdir()
        with publishing(partial / "receipts.json", b"[]") as scans:
            check(root, program)
            assert scans.count(partial) == 2
        with publishing(partial / "funding-result.json", b"{}", replace_at="refresh") as scans:
            check(root, program)
            assert scans.count(partial) == 2

    originals.check_capacity = observe
    workers.serve("reviewer")
    assert len(calls) > 1


@pytest.mark.usefixtures("n1_path_reservation", "matching_contract_grid")
def test_reviewer_continues_to_register(tmp_path, monkeypatch, poll, local):  # noqa: F811
    command = workers.command
    injected = []

    def start(entry):
        args = command(entry)
        if entry == "serve('reviewer')":
            injected.append(entry)
            args[-1] = (
                f"from {__name__} import _review_during_publication; _review_during_publication()"
            )
        return args

    monkeypatch.setattr(workers, "command", start)
    frame.delivery.run_delivery(tmp_path, monkeypatch, poll, local, "compact", frame.Autonomous)
    assert injected == ["serve('reviewer')"]


@pytest.mark.parametrize(
    "name",
    [
        "receipts.json",
        "tmp.json",
        "tmppending",
        ".publish-a0_bcdef",
        ".publish-a0_bcdef.json",
        "result.json",
        "funding-result.json",
    ],
)
def test_disappearance_without_publication_stops(tree, monkeypatch, name):
    root, _, capture = tree
    path = capture / name
    path.write_bytes(b"lost")
    # An unrelated final file in the same folder is not a publication witness.
    (capture / "other.json").write_bytes(b"other")

    @contextmanager
    def scan(folder):
        with os.scandir(folder) as entries:

            def rows():
                for entry in entries:
                    if Path(entry.path) == path:
                        path.unlink()
                    yield entry

            yield rows()

    monkeypatch.setattr(originals, "os", Files(scandir=scan))
    error = FileNotFoundError if name.endswith(".json") else ValueError
    with pytest.raises(error, match="STORAGE_PUBLICATION" if error is ValueError else name):
        originals.check_capacity(root, policy())


@pytest.mark.parametrize(
    "name, destination, error",
    [
        (".publish-a0_bcdef", "other_folder", ValueError),
        (".publish-a0_bcdef", "non_json", ValueError),
        (".publish-short", "same_folder", FileNotFoundError),
        (".publish-a0_bcdef.json", "same_folder", FileNotFoundError),
        (".publish-a0_bcde!", "same_folder", FileNotFoundError),
    ],
)
def test_only_writer_staging_to_local_json_can_settle(tree, monkeypatch, name, destination, error):
    root, inputs, capture = tree
    path = capture / name
    path.write_bytes(b"{}")
    folder = inputs if destination == "other_folder" else capture
    target = folder / ("partial" if destination == "non_json" else "result.json")

    @contextmanager
    def scan(directory):
        with os.scandir(directory) as entries:

            def rows():
                for entry in entries:
                    if Path(entry.path) == path:
                        os.replace(path, target)
                    yield entry

            yield rows()

    monkeypatch.setattr(originals, "os", Files(scandir=scan))
    with pytest.raises(error, match="STORAGE_PUBLICATION" if error is ValueError else name):
        originals.check_capacity(root, policy())
    assert target.exists()


@pytest.mark.parametrize("kind", ["file_link", "dir_link", "hardlink", "fifo"])
def test_unsafe_entry_stops(tree, kind):
    root, inputs, capture = tree
    target = capture / "tmpstage"
    source = inputs / "source.json"
    source.write_bytes(b"[]")
    if kind == "hardlink":
        os.link(source, target)
    elif kind == "fifo":
        os.mkfifo(target)
    else:
        target.symlink_to(inputs if kind == "dir_link" else source)
    with pytest.raises(ValueError, match="STUDY_ORIGINAL_STORAGE"):
        originals.check_capacity(root, policy())


def test_partial_and_staging_bytes_are_charged_at_disk_or_logical_size(tree):
    root, _, capture = tree
    stale = capture / "stale-get"
    stale.mkdir()
    with (stale / "tmpunfinished").open("wb") as stream:
        stream.truncate(45000)
    (capture / "result.json").write_bytes(b"[]")
    total = sum(
        max(f.stat().st_blocks * 512, f.stat().st_size) for f in capture.rglob("*") if f.is_file()
    )
    originals.check_capacity(root, policy(capture_bytes=total))
    with pytest.raises(ValueError, match="CAPTURE_BYTES"):
        originals.check_capacity(root, policy(capture_bytes=total - 1))


@pytest.mark.parametrize("where", ["first", "additional", "nested", "inputs"])
def test_addition_after_enumeration_is_charged(tree, monkeypatch, where):
    root, inputs, capture = tree
    watched = inputs
    if where == "first":
        capture.rmdir()
        capture.parent.rmdir()
    elif where == "nested":
        watched = capture / "stale-get"
        watched.mkdir()

    @contextmanager
    def scan(folder):
        with os.scandir(folder) as entries:
            yield entries
        if Path(folder) == watched:
            if where in ("first", "additional"):
                (root / "public" / ("4" * 32)).mkdir(parents=True, exist_ok=True)
            else:
                (watched / "partial").write_bytes(bytes(524289))

    monkeypatch.setattr(originals, "os", Files(scandir=scan))
    count = 1 if where == "first" else 2
    reason = "CAPTURES" if where in ("first", "additional") else "CAPTURE_BYTES"
    with pytest.raises(ValueError, match=reason):
        originals.check_capacity(root, policy(captures=count, events=1))


@pytest.mark.parametrize("stop", ["passes", "time", "peer", "denied"])
def test_unstable_tree_and_io_errors_never_reach_reserve(tree, monkeypatch, stop):
    root, inputs, _ = tree
    calls = []

    @contextmanager
    def scan(folder):
        if Path(folder) == inputs:
            calls.append(folder)
            if stop == "denied":
                raise PermissionError("denied")
            (inputs / str(len(calls))).touch()
        with os.scandir(folder) as entries:
            yield entries

    monkeypatch.setattr(originals, "os", Files(scandir=scan))
    monkeypatch.setattr(
        originals.store, "require_capacity", lambda *a, **k: pytest.fail("unstable")
    )
    monkeypatch.setattr(peer, "monotonic", lambda: int(stop == "peer" and bool(calls)))
    ticks = iter([0.0, originals._CAPACITY_RETRY_SECONDS])
    monkeypatch.setattr(originals, "monotonic", lambda: next(ticks) if stop == "time" else 0)
    error = PermissionError if stop == "denied" else ValueError
    reason = {"denied": "denied", "peer": "PEER_TIMEOUT"}.get(stop, "STORAGE_UNSTABLE")
    with pytest.raises(error, match=reason), peer.budget(1):
        originals.check_capacity(root, policy())
    assert len(calls) == (4 if stop == "passes" else 1)


def test_stable_retry_still_requires_free_space(tree, monkeypatch):
    root, _, capture = tree
    calls = []

    def exhausted(directory, *, planned):
        calls.append((directory, planned))
        raise ValueError("STUDY_CAPACITY_STOP")

    monkeypatch.setattr(originals.store, "require_capacity", exhausted)
    with publishing(capture / "receipts.json", b"[]"):
        with pytest.raises(ValueError, match="STUDY_CAPACITY_STOP"):
            originals.check_capacity(root, policy())
    assert calls == [(root, policy()["originals"]["capture_bytes"])]


@pytest.mark.parametrize("kind", ["grow", "remove"])
def test_change_after_stat_before_return_stops(tree, monkeypatch, kind):
    root, _, capture = tree
    path = capture / ("tmpinprogress" if kind == "grow" else "receipts.json")
    path.write_bytes(b"[]")

    @contextmanager
    def scan(folder):
        with os.scandir(folder) as entries:
            yield entries
        if Path(folder) == capture and path.exists():
            if kind == "grow":
                with path.open("ab") as stream:
                    stream.write(bytes(524289))
            else:
                path.unlink()

    monkeypatch.setattr(originals, "os", Files(scandir=scan))
    error = ValueError if kind == "grow" else FileNotFoundError
    with pytest.raises(error, match="CAPTURE_BYTES" if kind == "grow" else "receipts.json"):
        originals.check_capacity(root, policy())


@pytest.mark.parametrize("kind", ["VERIFY", "RECEIVE"])
def test_busy_reviewer_defers_without_signing_and_rediscovers_head(tree, monkeypatch, kind):
    from types import SimpleNamespace
    from scripts.ops.autonomy_control_v1 import pruefung
    from src.experiments.double_play_comparison_lock_v1 import digest, encode

    root, inputs, _ = tree
    requests = root.parent / "requests"
    (requests / kind).mkdir(parents=True)
    campaign = SimpleNamespace(
        cfg=dict(timeout=1, requests=str(requests)),
        key=digest("study"),
        directory=SimpleNamespace(identity=digest("identity")),
        p=policy(),
    )
    heads = [digest("old"), digest("new")]
    for head in heads:
        request = dict(
            study=campaign.key,
            kind=kind,
            key=head,
            trust=campaign.directory.identity,
            value=dict(head=head),
        )
        address = digest([campaign.key, kind, head])
        (requests / kind / (address + ".json")).write_bytes(encode(request))
    bridge = pruefung.Bridge(campaign)
    campaign.root = root
    turns, signed, scans = [], [], []

    @contextmanager
    def publishing_many(folder):
        if Path(folder) == inputs and len(turns) == 1:
            scans.append(folder)
            (inputs / str(len(scans))).touch()
        with os.scandir(folder) as entries:
            yield entries

    def process(study_root, *, expected, sign_reviewer, **kwargs):
        turns.append(expected)
        originals.check_capacity(root, campaign.p)
        sign_reviewer(expected)
        return "events", expected, dict(head=expected)

    monkeypatch.setattr(bridge, "head", lambda: heads[min(len(turns), 1)])
    monkeypatch.setattr(peer, "process", process)
    monkeypatch.setattr(originals, "os", Files(scandir=publishing_many))
    assert bridge.review_once(signed.append) == "WAIT"
    assert len(scans) == 4 and not signed
    assert bridge.review_once(signed.append) == dict(head=heads[1])
    assert turns == heads and signed == heads[1:]
    (inputs / "oversized").write_bytes(bytes(524289))
    with pytest.raises(ValueError, match="CAPTURE_BYTES"):
        bridge.review_once(signed.append)
    assert signed == heads[1:]
