"""Pinned charList positions and lossless private receipts, using authored values."""

import json
from copy import deepcopy
from dataclasses import FrozenInstanceError

import pytest

from terralocal.server.domain.battle_damage import (
    CODEC,
    MAX_AMOUNT,
    BattleDamage,
    DamageRow,
    number,
    restore_damage,
)
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.protocol.battle_damage import decode_damage


def wire(totals=None, damage_types=None):
    return [0, 0, {"opaque-snapshots": object()}, {"opaque-char-info": object()},
            [1, 2, 3, 4, 5, 6] if totals is None else totals, object(),
            [10, 20, 30, 40, 50, 60] if damage_types is None else damage_types]


def test_separate_index_namespaces_and_only_selected_instances_are_retained():
    raw = {"charList": [{"Key": "7", "Value": wire()},
                       {"Key": "900", "Value": "foreign opaque data"},
                       {"Key": "2", "Value": wire([-0.0, -123.125, 0.1, 1e8, 1e-40, 3.5])}],
           "charAdvancedStats": object(), "access": object(), "totalDamage": 99999}
    selected = decode_damage(raw, (7, 2))
    assert selected.operators == (2, 7)
    assert selected.values[0].totals == ("0", "-123.125", "0.1", "100000000", "0." + "0" * 39 + "1", "3.5")
    assert selected.values[1].totals[5] == "6"
    assert selected.values[1].damage_types[5] == "60"
    encoded = json.dumps(selected.canonical())
    assert all(word not in encoded for word in ("opaque", "snapshots", "charAdvancedStats", "access", "900"))
    assert restore_damage(json.loads(encoded)) == selected
    with pytest.raises(FrozenInstanceError):
        selected.operators = (7,)


def test_equivalent_json_number_forms_pool_order_and_extra_statistics_have_the_same_receipt():
    first = decode_damage({"charList": [{"Key": "1", "Value": wire([1.0] * 6)}]}, (1,))
    second = decode_damage({"charList": {"900": None, "1": wire([1] * 6)}, "unrelated": object()}, (1,))
    assert first == second and fingerprint(first.canonical()) == fingerprint(second.canonical())
    assert number(0.1 + 0.2) == "0.30000000000000004"


@pytest.mark.parametrize("stats", [{}, {"charList": None}, {"charAdvancedStats": {"1": [1] * 6}}])
def test_missing_current_snapshot_pool_remains_unknown(stats):
    assert decode_damage(stats, (1,)).values is None


@pytest.mark.parametrize("pool", [[], {}, [{"Key": "99", "Value": None}]])
def test_known_empty_or_only_foreign_pool_is_distinct_from_unknown(pool):
    assert decode_damage({"charList": pool}, (1,)).values == ()
    assert decode_damage({"charList": pool}, (1,)).canonical() != BattleDamage((1,), None).canonical()


def test_individual_unknown_vectors_are_preserved_without_inferring_zero():
    value = wire()
    value[4], value[6] = None, None
    result = decode_damage({"charList": {"1": value}}, (1,))
    assert result.values == (DamageRow(1, None, None),)
    assert restore_damage(result.canonical()) == result


@pytest.mark.parametrize("bad", [True, False, "1", None, {}, [], float("nan"), float("inf"),
                               float("-inf"), MAX_AMOUNT + 1, -(MAX_AMOUNT + 1), 1e-100])
@pytest.mark.parametrize("index", [4, 6])
def test_invalid_selected_numeric_values_are_rejected(bad, index):
    value = wire()
    value[index][0] = bad
    with pytest.raises(DomainError) as raised:
        decode_damage({"charList": {"1": value}}, (1,))
    assert raised.value.code == "INVALID_BATTLE_DAMAGE_STATS"


@pytest.mark.parametrize("damage", ["short", "long", "not-list", "missing-vector", "long-vector", "tuple-vector",
                                  "duplicate", "numeric-key", "extra-pair-field", "pair-without-value"])
