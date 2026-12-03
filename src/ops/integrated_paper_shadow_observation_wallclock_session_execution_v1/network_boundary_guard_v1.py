"""HTTPS hostname/path/method/header allowlist for EEA public MD observe."""

from __future__ import annotations

import os
import re
from dataclasses import asdict, dataclass, field
from typing import Any, Mapping, Optional
from urllib.parse import parse_qs, urlparse

from src.ops.okx_native_instrument_and_mark_price_runtime_binding_fail_closed_v1.i17_shadow_instrument_v1 import (
    RANKED_SWAP_SCOPES,
    swap_queries_v1,
    ranked_card_window_queries_v1,
    require_i17_shadow_instrument_v1,
    ranked_shadow_scope_v1,
)

from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.constants_v1 import (
    ALLOWED_HEADERS,
    ALLOWED_METHODS,
    ALLOWED_PATHS,
    CANDIDATE_LAST_CANDLE_PATH,
    CANONICAL_HOST,
    CANONICAL_INSTRUMENT_ID,
)

NETWORK_BOUNDARY_GUARD_ID = "ops.paper_shadow_wallclock_network_boundary_guard_v1"

_FORBIDDEN_PATH_FRAGMENTS = frozenset(
    {"order", "position", "balance", "account", "algo", "rfq", "trade", "users"}
)
_FORBIDDEN_HEADER_PREFIXES = ("authorization", "ok-access-")
_FORBIDDEN_ENV_MARKERS = (
    "OKX_API_KEY",
    "OKX_SECRET",
    "OKX_PASSPHRASE",
    "OKX_ACCESS_KEY",
    "OKX_API_SECRET",
    "OKX_API_PASSPHRASE",
)
_ALLOWED_QUERY_KEYS = frozenset({"instid", "insttype", "uly", "instfamily"})
_FORBIDDEN_SCHEMES = frozenset({"http", "file", "ftp", "unix", "data", "javascript"})


class NetworkBoundaryError(ValueError):
    """Fail-closed network boundary violation."""


@dataclass
class NetworkBoundaryAttestationV1:
    ok: bool
    host: str = CANONICAL_HOST
    scheme: str = "https"
    blockers: list[str] = field(default_factory=list)
    allowed_paths: list[str] = field(default_factory=lambda: sorted(ALLOWED_PATHS))
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def assert_proxy_policy_fail_closed_v1(*, environ: Optional[Mapping[str, str]] = None) -> list[str]:
    """Fail-closed proxy / NO_PROXY policy (O1 expanded key set).

    Delegates to the canonical O1 owner so wallclock and OHLCV paths share one policy.
    """
    from src.ops.canonical_runtime_environment_contract_v1.preflight_v1 import (
        assert_proxy_and_no_proxy_policy_fail_closed_v1,
    )

    return assert_proxy_and_no_proxy_policy_fail_closed_v1(environ=environ)


def assert_no_okx_credentials_in_env_v1(
    *, environ: Optional[Mapping[str, str]] = None
) -> list[str]:
    env = environ if environ is not None else os.environ
    blockers: list[str] = []
    for key in env:
        upper = str(key).upper()
        if upper in _FORBIDDEN_ENV_MARKERS:
            blockers.append(f"CREDENTIAL_ENV_PRESENT:{upper}")
            continue
        if upper.startswith("OKX_") and any(
            frag in upper for frag in ("SECRET", "PASSPHRASE", "API_KEY", "ACCESS_KEY", "TOKEN")
        ):
            blockers.append(f"CREDENTIAL_ENV_PRESENT:{upper}")
    return blockers


def assert_headers_allowed_v1(headers: Mapping[str, str]) -> list[str]:
    blockers: list[str] = []
    for key, value in headers.items():
        key_l = str(key).strip().lower()
        if key_l.startswith(_FORBIDDEN_HEADER_PREFIXES) or key_l == "authorization":
            blockers.append(f"AUTH_HEADER_DETECTED:{key}")
        if key_l == "x-simulated-trading":
            blockers.append("X_SIMULATED_TRADING_FORBIDDEN")
        if key_l not in ALLOWED_HEADERS:
            blockers.append(f"HEADER_NOT_ALLOWED:{key}")
        if any(frag in str(value).lower() for frag in ("bearer ", "ok-access-", "sign=")):
            blockers.append("SENSITIVE_HEADER_VALUE")
    return blockers


