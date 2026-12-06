"""The signed task log is not charList or a bounded unsigned event count."""

from copy import deepcopy

import pytest

from terralocal.server.domain.battle_output_damage import BattleOutputDamage, restore_output_damage
from terralocal.server.domain.errors import DomainError
from terralocal.server.protocol.battle_output_damage import decode_output_damage

OWNER = "OUTPUT_DAMAGE_TOTAL,char_synthetic"
TOKEN = "OUTPUT_DAMAGE_TOTAL,token_synthetic"
KEYS = (OWNER, TOKEN)


def test_selected_signed_integer_facts_keep_both_sources_and_ignore_private_fields():
    stats = {"extraBattleInfo": [{"Key": OWNER, "Value": -150000}, {"Key": TOKEN, "Value": -25001},
                               {"Key": "private-unrelated", "Value": {"private": "ignored"}}],
             "charAdvancedStats": object(), "charList": object(), "access": object()}
    result = decode_output_damage(stats, tuple(reversed(KEYS)))
    assert result.values == ((OWNER, -150000), (TOKEN, -25001))
    assert restore_output_damage(result.canonical()) == result
    equivalent = decode_output_damage({"extraBattleInfo": {TOKEN: -25001, OWNER: -150000}}, KEYS)
    assert equivalent.canonical() == result.canonical()
    assert "private" not in str(result.canonical())


@pytest.mark.parametrize("stats,expected", [({}, None), ({"extraBattleInfo": None}, None),
    ({"extraBattleInfo": []}, ()), ({"extraBattleInfo": {}}, ()),
    ({"extraBattleInfoStats": {OWNER: -150000}}, None), ({"extraBattleInfo": {"DEATHDETAIL,char_synthetic": 5}}, ())])
def test_unknown_and_empty_are_different_and_no_other_pool_is_used(stats, expected):
    assert decode_output_damage(stats, KEYS).values == expected


@pytest.mark.parametrize("value", [-(2**31), -150000, -1, 0, 1, 2**31 - 1])
def test_native_signed_int32_range_is_preserved(value):
    result = decode_output_damage({"extraBattleInfo": {OWNER: value}}, KEYS)
    assert result.values == ((OWNER, value),)
    assert restore_output_damage(result.canonical()) == result


@pytest.mark.parametrize("value", [True, False, 1.0, -1.5, "-150000", None, [], {}, -(2**31) - 1, 2**31])
def test_noninteger_or_out_of_range_selected_values_are_rejected(value):
    with pytest.raises(DomainError, match="额外伤害日志"):
        decode_output_damage({"extraBattleInfo": {OWNER: value}}, KEYS)


@pytest.mark.parametrize("pool", [True, "bad", [{"Key": OWNER}], [{"Key": OWNER, "Value": -1, "other": 2}],
    [{"Key": 1, "Value": -1}], [{"Key": OWNER, "Value": -1}] * 2, {"other_" + str(i): 0 for i in range(4097)}])
def test_bad_pool_or_duplicate_selection_is_rejected(pool):
    with pytest.raises(DomainError):
        decode_output_damage({"extraBattleInfo": pool}, KEYS)


@pytest.mark.parametrize("keys", [(), (OWNER, OWNER), ("OUTPUT_DAMAGE_TOTAL,",), ("DAMAGE,char_synthetic",),
    ("OUTPUT_DAMAGE_TOTAL,char_synthetic,extra",), ("OUTPUT_DAMAGE_TOTAL,char_synthetic\n",), [OWNER], (1,)])
def test_unbound_or_invalid_literal_selectors_are_rejected(keys):
    with pytest.raises(DomainError):
        decode_output_damage({}, keys)


@pytest.mark.parametrize("corruption", ["codec", "unknown", "rows", "order", "duplicate", "foreign", "boolean"])
def test_saved_receipts_are_strict_and_canonical(corruption):
    value = BattleOutputDamage(KEYS, ((OWNER, -3), (TOKEN, -4))).canonical()
    if corruption == "codec":
        value["codec"] += "-unverified"
    elif corruption == "unknown":
        value["private"] = "must not be accepted"
    elif corruption == "rows":
        value["values"][0] = OWNER
    elif corruption == "order":
        value["values"].reverse()
    elif corruption == "duplicate":
        value["values"] = [value["values"][0]] * 2
    elif corruption == "foreign":
        value["values"][0][0] = "OUTPUT_DAMAGE_TOTAL,char_foreign"
    else:
        value["values"][0][1] = False
    held = deepcopy(value)
    with pytest.raises(ValueError):
        restore_output_damage(value)
    assert held == value
