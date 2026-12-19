"""Boundary examples for the declared local game-week expiry model."""
from datetime import datetime, timezone

import pytest

from terralocal.server.domain.clock import MAX_TIMESTAMP
from terralocal.server.domain.periodic_rewards import supply_deadline


@pytest.mark.parametrize("day,hour,expected_day", [(4, 3, 11), (4, 4, 18), (10, 23, 18)])
def test_deadline_uses_game_week_04_boundary(day, hour, expected_day):
    at = int(datetime(2027, 1, day, hour, tzinfo=timezone.utc).timestamp()) - 8 * 3600
    expected = int(datetime(2027, 1, expected_day, 4, tzinfo=timezone.utc).timestamp()) - 8 * 3600
    assert supply_deadline(at) == expected


@pytest.mark.parametrize("at", [-1, True, MAX_TIMESTAMP])
def test_impossible_or_out_of_client_range_expiry_is_explicit(at):
    with pytest.raises(ValueError):
        supply_deadline(at)