def assert_method_allowed_v1(method: str) -> list[str]:
    m = str(method or "").strip().upper()
    if m not in ALLOWED_METHODS:
        return [f"METHOD_FORBIDDEN:{m}"]
    return []


def _ranked_queries(scope, assignment=None):
    return swap_queries_v1(
        scope.native_id,
        f"{scope.base}-{assignment.instrument.quote_currency if assignment is not None else scope.settlement_currency}",
        instrument_type=scope.instrument_type,
    ) | ranked_card_window_queries_v1(scope.native_id, assignment=assignment)


def allowed_paths_v1(
    *, candidate_last: bool = False, venue_instrument_id: str = CANONICAL_INSTRUMENT_ID
) -> frozenset[str]:
    bound = ranked_shadow_scope_v1()
    if bound is not None:
        if bound.instrument.native_id != venue_instrument_id:
            return frozenset()
        return ALLOWED_PATHS | {
            p for p, _ in _ranked_queries(bound.instrument, bound.assignment).values()
        }
    for scope in RANKED_SWAP_SCOPES:
        if scope.native_id == venue_instrument_id:
            return ALLOWED_PATHS | {
                path
                for path, _ in (
                    swap_queries_v1(scope.native_id, f"{scope.base}-USDT")
                    | ranked_card_window_queries_v1(scope.native_id)
                ).values()
            }
    return ALLOWED_PATHS | {CANDIDATE_LAST_CANDLE_PATH} if candidate_last else ALLOWED_PATHS


def assert_url_allowed_v1(
    url: str, *, candidate_last: bool = False, venue_instrument_id: str = CANONICAL_INSTRUMENT_ID
) -> list[str]:
    blockers: list[str] = []
    try:
        instrument = require_i17_shadow_instrument_v1((venue_instrument_id,))
        instrument_type = instrument.instrument_type
    except ValueError as exc:
        instrument_type = None
        blockers.append(str(exc))
    parsed = urlparse(str(url or ""))
    scheme = (parsed.scheme or "").lower()
    if scheme != "https":
        blockers.append(f"SCHEME_FORBIDDEN:{parsed.scheme}")
        if scheme in _FORBIDDEN_SCHEMES:
            blockers.append(f"SCHEME_CLASS_FORBIDDEN:{scheme}")
    host = (parsed.hostname or "").lower()
    if host != CANONICAL_HOST:
        blockers.append(f"HOST_FORBIDDEN:{host or parsed.netloc}")
    if host in {"localhost", "127.0.0.1", "::1", "www.okx.com", "okx.com"}:
        blockers.append(f"HOST_CLASS_FORBIDDEN:{host}")
    if parsed.port not in (None, 443):
        blockers.append(f"PORT_FORBIDDEN:{parsed.port}")
    path = parsed.path or ""
    paths = allowed_paths_v1(candidate_last=candidate_last, venue_instrument_id=venue_instrument_id)
    if path not in paths:
        blockers.append(f"PATH_NOT_ALLOWED:{path}")
    path_l = path.lower()
    for frag in _FORBIDDEN_PATH_FRAGMENTS:
        if f"/{frag}" in path_l or path_l.endswith(frag):
            # allowlist paths already checked; extra fragments in non-allowlisted paths
            if path not in paths:
                blockers.append(f"PATH_FRAGMENT_FORBIDDEN:{frag}")
    if parsed.username or parsed.password:
        blockers.append("URL_USERINFO_FORBIDDEN")
    if parsed.fragment:
        blockers.append("URL_FRAGMENT_FORBIDDEN")
    # Query binding checks
    qs = parse_qs(parsed.query, keep_blank_values=True)
    if candidate_last and ranked_shadow_scope_v1() is not None:
        blockers.append("I17_RANKED_SHADOW_CANDIDATE_SCOPE_CONFLICT")
    if candidate_last and path == CANDIDATE_LAST_CANDLE_PATH:
        close = qs.get("after", [""])[0]
        if (
            venue_instrument_id != CANONICAL_INSTRUMENT_ID
            or qs
            != {
                "instId": [CANONICAL_INSTRUMENT_ID],
                "bar": ["1H"],
                "after": [close],
                "limit": ["100"],
            }
            or re.fullmatch(r"[1-9][0-9]{12}", close) is None
            or int(close) % 3_600_000 != 0
        ):
            blockers.append("I17_CANDIDATE_LAST_QUERY_FORBIDDEN")
        return sorted(set(blockers))
    bound = ranked_shadow_scope_v1()
    if bound is not None:
        try:
            bound.check_generation()
        except (ValueError, KeyError, OSError):
            blockers.append("I17_RANKED_SHADOW_GENERATION_CHANGED")
        if blockers:
            return sorted(set(blockers))
    if instrument_type == "SWAP" or bound is not None:
        expected = {
            path: {k: [v] for k, v in query.items()}
            for path, query in _ranked_queries(
                instrument, bound.assignment if bound else None
            ).values()
        }
        expected["/api/v5/public/instruments"] = {
            "instType": [instrument.instrument_type],
            "instId": [instrument.native_id],
        }
        from src.ops.governed_productive_monetary_normalization_v1.constants_v1 import (
            USDT_USDC_ENDPOINT,
            USDT_USDC_SOURCE_IDENTITY,
        )

        pair = USDT_USDC_SOURCE_IDENTITY
        if bound is not None:
            from src.ops.ranked_swap_shadow_observation_v1 import ranked_fx_source_v1

            pair = ranked_fx_source_v1(
                bound.instrument.base, bound.assignment.instrument.quote_currency
            )
        entry_fx = path == USDT_USDC_ENDPOINT and qs == {"instId": [pair]}
        if not entry_fx and expected.get(path) != qs:
            blockers.append("I17_SWAP_EXACT_PUBLIC_QUERY_REQUIRED")
        return sorted(set(blockers))
    for key, values in qs.items():
        kl = key.lower()
        if kl not in _ALLOWED_QUERY_KEYS:
            blockers.append(f"QUERY_KEY_NOT_ALLOWED:{key}")
        if kl in {"apikey", "secret", "passphrase", "password", "token", "authorization", "sign"}:
            blockers.append(f"SENSITIVE_QUERY_FORBIDDEN:{key}")
        if kl == "instid":
            for v in values:
                if v != venue_instrument_id:
                    blockers.append(f"INSTRUMENT_QUERY_FORBIDDEN:{v}")
        if kl == "insttype":
            for v in values:
                if str(v).upper() != instrument_type:
                    blockers.append(f"INSTTYPE_QUERY_FORBIDDEN:{v}")
    return sorted(set(blockers))