def test_invalid_owned_record_shape_is_rejected(damage):
    value = wire()
    pool = [{"Key": "1", "Value": value}]
    if damage == "short":
        value.pop()
    elif damage == "long":
        value.append(0)
    elif damage == "not-list":
        pool[0]["Value"] = {}
    elif damage == "missing-vector":
        value[4] = [1] * 5
    elif damage == "long-vector":
        value[6] = [1] * 7
    elif damage == "tuple-vector":
        value[4] = tuple(value[4])
    elif damage == "duplicate":
        pool *= 2
    elif damage == "numeric-key":
        pool[0]["Key"] = 1
    elif damage == "extra-pair-field":
        pool[0]["secret"] = "authored unused field"
    else:
        pool[0].pop("Value")
    with pytest.raises(DomainError):
        decode_damage({"charList": pool}, (1,))


@pytest.mark.parametrize("operators", [(), (True,), (0,), (-1,), (2**31,), ("1",), (1, 1), tuple(range(1, 14)), [1]])
def test_invalid_selection_cannot_be_hidden_by_an_unknown_pool(operators):
    with pytest.raises(DomainError):
        decode_damage({}, operators)


@pytest.mark.parametrize("pool", ["bad", True, 1, (), {str(i): None for i in range(4097)}])
def test_selected_pool_local_budget_and_type_are_enforced(pool):
    with pytest.raises(DomainError):
        decode_damage({"charList": pool}, (1,))


def test_magnitude_budget_is_separate_from_old_integer_counter_limit():
    result = decode_damage({"charList": {"1": wire([-150000.25] * 6, [150000.25] * 6)}}, (1,))
    assert result.values[0].totals[0] == "-150000.25"
    with pytest.raises(DomainError):
        decode_damage({"charList": {str(i): wire([MAX_AMOUNT] * 6, [MAX_AMOUNT] * 6)
                                   for i in range(1, 13)}}, tuple(range(1, 13)))


@pytest.mark.parametrize("value", [-1, -0.25])
def test_by_type_totals_follow_the_absolute_value_writer(value):
    with pytest.raises(DomainError):
        decode_damage({"charList": {"1": wire(damage_types=[value] * 6)}}, (1,))


@pytest.mark.parametrize("damage", ["codec", "extra-root", "unsorted-selection", "foreign-instance", "bool-instance",
                                  "duplicate-instance", "numeric-saved", "noncanonical-number", "negative-zero",
                                  "exponent", "extra-row", "tuple-root", "non-list-vector"])
def test_saved_receipts_are_strict_and_canonical(damage):
    saved = decode_damage({"charList": {"1": wire()}}, (1,)).canonical()
    if damage == "codec":
        saved["codec"] = CODEC + "-unknown"
    elif damage == "extra-root":
        saved["opaque"] = "authored"
    elif damage == "unsorted-selection":
        saved["operators"] = [2, 1]
    elif damage == "foreign-instance":
        saved["values"][0]["operator_id"] = 2
    elif damage == "bool-instance":
        saved["values"][0]["operator_id"] = True
    elif damage == "duplicate-instance":
        saved["values"] *= 2
    elif damage == "numeric-saved":
        saved["values"][0]["totals"][0] = 1
    elif damage == "noncanonical-number":
        saved["values"][0]["totals"][0] = "1.0"
    elif damage == "negative-zero":
        saved["values"][0]["totals"][0] = "-0"
    elif damage == "exponent":
        saved["values"][0]["totals"][0] = "1e0"
    elif damage == "extra-row":
        saved["values"][0]["unused"] = True
    elif damage == "tuple-root":
        saved["operators"] = (1,)
    else:
        saved["values"][0]["totals"] = tuple(saved["values"][0]["totals"])
    with pytest.raises(ValueError):
        restore_damage(saved)


def test_valid_roundtrip_does_not_mutate_the_original_receipt():
    saved = decode_damage({"charList": {"1": wire([-1.25] * 6)}}, (1,)).canonical()
    original = deepcopy(saved)
    assert restore_damage(saved).canonical() == original
    assert saved == original
