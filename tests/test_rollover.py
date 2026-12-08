"""Tests for confirming day/month rollovers against lagging API totals."""

from datetime import datetime, timedelta, timezone
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import sys

MODULE_PATH = (
    Path(__file__).parents[1] / "custom_components" / "emporia_vue" / "rollover.py"
)
SPEC = spec_from_file_location("emporia_vue_rollover", MODULE_PATH)
assert SPEC and SPEC.loader
ROLLOVER = module_from_spec(SPEC)
sys.modules[SPEC.name] = ROLLOVER
SPEC.loader.exec_module(ROLLOVER)

PendingRollover = ROLLOVER.PendingRollover
RolloverOutcome = ROLLOVER.RolloverOutcome
resolve_api_usage = ROLLOVER.resolve_api_usage
start_rollover = ROLLOVER.start_rollover

CST = timezone(timedelta(hours=-6))
MIDNIGHT = datetime(2026, 6, 10, tzinfo=CST)
YESTERDAY = MIDNIGHT - timedelta(days=1)
DAY_ID = "1234-1,2,3-1D"
PREVIOUS_TOTAL = 28.0


def pending_rollover() -> dict:
    """Return pending state for a day that just rolled over from PREVIOUS_TOTAL."""
    pending: dict = {}
    start_rollover(pending, DAY_ID, MIDNIGHT, PREVIOUS_TOTAL)
    return pending


def resolve(pending: dict, api_usage: float, tracked_usage: float, after: timedelta):
    """Resolve an API refresh that happens ``after`` the rollover."""
    return resolve_api_usage(
        pending,
        DAY_ID,
        api_usage=api_usage,
        tracked_usage=tracked_usage,
        api_reset=MIDNIGHT,
        timestamp=MIDNIGHT + after,
    )


def test_without_pending_rollover_api_value_passes_through() -> None:
    """Channels with no rollover in progress are not touched."""
    pending: dict = {}

    usage, outcome = resolve(pending, 14.3, 14.0, timedelta(hours=12))

    assert (usage, outcome) == (14.3, RolloverOutcome.NO_PENDING)


def test_stale_api_total_is_held_at_tracked_value() -> None:
    """A lagging API total from the previous period doesn't replace the new total."""
    pending = pending_rollover()

    usage, outcome = resolve(pending, PREVIOUS_TOTAL + 0.1, 0.1, timedelta(minutes=5))

    assert (usage, outcome) == (0.1, RolloverOutcome.HELD)
    assert DAY_ID in pending


def test_stale_api_total_is_held_beyond_thirty_minutes() -> None:
    """Unlike a fixed debounce window, the hold lasts as long as the API lags."""
    pending = pending_rollover()

    usage, outcome = resolve(pending, PREVIOUS_TOTAL + 2.0, 2.0, timedelta(hours=2))

    assert (usage, outcome) == (2.0, RolloverOutcome.HELD)
    assert DAY_ID in pending


def test_fresh_api_value_confirms_rollover() -> None:
    """The first API value from the new period is accepted, even above the tracked total."""
    pending = pending_rollover()

    usage, outcome = resolve(pending, 0.35, 0.3, timedelta(minutes=16))

    assert (usage, outcome) == (0.35, RolloverOutcome.CONFIRMED)
    assert DAY_ID not in pending

    usage, outcome = resolve(pending, 0.6, 0.5, timedelta(minutes=31))
    assert (usage, outcome) == (0.6, RolloverOutcome.NO_PENDING)


def test_api_may_lower_total_and_confirm() -> None:
    """A lower API value is from the new period, so it confirms the rollover."""
    pending = pending_rollover()

    usage, outcome = resolve(pending, 0.15, 0.2, timedelta(minutes=10))

    assert (usage, outcome) == (0.15, RolloverOutcome.CONFIRMED)


def test_timeout_accepts_api_value() -> None:
    """A rollover the API never confirms can't hold the sensor forever."""
    pending = pending_rollover()

    usage, outcome = resolve(pending, PREVIOUS_TOTAL + 3.0, 3.0, timedelta(hours=3))

    assert (usage, outcome) == (PREVIOUS_TOTAL + 3.0, RolloverOutcome.TIMED_OUT)
    assert DAY_ID not in pending


def test_indistinguishable_periods_trust_the_api() -> None:
    """If the previous total is no larger than the new one, the API is trusted."""
    pending: dict = {}
    start_rollover(pending, DAY_ID, MIDNIGHT, 0.05)

    usage, outcome = resolve(pending, 0.4, 0.3, timedelta(minutes=20))

    assert (usage, outcome) == (0.4, RolloverOutcome.CONFIRMED)


def test_api_for_another_period_drops_pending_rollover() -> None:
    """An API value for a different period ends the wait without bounding it."""
    pending = pending_rollover()

    usage, outcome = resolve_api_usage(
        pending,
        DAY_ID,
        api_usage=PREVIOUS_TOTAL,
        tracked_usage=0.1,
        api_reset=YESTERDAY,
        timestamp=MIDNIGHT + timedelta(minutes=5),
    )

    assert (usage, outcome) == (PREVIOUS_TOTAL, RolloverOutcome.NO_PENDING)
    assert DAY_ID not in pending


def test_reset_times_are_compared_as_instants() -> None:
    """The same reset expressed in another time zone is the same period."""
    pending = pending_rollover()

    usage, outcome = resolve_api_usage(
        pending,
        DAY_ID,
        api_usage=PREVIOUS_TOTAL,
        tracked_usage=0.1,
        api_reset=MIDNIGHT.astimezone(timezone.utc),
        timestamp=(MIDNIGHT + timedelta(minutes=5)).astimezone(timezone.utc),
    )

    assert (usage, outcome) == (0.1, RolloverOutcome.HELD)


def test_start_rollover_keeps_newest_period() -> None:
    """Re-reporting the same or an older reset doesn't restart the wait."""
    pending = pending_rollover()

    start_rollover(pending, DAY_ID, MIDNIGHT, 0.0)
    start_rollover(pending, DAY_ID, YESTERDAY, 5.0)
    assert pending[DAY_ID] == PendingRollover(MIDNIGHT, PREVIOUS_TOTAL)

    tomorrow = MIDNIGHT + timedelta(days=1)
    start_rollover(pending, DAY_ID, tomorrow, 9.0)
    assert pending[DAY_ID] == PendingRollover(tomorrow, 9.0)
