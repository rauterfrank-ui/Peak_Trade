"""REST host normalization shared by venue clients and reconciliation."""

from __future__ import annotations

from urllib.parse import urlparse


class LiveShadowReconBindingError(RuntimeError):
    """Fail-closed Live shadow reconciliation binding violation."""


def normalize_rest_host(rest_base_or_host: str) -> str:
    raw = str(rest_base_or_host or "").strip().lower()
    if not raw:
        raise LiveShadowReconBindingError("REST_HOST_REQUIRED")
    if "://" in raw:
        parsed = urlparse(raw)
        host = (parsed.hostname or "").lower()
    else:
        host = raw.split("/")[0].split(":")[0]
    if not host:
        raise LiveShadowReconBindingError("REST_HOST_UNPARSEABLE")
    return host
