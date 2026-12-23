"""A Skydio sync overwrites a battery's health only with a real reading (a
number from 0 to 100); a missing or junk value keeps the one stored."""

import pytest

from app.models.battery import Battery
from app.services.sync_manager import _create_battery, _update_battery


def _battery(health=87.5):
    return Battery(serial_number="B-1", manufacturer="Skydio", cycle_count=10, health_pct=health)


@pytest.mark.parametrize("sent", [None, "n/a", True, -1, 101])
def test_a_missing_or_junk_health_keeps_the_stored_one(sent):
    b = _battery()
    _update_battery(b, {"cycle_count": 11, "health_pct": sent})
    assert b.health_pct == 87.5
    assert b.cycle_count == 11


def test_a_battery_sent_without_health_keeps_the_stored_one():
    b = _battery()
    _update_battery(b, {"cycle_count": 11})
    assert b.health_pct == 87.5


@pytest.mark.parametrize("sent", [0, 64, 100, 92.5])
def test_a_real_reading_replaces_it(sent):
    b = _battery()
    _update_battery(b, {"health_pct": sent})
    assert b.health_pct == sent


def test_a_new_battery_stores_only_a_real_reading():
    assert _create_battery({"health_pct": "n/a"}, "B-2").health_pct is None
    assert _create_battery({"health_pct": 0}, "B-3").health_pct == 0
