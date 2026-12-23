"""Offline admission, receipts and independent participant protocol."""

import json
import socket
import threading
import pytest

from scripts.ops.autonomy_control_v1 import eignung, rollen
from src.experiments.double_play_comparison_lock_v1 import digest, encode


def test_inventory(tmp_path):
    root = tmp_path.resolve()
    with pytest.raises(ValueError, match="INCOMPLETE"):
        eignung.inventory(root)
    for name in eignung.LEDGERS:
        (root / name).write_bytes(b"abc")
    first = eignung.inventory(root)
    assert first["bytes"] == 9 and first["largest"] == 3
    (root / eignung.LEDGERS[0]).write_bytes(b"def")
    assert eignung.inventory(root)["content"] != first["content"]
    (root / "link").symlink_to(root / eignung.LEDGERS[1])
    with pytest.raises(ValueError, match="ARCHIVE_PATH"):
        eignung.inventory(root)


@pytest.mark.parametrize(
    "case", ["duration", "commit", "host", "early", "late", "archive", "ledger", "missing", "small"]
)
def test_operational_load_rejects(case):
    host = digest("receiver")
    files = dict(
        content=digest("files"), largest=4, bytes=12, ledgers=dict.fromkeys(eignung.LEDGERS, 4)
    )
    end = 10 + eignung.DURATION * 10**9
    trace = dict(
        dispatch=dict(selection=1, started=10),
        shadow_commit=dict(started=10, witness=11),
        capture=dict(started=10, observed=12),
        shadow_finish=dict(scheduled_end=end, reviewed=end + 1),
    )
    row = dict(
        mode="concurrent",
        environment=host,
        archive=digest(files),
        bytes=12,
        trace={k: dict(points=v) for k, v in trace.items()},
        parallel=dict(start_ns=1, end_ns=end + 1),
    )
    limits = dict(shadow_bytes=4)

    def verify():
        eignung.check_run("concurrent", row, host, files, limits)

    verify()
    if case == "duration":
        trace["shadow_finish"]["scheduled_end"] = 15
    elif case == "commit":
        trace["dispatch"]["started"] = 9
    elif case == "host":
        row["environment"] = digest("different")
    elif case == "early":
        row["parallel"]["end_ns"] = end
    elif case == "late":
        row["parallel"]["start_ns"] = end
    elif case == "archive":
        row["archive"] = digest("unbound")
    elif case == "ledger":
        limits["shadow_bytes"] = 3
    elif case == "missing":
        files["ledgers"].pop(eignung.LEDGERS[0])
        row["archive"] = digest(files)
    else:
        limits["shadow_bytes"] = 13
    with pytest.raises(ValueError, match="STUDY_"):
        verify()


@pytest.mark.parametrize("bad", [0, -1, None, True, 0.5, 1000001])
def test_precommitted_thresholds(bad):
    plan = dict(
        environment=digest(0),
        archives=dict.fromkeys(eignung.MODES, {}),
        minimum_windows=2,
        minimum_decisions=1,
        reached_ppm=1000000,
        delivery_ppm=500000,
        yield_ppm=bad,
    )
    with pytest.raises(ValueError, match="STUDY_QUALIFICATION"):
        eignung.policy(dict(operations=dict(qualification=plan)))


def test_lost_opportunities():
    plan = dict(
        minimum_windows=2,
        minimum_decisions=1,
        reached_ppm=1000000,
        delivery_ppm=500000,
        yield_ppm=500000,
    )
    idle = dict(attempts=[])
    attempt = dict(attempts=[dict(state="RETURNED")])
    slots = [attempt, idle, attempt, idle]

    def evaluate(first, second):
        return eignung.evaluate(plan, [[{}] * first, [{}] * second], slots)

    empty = evaluate(1, 0)
    assert empty["result"] == "INSUFFICIENT" and empty["delivery_ppm"] is None
    assert empty["yield_ppm"] == 0 and empty["reached"] == 2
    partial = evaluate(2, 1)
    assert partial["result"] == "FAIL" and partial["decisions"] == 1
    assert evaluate(5, 2)["result"] == "PASS"
    assert evaluate(7, 0)["delivery_ppm"] == 1000000
    slots[2] = idle
    assert evaluate(7, 0)["result"] == "FAIL"
    plan["minimum_decisions"] = 2
    assert evaluate(7, 0)["result"] == "INSUFFICIENT"
    slots[0] = idle
    with pytest.raises(ValueError, match="WITHOUT_START"):
        evaluate(5, 0)
    with pytest.raises(ValueError, match="DENOMINATOR"):
        eignung.evaluate(plan, [], [])


def test_roles_and_revocation(monkeypatch):
    assert sum(map(len, rollen.FACTS.values())) == 19
    assert {v for group in rollen.FACTS.values() for v in group.values()} == rollen.ROLES - set(
        rollen.PROCESSES
    )
    monkeypatch.setattr(rollen.ctl, "paused", lambda: True)
    with pytest.raises((ValueError, RuntimeError), match="HOST_WATCH_DISABLED"):
        rollen.run(
            "a" * 40,
            digest(1),
            "design",
            permitted=lambda *_: True,
            exchange=lambda x: pytest.fail(),
            stop=threading.Event(),
        )


@pytest.mark.parametrize("action", ["FACT", "SIGN", "STALE", "DENY"])
def test_local_role_channel(action):
    rev, study = "a" * 40, digest("study")
    role = "reviewer" if action == "SIGN" else "forecast"
    local, peer = socket.socketpair()
    with local, peer:
        permit, exchange = rollen.channel(local, rev, study, role)
        assert not permit("design", study, rev)

        def reply():
            with peer.makefile("rb") as f:
                request = json.loads(f.read(int.from_bytes(f.read(4), "big")))
                packet = encode(
                    dict(
                        request=digest(request if action != "STALE" else "old"),
                        value=request["action"] == action,
                    )
                )
                peer.sendall(len(packet).to_bytes(4, "big") + packet)

        t = threading.Thread(target=reply)
        t.start()
        try:
            if action == "STALE":
                with pytest.raises(ValueError, match="CHANNEL_REPLY"):
                    exchange({})
            elif action == "DENY":
                assert not permit(role, study, rev)
            else:
                assert exchange({}) is True
        finally:
            t.join(timeout=5)
        assert not t.is_alive()
