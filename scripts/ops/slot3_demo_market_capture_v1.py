"""Public-only OKX Demo price and inventory inputs for the independent Slot 3 ranking."""

from hashlib import sha256
from urllib.parse import urlencode, urlsplit

from src.ops.current_productive_eea_universe_inventory_acquisition_v1.constants_v1 import (
    AUTHORIZED_HOST,
    REST_BASE,
    ENDPOINT_PUBLIC_INSTRUMENTS,
    ENDPOINT_PUBLIC_MARK_PRICE,
    REQUIRED_INST_TYPES,
    MAX_REQUEST_COUNT,
    READ_TIMEOUT_SECONDS,
)
from src.ops.current_productive_eea_universe_inventory_acquisition_v1.transport_v1 import (
    EeaPublicGetResultV1,
)
from src.ops.economic_md_input_producer_v1.public_md_source_v1 import (
    MARK_ENDPOINT_PATH,
    TICKER_ENDPOINT_PATH,
)
from src.ops.full_core_live_path_composition_root_v1.fresh_pretrade_runtime_get_v1 import (
    GET_CACHE_POLICY_DYNAMIC_REFRESH_REQUIRED,
)
from src.ops.full_core_live_path_composition_root_v1.productive_read_only_get_transport_v1 import (
    FullCoreProductiveReadOnlyGetTransportV1,
)

DEMO_SOURCE = "SLOT3_TESTNET_OKX_EEA_FUTURES_AND_SWAP"


def _read(endpoint, timeout):
    transport = FullCoreProductiveReadOnlyGetTransportV1(
        execution_environment="TESTNET", timeout_seconds=timeout, max_request_count=1
    )
    result, raw = transport._get_v1(
        endpoint=endpoint,
        auth_required=False,
        require_exact_response_url=True,
        pretrade_decision_id="slot3-demo-public-ranking",
        get_cache_policy=GET_CACHE_POLICY_DYNAMIC_REFRESH_REQUIRED,
    )
    if (
        result.endpoint != endpoint
        or result.method != "GET"
        or result.auth_header_sent
        or result.historical_reuse
        or not result.get_performed
        or not result.venue_live_contact
        or result.http_status != 200
        or result.error_class
        or not raw
        or sha256(raw).hexdigest() != result.body_sha256
    ):
        raise ValueError("SLOT3_DEMO_PUBLIC_GET_FAILED")
    return result, raw


class DemoInventory:
    def __init__(self):
        self.requests = 0

    def get(self, *, path, query):
        if (
            path not in (ENDPOINT_PUBLIC_INSTRUMENTS, ENDPOINT_PUBLIC_MARK_PRICE)
            or set(query) != {"instType"}
            or query["instType"] not in REQUIRED_INST_TYPES
            or self.requests >= MAX_REQUEST_COUNT
        ):
            raise ValueError("SLOT3_DEMO_INVENTORY_SCOPE")
        self.requests += 1
        params = urlencode(query)
        endpoint = path + "?" + params
        result, _ = _read(endpoint, READ_TIMEOUT_SECONDS)
        return EeaPublicGetResultV1(
            url=REST_BASE + endpoint,
            path=path,
            query=params,
            host=AUTHORIZED_HOST,
            method="GET",
            http_status=result.http_status,
            payload=result.payload,
            body_sha256=result.body_sha256,
            ts=str(result.payload.get("ts") or ""),
            error_class="",
            venue_live_contact=True,
        )


def demo_public_get(url, timeout, limit):
    parsed = urlsplit(url)
    if (
        (parsed.scheme, parsed.netloc) != ("https", AUTHORIZED_HOST)
        or parsed.path not in (MARK_ENDPOINT_PATH, TICKER_ENDPOINT_PATH)
        or parsed.fragment
    ):
        raise ValueError("SLOT3_DEMO_ECONOMIC_SCOPE")
    _, raw = _read(parsed.path + "?" + parsed.query, timeout)
    if len(raw) > limit:
        raise ValueError("SLOT3_DEMO_RESPONSE_TOO_LARGE")
    return 200, raw, {}
