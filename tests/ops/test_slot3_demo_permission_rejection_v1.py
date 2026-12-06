from dataclasses import asdict, dataclass

import pytest

from src.ops.full_core_live_path_composition_root_v1.full_core_post_response_to_ack_mapper_v1 import (
    classify_full_core_post_result_v1,
)
from src.ops.full_core_live_path_composition_root_v1.full_core_productive_http_post_transport_v1 import (
    FullCoreTradeOrderPostResultV1,
    TRANSPORT_CLASS_PRODUCTIVE_HTTP,
)
from src.ops.portfolio_capital_reservation_budget_v1.durable_store_v1 import digest
from src.ops.slot3_demo_permission_rejection_v1 import permission_refusal_v1


@dataclass
class Identity:
    slot_id: str = "LANE_3"
    venue: str = "okx"
    execution_environment: str = "TESTNET"
    exchange_ord_id: str | None = None
    portfolio_reservation_id: str = "hold"
    send_permit_id: str = "permit"
    envelope_digest: str = "envelope"
    clordid: str = "client"
    submit_attempt_id: str = "attempt"

    def to_dict(self):
        return asdict(self)

    def identity_digest(self):
        return digest(asdict(self))


@pytest.mark.parametrize(
    ("section", "key", "changed"),
    [
        (None, None, None),
        ("identity", "execution_environment", "LIVE"),
        ("identity", "slot_id", "LANE_2"),
        ("identity", "exchange_ord_id", "venue-order"),
        ("transport", "http_status", 403),
        ("transport", "payload", {"code": "50004"}),
        ("transport", "payload", {"code": "50123", "data": [{"ordId": "123"}]}),
        ("transport", "unknown_outcome", True),
        ("transport", "venue_live_contact", False),
        ("post", "reservation_id", "other-hold"),
        ("post", "client_order_id", "other-order"),
        ("post", "submit_attempt_id", "other-attempt"),
        ("post", "socket_boundary_at_utc", "another-boundary"),
        ("consume", "permit_id", "other-permit"),
        ("consume", "post_count", 2),
        ("consume", "consumed", False),
        ("classification", "fill_observed", True),
    ],
)
def test_exact_permission_refusal(section, key, changed):
    identity = Identity()
    if section == "identity":
        setattr(identity, key, changed)
    result = FullCoreTradeOrderPostResultV1(
        True,
        True,
        "POST",
        "/api/v5/trade/order",
        401,
        {"code": "50123", "msg": "This API Key does not have trading permission for the Crypto"},
        TRANSPORT_CLASS_PRODUCTIVE_HTTP,
        False,
        "VENUE_RESPONSE_PARSED",
        "HTTPError",
    )
    post = dict(
        schema="btc_demo_entry_post_result.v1",
        transport=asdict(result),
        classification=classify_full_core_post_result_v1(
            result=result,
            sent_clordid=identity.clordid,
            transport_error=result.transport_error_class,
        ),
        permit_id=identity.send_permit_id,
        envelope_digest=identity.envelope_digest,
        reservation_id=identity.portfolio_reservation_id,
        client_order_id=identity.clordid,
        submit_attempt_id=identity.submit_attempt_id,
        socket_boundary_at_utc="boundary",
    )
    consume = dict(
        execution_identity=asdict(identity),
        execution_identity_digest=identity.identity_digest(),
        permit_id=identity.send_permit_id,
        envelope_digest=identity.envelope_digest,
        post_count=1,
        max_post_count=1,
        consumed=True,
        durable_state="SENT_INITIATED",
        resubmit_allowed=False,
        transport_attempt=dict(phase="MAY_HAVE_SENT", socket_boundary_at_utc="boundary"),
    )
    if section not in (None, "identity"):
        {
            "post": post,
            "consume": consume,
            "transport": post["transport"],
            "classification": post["classification"],
        }[section][key] = changed
    assert permission_refusal_v1(post, consume, identity) is (section is None)
