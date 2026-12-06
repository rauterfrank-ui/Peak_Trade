"""A full, reducing exit is required even if its order already says filled."""

from copy import deepcopy
from decimal import Decimal

import pytest

from src.ops.btc_demo_manual_close_v1 import order_fill, order_paths


def close_sources():
    native = "BTC-USD_UM_XPERP-310328"
    order_path, fill_path = order_paths(native, "42")
    identity = dict(
        ordId="42",
        instId=native,
        instType="FUTURES",
        clOrdId="close42",
        side="buy",
        posSide="net",
        feeCcy="USDC",
    )
    order = dict(
        identity,
        tdMode="cross",
        state="filled",
        reduceOnly="true",
        accFillSz="0.5",
        sz="0.5",
        fee="-0.03",
    )
    fills = [
        dict(identity, tradeId="91", fillSz="0.2", fee="-0.01"),
        dict(identity, tradeId="92", fillSz="0.3", fee="-0.02"),
    ]
    return {order_path: [order], fill_path: fills}, native


def test_manual_exit_requires_all_distinct_partial_fills():
    data, native = close_sources()
    order, fills = order_fill(data, native, "42", "buy", Decimal("0.5"), True)
    assert order["ordId"] == "42" and [f["tradeId"] for f in fills] == ["91", "92"]


@pytest.mark.parametrize(
    "fault", ["opening_buy", "missing_fill", "duplicate_fill", "other_order", "fee_currency"]
)
def test_opening_or_incomplete_close_cannot_settle(fault):
    data, native = close_sources()
    order_path, fill_path = order_paths(native, "42")
    if fault == "opening_buy":
        data[order_path][0]["reduceOnly"] = "false"
    elif fault == "missing_fill":
        data[fill_path].pop()
    elif fault == "duplicate_fill":
        data[fill_path][1] = deepcopy(data[fill_path][0])
    elif fault == "other_order":
        data[fill_path][1]["ordId"] = "43"
    else:
        data[fill_path][1]["feeCcy"] = "BTC"
    with pytest.raises(ValueError, match="SLOT3_MANUAL_CLOSE_"):
        order_fill(data, native, "42", "buy", Decimal("0.5"), True)


@pytest.mark.parametrize(
    "fault", [None, "other_registration", "queued_mark", "other_notice", "damaged_notice"]
)
def test_pre_mark_exception_requires_bound_empty_stream_and_original_notice(tmp_path, fault):
    import json
    import sqlite3
    from contextlib import closing
    from hashlib import sha256
    from types import SimpleNamespace

    from src.ops.btc_demo_manual_close_v1 import require_suspended_empty_stream
    from src.ops.exit_policy_producer_binding_v1.models_v1 import canonical_digest_v1
    from src.ops.slot3_demo_mark_stream_v1 import REQUIRED_DEMO_PUBLIC_WS_HOST

    reg = SimpleNamespace(
        session_id="test", native_id="BTC-USD_UM-270326", digest_v1=lambda: "registration"
    )
    frame = json.dumps(
        {"event": "notice", "code": "64011" if fault == "other_notice" else "64010"}
    ).encode()
    source = sha256(frame).hexdigest()
    (tmp_path / "rejections").mkdir()
    (tmp_path / "rejections" / (source + ".json")).write_text(
        json.dumps(
            {
                "endpoint": REQUIRED_DEMO_PUBLIC_WS_HOST,
                "original_hex": frame.hex(),
            }
        )
    )
    body = dict(
        session=reg.session_id,
        registration_digest=reg.digest_v1(),
        instrument=reg.native_id,
        selection_digest="selection",
        lane="LANE_3",
        environment="TESTNET",
        status="STREAM_SUSPENDED",
        reason="SLOT3_PUSH_FRAME_SHAPE",
        source_sha256=source,
    )
    notice_digest = canonical_digest_v1(body)
    (tmp_path / "latest-notice.json").write_text(
        json.dumps(
            {
                "body": body,
                "sha256": "wrong" if fault == "damaged_notice" else notice_digest,
            }
        )
    )
    with closing(sqlite3.connect(tmp_path / "inbox.sqlite3")) as db:
        db.execute("CREATE TABLE binding(id INTEGER, digest TEXT)")
        db.execute(
            "INSERT INTO binding VALUES(1,?)",
            ("other" if fault == "other_registration" else reg.digest_v1(),),
        )
        db.execute("CREATE TABLE marks(id INTEGER)")
        if fault == "queued_mark":
            db.execute("INSERT INTO marks VALUES(1)")
        db.commit()
    if fault:
        with pytest.raises(ValueError, match="SLOT3_MANUAL_CLOSE_PRE_MARK_"):
            require_suspended_empty_stream(tmp_path, reg, "selection")
    else:
        assert require_suspended_empty_stream(tmp_path, reg, "selection") == notice_digest


def test_btc_entry_average_matches_original_fills_and_position_at_reported_precision():
    from src.ops.btc_demo_manual_close_v1 import entry_price_matches

    opening = {"avgPx": "46941.6285714285714286", "instId": "BTC-USD_UM-270326"}
    position = {"avgPx": opening["avgPx"]}
    history = "46941.6285714285714287"
    fills = [
        {"fillPx": price, "fillSz": size}
        for price, size in [
            ("46738", "0.1"),
            ("46800", "0.1"),
            ("46877.9", "0.1"),
            ("47000", "0.2"),
            ("47017.8", "0.1"),
            ("47157.7", "0.1"),
        ]
    ]
    assert entry_price_matches(opening, history, position, fills)
    assert not entry_price_matches(opening, "46941.6285714285714288", position, fills)
    assert not entry_price_matches(opening, history, {"avgPx": history}, fills)
    assert not entry_price_matches(opening, history, position, fills[:-1])
    assert not entry_price_matches(
        dict(opening, instId="ETH-USD_UM-270326"), history, position, fills
    )
    assert not entry_price_matches(
        opening, history, position, [dict(f, fillPx=opening["avgPx"]) for f in fills]
    )
    assert entry_price_matches(opening, opening["avgPx"], position, fills)
