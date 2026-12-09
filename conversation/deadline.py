"""Shared monotonic deadline for one dialogue turn."""

from contextvars import ContextVar
from time import monotonic

TURN_SECONDS = 12.0
#: 显式 extended 回复需要生成 300–600 字并逐句合成；仍受 provider 超时上限约束。
EXTENDED_TURN_SECONDS = 90.0
DELIVERY_MARGIN_SECONDS = 0.25
MODEL_QUEUE_SECONDS = 0.75
provider_deadline = ContextVar("provider_deadline", default=None)
provider_cancelled = ContextVar("provider_cancelled", default=None)


def remaining(deadline):
    if deadline is None:
        return float("inf")
    return deadline - monotonic()
