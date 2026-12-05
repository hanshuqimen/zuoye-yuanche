"""Selected facts have bounded, canonical receipts and no raw telemetry store."""

from copy import deepcopy

import pytest

from terralocal.server.domain.battle_events import BIND_SELECTOR, CODEC_V2, BattleEvents, restore_events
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


def test_v2_wildcard_keeps_multiple_selected_entities_once():
    first, second = "SIMPLE,enemy_a,output_unmovable", "SIMPLE,enemy_b,output_unmovable"
    source = {first: 1, second: 2, "SIMPLE,,output_unmovable": 100,
              BIND_SELECTOR: 100, "SIMPLE,enemy_c,wrong_event": 100}
    result = decode_events({"extraBattleInfo": source}, (BIND_SELECTOR,), codec=CODEC_V2)
    assert result.values == ((first, 1), (second, 2))
    assert restore_events(result.canonical()) == result
    equivalent = [{"Key": second, "Value": 2}, {"Key": first, "Value": 1}]
    assert decode_events({"extraBattleInfo": equivalent}, (BIND_SELECTOR,), codec=CODEC_V2) == result


@pytest.mark.parametrize("wire_key", ["SIMPLE,*,output_unmovable", "SIMPLE,,output_unmovable",
    "SIMPLE,enemy_a,output_unmovable,extra", "DETAILED,enemy_a,output_unmovable", "SIMPLE,enemy_a,output_other"])
def test_v2_selector_does_not_admit_other_shapes(wire_key):
    result = decode_events({"extraBattleInfo": {wire_key: 10}}, (BIND_SELECTOR,), codec=CODEC_V2)
    assert result.values == ()


def test_wildcard_does_not_widen_v1_and_cannot_be_downgraded():
    key = "SIMPLE,enemy_a,output_unmovable"
    assert decode_events({"extraBattleInfo": {key: 10}}, (BIND_SELECTOR,)).values == ()
    value = decode_events({"extraBattleInfo": {key: 10}}, (BIND_SELECTOR,), codec=CODEC_V2).canonical()
    value["codec"] = "cn-android-2.7.71-module-events-v1"
    with pytest.raises(ValueError):
        restore_events(value)


def test_v2_wildcard_total_and_duplicate_budgets_still_apply():
    key = "SIMPLE,enemy_a,output_unmovable"
    with pytest.raises(DomainError):
        decode_events({"extraBattleInfo": {key: 60000, key + "x": 60000,
            "SIMPLE,enemy_b,output_unmovable": 60000}}, (BIND_SELECTOR,), codec=CODEC_V2)
    with pytest.raises(DomainError):
        decode_events({"extraBattleInfo": [{"Key": key, "Value": 1}] * 2}, (BIND_SELECTOR,), codec=CODEC_V2)
