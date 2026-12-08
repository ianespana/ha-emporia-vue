"""Regression tests for API reset lag that outlasts the debounce window."""

from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from custom_components import emporia_vue
from custom_components.emporia_vue import apply_api_update_debounce

TZ = ZoneInfo("America/Chicago")
DAY_ID = "1234-1,2,3-1D"
YESTERDAY_MIDNIGHT = datetime(2026, 6, 9, tzinfo=TZ)
TODAY_MIDNIGHT = datetime(2026, 6, 10, tzinfo=TZ)
YESTERDAY_TOTAL = 28.0


@pytest.fixture(autouse=True)
def clear_pending_rollovers() -> None:
    """Each test starts without rollovers carried over from other tests."""
    emporia_vue.PENDING_ROLLOVERS.clear()


def make_data(usage: float, reset: datetime, timestamp: datetime) -> dict[str, Any]:
    """Build day coordinator data for one channel."""
    return {
        DAY_ID: {
            "device_gid": 1234,
            "channel_num": "1,2,3",
            "usage": usage,
            "scale": "1D",
            "info": None,
            "reset": reset,
            "timestamp": timestamp,
        }
    }


def test_api_lag_beyond_debounce_window_is_still_held() -> None:
    """A lagging API total stays bounded until the API reports the new day."""
    first = make_data(YESTERDAY_TOTAL + 0.1, TODAY_MIDNIGHT, TODAY_MIDNIGHT + timedelta(minutes=5))
    apply_api_update_debounce(
        first,
        make_data(YESTERDAY_TOTAL, YESTERDAY_MIDNIGHT, TODAY_MIDNIGHT - timedelta(minutes=1)),
        "day",
    )
    assert first[DAY_ID]["usage"] == 0

    # 45 minutes after midnight: outside the 30-minute window, API still lagging.
    late = make_data(YESTERDAY_TOTAL + 0.9, TODAY_MIDNIGHT, TODAY_MIDNIGHT + timedelta(minutes=45))
    apply_api_update_debounce(
        late,
        make_data(0.8, TODAY_MIDNIGHT, TODAY_MIDNIGHT + timedelta(minutes=44)),
        "day",
    )
    assert late[DAY_ID]["usage"] == 0.8

    # The API finally rolls over: its value is trusted again.
    fresh = make_data(0.95, TODAY_MIDNIGHT, TODAY_MIDNIGHT + timedelta(minutes=60))
    apply_api_update_debounce(
        fresh,
        make_data(0.9, TODAY_MIDNIGHT, TODAY_MIDNIGHT + timedelta(minutes=59)),
        "day",
    )
    assert fresh[DAY_ID]["usage"] == 0.95
    assert DAY_ID not in emporia_vue.PENDING_ROLLOVERS


def test_without_pending_rollover_debounce_window_still_applies() -> None:
    """After a restart (no pending rollover) the debounce window is the fallback."""
    updated = make_data(YESTERDAY_TOTAL, TODAY_MIDNIGHT, TODAY_MIDNIGHT + timedelta(minutes=10))
    apply_api_update_debounce(
        updated,
        make_data(0.2, TODAY_MIDNIGHT, TODAY_MIDNIGHT + timedelta(minutes=9)),
        "day",
    )
    assert updated[DAY_ID]["usage"] == 0.2
