"""Shared monotonic deadline for one dialogue turn."""

from contextvars import ContextVar
from time import monotonic

TURN_SECONDS = 12.0
DELIVERY_MARGIN_SECONDS = 0.25
provider_deadline = ContextVar("provider_deadline", default=None)


def remaining(deadline):
    if deadline is None:
        return float("inf")
    return deadline - monotonic()
