"""Public funding for scheduled and independently bound Shadow and Paper sessions.

The one-shot preflight and the independent Paper session sockets have
different lifetimes. Both retain their original frame and acknowledgement.
"""

from contextlib import suppress
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from decimal import Decimal
from hashlib import sha256
import json
from math import inf, isfinite, nextafter
from pathlib import Path
import re
from time import monotonic
from uuid import uuid4

from src.ops import ranked_shadow_ws_v1 as public
from src.ops.full_core_live_path_composition_root_v1.natural_enter_cross_session_outcome_closure_v1.retention_v1 import (
    immutable_json_v1,
)
from src.ops.peak_trade_public_market_data_runtime_v1.constants_v1 import (
    PUBLIC_V1_MARK_PRICE_MAX_AGE_SECONDS,
)
from src.ops.shadow_slot4_funding_v1 import terms

RECEIVER = Path.home() / ".local/state/peak_trade/scheduled-test-slots-v1/receiver"
CHANNEL = "funding-rate"
SCHEMA = "scheduled.funding.ws.v1"
_SURFACES = {
    "LANE_1": "SHADOW",
    "LANE_4": "SHADOW",
    "LANE_2": "PAPER_EXCHANGE",
    "LANE_5": "PAPER_EXCHANGE",
}


def _require(ok):
    if not ok:
        raise ValueError("OPENING_FUNDING_WS_INVALID")


def independent_session(session):
    """Keep the receiver and demo namespaces reserved, including case aliases."""
    return bool(
        isinstance(session, str)
        and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", session)
        and not session.lower().startswith(("scheduled-", "slot3-demo-"))
    )


def independent_paper(root, config):
    if "independent_funding_websocket" not in config:
        return False
    _require(
        config["independent_funding_websocket"] is True
        and root.is_absolute()
        and root.resolve() == root
        and not root.is_relative_to(RECEIVER)
        and independent_session(root.name)
        and config["session_id"] == root.name
        and config["surface"] == "PAPER_EXCHANGE"
        and config["authority"] == "NONE"
        and config["lane"] in ("LANE_2", "LANE_5")
        and (
            config.get("independent_slot5_session") == root.name
            if config["lane"] == "LANE_5"
            else "independent_slot5_session" not in config
        )
    )
    return True


def independent_profile(root, config, slot, phase):
    """Check the original immutable entry profile on start, resume and reconnect."""
    from src.ops.ranked_slot_run_source_v1 import _global_paper_slot

    profile = root.with_name(root.name + "-entry") / root.name / "slot-gebunden.json"
    _require(
        independent_paper(root, config)
        and phase in ("run", "resume")
        and slot.lane_id == config["lane"]
        and not slot.delivery_future
        and slot.instrument_type in ("SWAP", "FUTURES")
        and _global_paper_slot(
            config, config["canonical_instrument_id"], config["native_instrument_id"]
        )
        == slot
        and profile.resolve(strict=True) == profile
        and profile.stat().st_nlink == 1
        and json.loads(profile.read_bytes()) == config
        and f"slot{slot.lane_id[-1]}_prepared_funding_v1" in config["paper_account_opening"]
    )
    scope(config, slot.instrument_type)


def scope(config, kind):
    lane = config["lane"]
    session = config["session_id"]
    source = config["n5_source"]
    independent = independent_session(session)
    if independent:
        _require(
            (lane in ("LANE_1", "LANE_4") or config.get("independent_funding_websocket") is True)
            and re.fullmatch("[a-f0-9]{40}", source["repository_sha"])
            and re.fullmatch("[a-f0-9]{64}", source["selection_digest"])
            and source["transition_id"]
        )
    _require(
        lane in _SURFACES
        and config["surface"] == _SURFACES[lane]
        and config["authority"] == "NONE"
        and (
            independent
            or (
                re.fullmatch(r"scheduled-[1-9][0-9]*-s" + lane[-1], session)
                and "independent_funding_websocket" not in config
            )
        )
        and kind in ("FUTURES", "SWAP")
    )
    return dict(
        lane=lane,
        session=session,
        surface=config["surface"],
        native=config["native_instrument_id"],
        canonical=config["canonical_instrument_id"],
        kind=kind,
        revision=source["repository_sha"],
        selection=source["selection_digest"],
        **({"independent": True} if independent else {}),
        transition=source["transition_id"],
        authority="NONE",
    )


def _utc(stamp):
    return datetime.fromtimestamp(stamp, timezone.utc).isoformat()


