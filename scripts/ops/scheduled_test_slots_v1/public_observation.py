"""One public LANE_3 sample in the local test receiver. No private client or Demo."""

from hashlib import sha256
import json
import time
from uuid import uuid4

from scripts.ops.slot3_prelearning_v1 import ScheduledSlot3ObservationV1, _active, _path
from src.ops import ranked_shadow_ws_v1 as ws
from src.ops.bounded_peaktrade_system_composition_v1.zkp_paper_market_v1 import (
    RankedPaperSlotV1,
    collect_zkp_paper_market_v1,
    load_paper_liquidity_policy_v1,
    zkp_public_queries_v1,
)
from src.ops.full_core_live_path_composition_root_v1.productive_read_only_get_transport_v1 import (
    FullCoreProductiveReadOnlyGetTransportV1,
    REST_BASE,
)
from src.ops.slot3_public_mark_v1 import Slot3MarkFrameV1, Slot3SubscriptionV1
from .journal import REPO, require
from .host import clean_revision


def _capture(slot, session):
    ws.require_ws_environment()
    require(REST_BASE.rstrip("/") == "https://eea.okx.com", "SLOT3_PUBLIC_HOST")
    policy = load_paper_liquidity_policy_v1(REPO)
    queries = zkp_public_queries_v1(policy.adv_days, slot=slot)
    require(
        all(p.startswith(("/api/v5/public/", "/api/v5/market/")) for p, _ in queries.values()),
        "SLOT3_ENDPOINT",
    )
    transport = FullCoreProductiveReadOnlyGetTransportV1(
        timeout_seconds=4, max_request_count=len(queries)
    )
    return collect_zkp_paper_market_v1(
        transport, policy=policy, capture_id=session, slot=slot, clock=time.time
    )


def collect(base, run):
    """Called only for an explicitly enabled slot and an existing public generation."""
    _active(base)
    if _path(base, run, "observation.json").exists():
        return
    clean_revision(run.sha)
    observer = ScheduledSlot3ObservationV1(base, run)
    scope = observer.plan["scope"]
    native = scope["native"]
    _, family, asset, quote, _, _ = scope["instrument"].split(":")
    kind = {"linear_perpetual": "SWAP", "linear_dated_future": "FUTURES"}[family]
    slot = RankedPaperSlotV1("LANE_3", native, scope["instrument"], asset, quote, kind)
    require(not slot.delivery_future and time.time() < scope["ends"], "SLOT3_PUBLIC_SCOPE")
    market = _capture(slot, scope["session"])
    _active(base)
    require(time.time() < scope["ends"], "SLOT3_PUBLIC_EXPIRED")
    generation = uuid4().hex
    request = json.dumps(dict(id=generation, op="subscribe", args=[ws._arg(ws.MARK, native)]))
    socket = ws._connect()
    try:
        require(socket.getstatus() == 101, "SLOT3_HANDSHAKE")
        socket.send(request)

        def receive():
            raw = socket.recv()
            require(type(raw) is str and 0 < len(raw) < 65536, "SLOT3_PUBLIC_MESSAGE")
            return raw, time.time_ns(), time.monotonic_ns()

        ack, at, mono = receive()
        connection = ws._ack(ws._decode(ack), ws.MARK, native)
        sub = Slot3SubscriptionV1(
            slot,
            scope["selection"],
            scope["transition"],
            scope["session"],
            ws.EEA_PUBLIC_WS_BASE,
            generation,
            connection,
            ack,
            at,
            mono,
            request,
        )
        sub.validate()
        raw, at, mono = receive()
        frame = Slot3MarkFrameV1(
            sub.digest,
            "LANE_3",
            connection,
            generation,
            raw,
            sha256(raw.encode()).hexdigest(),
            at,
            mono,
        )
        observer.handoff(sub, frame, context=market)
    finally:
        socket.close()
