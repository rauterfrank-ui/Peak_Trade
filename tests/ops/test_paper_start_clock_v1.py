from hashlib import sha256
import json
import pytest
from scripts.ops import paper_start_clock_v1 as clk


def packet(folder, label, trade=60000, mark=120000, now=182000):
    folder.mkdir(exist_ok=True)
    records = {}
    for key, stamp in [("trade-candles", trade), ("mark-candles", mark), ("mark", now)]:
        path = folder / (key + ".json")
        rows = (
            [{"ts": str(stamp)}]
            if key == "mark"
            else [[str(stamp + 60000), "0"], [str(stamp), "1"]]
        )
        path.write_text(json.dumps({"data": rows}))
        records[key] = dict(
            file=str(path),
            pretrade_decision_id=label + ":" + key,
            body_sha256=sha256(path.read_bytes()).hexdigest(),
            acquired_at_utc="1970-01-01T00:03:02.100Z",
        )
    (folder / "receipts.json").write_text(json.dumps(records))


def config(i):
    return dict(
        lane=f"LANE_{i}",
        canonical_instrument_id="test",
        n5_source=dict(repository_sha="a" * 40, selection_digest="b" * 64),
    )


@pytest.mark.parametrize("i", [2, 5])
def test_failure_survives_without_private_output(tmp_path, i):
    root = tmp_path.resolve() / "session"

    def fail(policy, label, output):
        packet(output, label)
        raise ValueError(clk.MISMATCH)

    with pytest.raises(ValueError, match=clk.MISMATCH):
        clk.initial_packet(fail, None, root, config(i))
    diag = json.loads((root.parent / "session-prestart/rejection.json").read_bytes())
    assert diag["reason"] == clk.MISMATCH and diag["authority"] == "NONE"
    assert (
        diag["lane"],
        diag["trade-candles_open_ms"],
        diag["mark-candles_open_ms"],
        diag["mark_event_ms"],
        diag["mark_received"],
    ) == (f"LANE_{i}", 60000, 120000, 182000, 182.1)
    assert not root.exists()


def test_never_log_arbitrary_exception(tmp_path):
    root = tmp_path.resolve() / "session"

    def fail(*args, **kwargs):
        raise RuntimeError("PRIVATE_ACCOUNT_DATA")

    with pytest.raises(RuntimeError):
        clk.initial_packet(fail, None, root, config(2))
    assert (
        "PRIVATE_ACCOUNT_DATA" not in (root.parent / "session-prestart/rejection.json").read_text()
    )


@pytest.mark.parametrize("change", ["body", "label"])
def test_changed_input_not_trusted(tmp_path, change):
    path = tmp_path.resolve()
    packet(path, "x:0")
    if change == "body":
        (path / "mark.json").write_bytes(b"{}")
    with pytest.raises(ValueError, match="PAPER_CLOCK"):
        clk.clocks(path, "y:0" if change == "label" else "x:0")