@dataclass(frozen=True)
class FundingPush:
    wire_schema = SCHEMA
    wire_endpoint = public.EEA_PUBLIC_WS_BASE
    request_suffix = ":funding"
    schema: str
    endpoint: str
    scope: dict
    pretrade_decision_id: str
    generation: str
    ack: str
    ack_at: float
    received: float
    known: float
    acquired_at_utc: str
    body_sha256: str
    payload: dict

    @property
    def transport_class(self):
        return "PUBLIC_FUNDING_WEBSOCKET_V1"

    @property
    def deadline(self):
        row = self.payload["data"][0]
        return min(
            self.received + 15,
            int(row["ts"]) / 1000 + 180,
            nextafter(int(row["fundingTime"]) / 1000, -inf),
        )

    def covers_quote_window(self, now):
        # Admission still checks the exact three deadlines at use and fill.
        return self.deadline - now >= PUBLIC_V1_MARK_PRICE_MAX_AGE_SECONDS

    def validate(self, expected, label, body, now):
        _require(
            self.schema == self.wire_schema
            and self.endpoint == self.wire_endpoint
            and self.scope == expected
            and self.pretrade_decision_id == label + self.request_suffix
            and re.fullmatch(r"[a-f0-9]{32}", self.generation)
            and all(
                type(t) in (float, int) and isfinite(t)
                for t in (self.ack_at, self.received, self.known, now)
            )
            and 0 < self.ack_at <= self.received <= self.known <= now
            and self.acquired_at_utc == _utc(self.received)
            and self.body_sha256 == sha256(body).hexdigest()
        )
        native = expected["native"]
        ack = public._decode(self.ack)
        _require(ack.get("id") == self.generation and "code" not in ack)
        connection = public._ack(ack, CHANNEL, native)
        frame = public._decode(body.decode("utf-8"))
        _require(
            frame == self.payload
            and "event" not in frame
            and "code" not in frame
            and frame.get("connId", connection) == connection
            and frame.get("arg") == {"channel": CHANNEL, "instId": native}
            and frame.get("action", "snapshot") == "snapshot"
            and type(frame.get("data")) is list
            and len(frame["data"]) == 1
            and type(frame["data"][0]) is dict
        )
        terms(frame["data"][0], native, expected["kind"], self.received, now, push=True)

    def metadata(self):
        meta = asdict(self)
        del meta["payload"]
        return meta


def snapshot(identity, label, clock):
    """Bounded single subscription. Environment and scope errors fail closed."""
    try:
        from websocket import WebSocketException
    except ImportError:
        return None, "CLIENT_UNAVAILABLE"
    # Check the credential/proxy boundary separately from recoverable socket errors.
    public.require_ws_environment()
    generation = uuid4().hex
    arg = dict(channel=CHANNEL, instId=identity["native"])
    sock = None
    deadline = monotonic() + 4

    def remaining():
        left = deadline - monotonic()
        if left <= 0:
            raise TimeoutError
        return left

    try:
        sock = public._connect()
        _require(sock.getstatus() == 101)
        sock.settimeout(remaining())
        sock.send(json.dumps(dict(id=generation, op="subscribe", args=[arg])))
        sock.settimeout(remaining())
        ack = sock.recv()
        ack_at = clock()
        confirmation = public._decode(ack)
        _require(confirmation.get("id") == generation and "code" not in confirmation)
        public._ack(confirmation, CHANNEL, identity["native"])
        sock.settimeout(remaining())
        raw = sock.recv()
        received = clock()
        remaining()
        payload = public._decode(raw)
        body = raw.encode("utf-8")
        push = FundingPush(
            SCHEMA,
            public.EEA_PUBLIC_WS_BASE,
            identity,
            label + ":funding",
            generation,
            ack,
            ack_at,
            received,
            received,
            _utc(received),
            sha256(body).hexdigest(),
            payload,
        )
        push.validate(identity, label, body, received)
        return (push, body), None
    except (OSError, WebSocketException):
        return None, "TRANSPORT_UNAVAILABLE"
    except (ValueError, TypeError, KeyError, OverflowError):
        return None, "INVALID_OR_STALE_SNAPSHOT"
    finally:
        if sock is not None:
            with suppress(Exception):
                sock.close(timeout=0.25)


def before_open(config, kind, label, folder, clock, guard):
    identity = scope(config, kind)
    guard()
    pair, reason = snapshot(identity, label, clock)
    guard()
    if pair:
        push, body = pair
        try:
            now = clock()
            push.validate(scope(config, kind), label, body, now)
        except ValueError:
            reason = "EXPIRED_BEFORE_CAPTURE"
        else:
            if identity["surface"] != "PAPER_EXCHANGE" or push.covers_quote_window(now):
                return pair
            reason = "INSUFFICIENT_QUOTE_WINDOW"
    immutable_json_v1(
        folder / "funding-fallback.json",
        dict(scope=identity, capture=label, reason=reason, next_source="REST", authority="NONE"),
    )
    return None


