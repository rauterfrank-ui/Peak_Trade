"""Ordered layers of the observation and proposal governance contract."""

from typing import Final

CONTRACT_LAYERS: Final[tuple[str, ...]] = (
    "OBSERVATION",
    "COMPARISON",
    "PROPOSAL",
    "PROMOTION_ELIGIBILITY",
    "PRODUCTIVE_MUTATION",
    "PRODUCTIVE_PROMOTION",
)
