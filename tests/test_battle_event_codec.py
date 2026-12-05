"""Selected facts have bounded, canonical receipts and no raw telemetry store."""

from copy import deepcopy

import pytest

from terralocal.server.domain.battle_events import BattleEvents, restore_events
from terralocal.server.domain.errors import DomainError
from terralocal.server.protocol.battle_events import decode_events

KEY = "DEATHDETAIL,char_authored,enemy_authored"


@pytest.mark.parametrize("source", [None, [], {}, [{"Key": KEY, "Value": 2}], {KEY: 2}])
def test_wire_pool_shapes_preserve_unknown_and_empty(source):
    result = decode_events({"extraBattleInfo": source}, (KEY,))
    expected = None if source is None else () if not source else ((KEY, 2),)
    assert result == BattleEvents((KEY,), expected)
    assert restore_events(result.canonical()) == result


def test_runtime_pool_is_not_a_wire_fallback():
    assert decode_events({"extraBattleInfoStats": {KEY: 8}}, (KEY,)).values is None


def test_only_selected_literals_survive_and_wire_representation_is_irrelevant():
    source = [{"Key": "private-unrelated-fact", "Value": -5}, {"Key": KEY, "Value": 2}]
    result = decode_events({"extraBattleInfo": source}, (KEY,))
    assert result == decode_events({"extraBattleInfo": {KEY: 2}}, (KEY,))
    assert "private-unrelated-fact" not in str(result.canonical())


@pytest.mark.parametrize("source", [
    2, "events", [{"Key": KEY}], [{"Key": KEY, "Value": 1, "other": 0}],
    [{"Key": KEY, "Value": 1}] * 2, {KEY: True}, {KEY: -1}, {KEY: 100001},
    {KEY: 2**31}, {KEY: 1.5}, {KEY: "2"}, {"bad\x00key": 1}, {"x" * 513: 1},
    [{"Key": [KEY], "Value": 1}], [{"Key": "unknown", "Value": False}],
    [{"Key": "unknown", "Value": -2**31 - 1}],
    [{"Key": "unknown", "Value": 1}] * 4097,
])
def test_malformed_untrusted_pool_is_rejected(source):
    with pytest.raises(DomainError) as result:
        decode_events({"extraBattleInfo": source}, (KEY,))
    assert result.value.code == "INVALID_BATTLE_EVENT_STATS"


def test_selected_total_budget_applies_across_keys():
    with pytest.raises(DomainError):
        decode_events({"extraBattleInfo": {KEY: 60000, "DEATHDETAIL,alias": 60000}},
                      tuple(sorted((KEY, "DEATHDETAIL,alias"))))


@pytest.mark.parametrize("damage", ["codec", "field", "duplicate", "unknown", "bool", "unsorted", "keys"])
def test_saved_receipt_is_not_silently_normalized(damage):
    second = KEY + "2"
    value = BattleEvents((KEY, second), ((KEY, 1), (second, 2))).canonical()
    value = deepcopy(value)
    if damage == "codec":
        value["codec"] = "unknown"
    elif damage == "field":
        value["raw"] = {}
    elif damage == "duplicate":
        value["values"][1][0] = KEY
    elif damage == "unknown":
        value["values"][0][0] = "DEATHDETAIL,unknown"
    elif damage == "bool":
        value["values"][0][1] = True
    elif damage == "unsorted":
        value["values"].reverse()
    else:
        value["keys"].reverse()
    with pytest.raises((ValueError, TypeError)):
        restore_events(value)