def validate_sources(observations, *, queries, observed_unix, body=None, expected=None, label=None):
    """Preserve the strict GET proof for every other source, including settled funding."""
    from src.ops.bounded_peaktrade_system_composition_v1.paper_market_liquidity_v1 import (
        validate_public_paper_sources_v1,
    )

    push = observations.get("funding")
    if not isinstance(push, FundingPush):
        return validate_public_paper_sources_v1(
            observations, queries=queries, observed_unix=observed_unix
        )
    _require(
        expected is not None
        and label
        and isinstance(body, bytes)
        and queries.get("funding")
        == ("/api/v5/public/funding-rate", {"instId": expected["native"]})
    )
    push.validate(expected, label, body, observed_unix)
    rest = dict(observations)
    rest.pop("funding")
    routes = dict(queries)
    routes.pop("funding")
    payloads, acquired, hashes = validate_public_paper_sources_v1(
        rest, queries=routes, observed_unix=observed_unix
    )
    payloads["funding"] = push.payload
    acquired["funding"] = push.received
    hashes["funding"] = push.body_sha256
    return payloads, acquired, hashes


def restore_receipt(name, metadata, raw):
    from src.ops.full_core_live_path_composition_root_v1.fresh_pretrade_runtime_get_v1 import (
        FreshPretradeGetTransportResultV1,
    )

    if metadata.get("schema") == SCHEMA:
        _require(name == "funding")
        return FundingPush(payload=public._decode(raw.decode("utf-8")), **metadata)
    return FreshPretradeGetTransportResultV1(payload=json.loads(raw), **metadata)


def check_paper(push, slot, session):
    identity = push.scope
    _require(
        slot.lane_id in ("LANE_2", "LANE_5")
        and not slot.delivery_future
        and identity["revision"]
        and identity["selection"]
        and identity["transition"]
        and identity["lane"] == slot.lane_id
        and identity["native"] == slot.native_id
        and identity["canonical"] == slot.instrument_id
        and identity["kind"] == slot.instrument_type
        and identity["session"] == session
        and identity["surface"] == "PAPER_EXCHANGE"
        and identity["authority"] == "NONE"
        and (
            (
                identity.get("independent") is True
                and independent_session(session)
                and re.fullmatch("[a-f0-9]{40}", identity["revision"])
                and re.fullmatch("[a-f0-9]{64}", identity["selection"])
            )
            or (
                "independent" not in identity
                and re.fullmatch(r"scheduled-[1-9][0-9]*-s" + slot.lane_id[-1], session)
            )
        )
    )
    return identity


def active_paper(reader, label, clock, verify):
    """Use only the current socket generation, with the original receive and knowledge clocks."""
    h = reader.hints
    standalone = h.scope.get("independent") is True
    if standalone:
        _require(
            h.scope["run_id"] is None
            and independent_session(h.root.name)
            and not h.root.is_relative_to(RECEIVER)
        )
    elif h.root.parent != RECEIVER:
        return None
    session, poll = label.rsplit(":", 1)
    _require(
        h.scope["session"] == session == reader.reader.session
        and h.scope["phase"] in ("run", "resume")
        and h.root.name == session
        and h.scope["lane"] == reader.slot.lane_id
        and re.fullmatch("0|[a-f0-9]{32}", poll)
    )
    if poll == "0" and not h.stop.is_set():
        h.changed.wait(timeout=2)
    with h.lock:
        hint = h.pending
        if not hint or h.stop.is_set():
            return None
        _require(h.generation == hint["generation"])
    used = int(Decimal(str(clock())) * 1_000_000_000)
    if not hint["known_ns"] <= used <= hint["expires_ns"]:
        return None
    sub, event = verify(h.folder, h.scope, hint, used)
    identity = {
        k: h.scope[k]
        for k in (
            "lane",
            "session",
            "surface",
            "native",
            "canonical",
            "kind",
            "revision",
            "transition",
            "authority",
        )
    }
    identity["selection"] = h.scope["selection_digest"]
    if standalone:
        identity["independent"] = True
    raw = event["raw"].encode("utf-8")
    received = event["received_ns"] / 1e9
    push = FundingPush(
        SCHEMA,
        public.EEA_PUBLIC_WS_BASE,
        identity,
        label + ":funding",
        h.generation,
        sub["raw"],
        sub["received_ns"] / 1e9,
        received,
        hint["known_ns"] / 1e9,
        _utc(received),
        sha256(raw).hexdigest(),
        public._decode(event["raw"]),
    )
    check_paper(push, reader.slot, session)
    now = clock()
    if Decimal(str(now)) * 1_000_000_000 > hint["expires_ns"]:
        return None
    push.validate(identity, label, raw, now)
    if not push.covers_quote_window(now):
        return None
    with h.lock:
        if h.stop.is_set() or h.pending != hint:
            return None
    return push, raw