def validate_request_boundary_v1(
    *,
    url: str,
    method: str = "GET",
    headers: Optional[Mapping[str, str]] = None,
    body: Optional[bytes] = None,
    environ: Optional[Mapping[str, str]] = None,
    allow_proxy: bool = False,
    candidate_last: bool = False,
    venue_instrument_id: str = CANONICAL_INSTRUMENT_ID,
) -> NetworkBoundaryAttestationV1:
    blockers: list[str] = []
    blockers.extend(assert_method_allowed_v1(method))
    blockers.extend(
        assert_url_allowed_v1(
            url, candidate_last=candidate_last, venue_instrument_id=venue_instrument_id
        )
    )
    blockers.extend(assert_headers_allowed_v1(headers or {}))
    blockers.extend(assert_no_okx_credentials_in_env_v1(environ=environ))
    if not allow_proxy:
        blockers.extend(assert_proxy_policy_fail_closed_v1(environ=environ))
    if body:
        blockers.append("REQUEST_BODY_FORBIDDEN")
        text = body.decode("utf-8", errors="replace").lower()
        if any(x in text for x in ("ordertype", "clordid", "side", "sz", "placeorder")):
            blockers.append("ORDER_PAYLOAD_FORBIDDEN")
    ok = not blockers
    return NetworkBoundaryAttestationV1(
        ok=ok,
        blockers=sorted(set(blockers)),
        allowed_paths=sorted(
            allowed_paths_v1(candidate_last=candidate_last, venue_instrument_id=venue_instrument_id)
        ),
        notes=[
            f"GUARD_ID={NETWORK_BOUNDARY_GUARD_ID}",
            "TLS_VERIFY_REQUIRED",
            "MAX_REDIRECTS=0",
            "PROXY_FAIL_CLOSED",
        ],
    )
