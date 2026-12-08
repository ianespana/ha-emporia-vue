"""Track day/month rollovers until the Emporia API confirms the new period.

After a period rolls over (local midnight or the billing-cycle start), the Emporia
API can keep returning the previous period's total for a while. A fixed debounce
window only covers part of that lag. Instead, each rollover stays pending until an
API value is recognisably from the new period, and until then API values are
bounded by the minute-integrated total. A timeout makes sure a disagreement about
the period boundary can never hold a sensor indefinitely.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from enum import Enum

ROLLOVER_CONFIRMATION_TIMEOUT = timedelta(hours=3)


@dataclass
class PendingRollover:
    """A period rollover the API has not confirmed yet."""

    reset: datetime
    previous_total: float


class RolloverOutcome(Enum):
    """How an API value was handled for a channel."""

    NO_PENDING = "no_pending"
    HELD = "held"
    CONFIRMED = "confirmed"
    TIMED_OUT = "timed_out"


def start_rollover(
    pending: dict[str, PendingRollover],
    identifier: str,
    reset: datetime,
    previous_total: float,
) -> None:
    """Record that a channel rolled over into the period starting at ``reset``."""
    current = pending.get(identifier)
    if current is not None and _as_utc(current.reset) >= _as_utc(reset):
        return
    pending[identifier] = PendingRollover(reset=reset, previous_total=previous_total)


def resolve_api_usage(
    pending: dict[str, PendingRollover],
    identifier: str,
    *,
    api_usage: float,
    tracked_usage: float,
    api_reset: datetime,
    timestamp: datetime,
    timeout: timedelta = ROLLOVER_CONFIRMATION_TIMEOUT,
) -> tuple[float, RolloverOutcome]:
    """Decide which usage to keep for an API refresh of a channel.

    ``tracked_usage`` is the minute-integrated total for the current period.
    While a rollover is pending, an API value closer to the previous period's
    total than to the tracked total is treated as stale and bounded by the
    tracked total. The first API value that is not stale confirms the rollover.
    """
    rollover = pending.get(identifier)
    if rollover is None:
        return api_usage, RolloverOutcome.NO_PENDING

    if _as_utc(rollover.reset) != _as_utc(api_reset):
        # The API refers to a different period than the one we were waiting on.
        del pending[identifier]
        return api_usage, RolloverOutcome.NO_PENDING

    if not _is_stale(api_usage, tracked_usage, rollover.previous_total):
        del pending[identifier]
        return api_usage, RolloverOutcome.CONFIRMED

    if _as_utc(timestamp) - _as_utc(rollover.reset) >= timeout:
        del pending[identifier]
        return api_usage, RolloverOutcome.TIMED_OUT

    return min(api_usage, tracked_usage), RolloverOutcome.HELD


def _is_stale(api_usage: float, tracked_usage: float, previous_total: float) -> bool:
    """Return whether an API value looks like the previous period's total."""
    if previous_total <= tracked_usage:
        # The two periods can't be told apart, so trust the API.
        return False
    return api_usage >= (tracked_usage + previous_total) / 2


def _as_utc(value: datetime) -> datetime:
    """Return an aware datetime in UTC; naive values are assumed to be UTC."""
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)
