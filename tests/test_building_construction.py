"""Construction definitions, cross-room pricing, power and pre-write admission."""
import copy
import json

import pytest
from construction_fixture import tables

from terralocal.config import Settings
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.accepted_data import AcceptedDataSnapshot
from terralocal.server.gamedata.building_construction import ConstructionCatalog, catalog, validate_table
from terralocal.server.gamedata.repository import ROOTS, validate_tables
from terralocal.server.services.runtime import Runtime


@pytest.fixture
def definitions():
    values = tables()
    return ConstructionCatalog(values["building_data"], values["item_table"]["items"], data_hash="authored-v1")


def test_clean_price_uses_cleared_family_count_not_slot_order_or_other_categories(definitions):
    assert definitions.clean("lift_a", ["central", "hall_a"])["items"] == []
    price = definitions.clean("lift_a", ["central", "hall_a", "lift_z"])
    assert price["index"] == 1 and price["items"] == [{"id": "material", "type": "MATERIAL", "count": 3}]
    assert definitions.clean("output_new", ["output_a", "output_b"])["index"] == 0
    assert definitions.clean("output_c", ["output_new", "output_b"])["index"] == 1


def test_cleaning_capacity_does_not_imply_a_drone_balance_or_floor_for_control(definitions):
    assert definitions.capacity([]) == 7
    assert definitions.capacity(["central", "lift_a", "hall_a"]) == 25
    price = definitions.clean("central", [])
    assert price["capacity_added"] == 11 and price["storey_id"] == ""
    assert "value" not in price and "allowed" not in price


def test_explicit_floorless_transport_stays_floorless_instead_of_becoming_a_storey():
    values = tables()
    values["building_data"]["layouts"]["v0"]["slots"]["lift_a"]["storeyId"] = ""
    result = ConstructionCatalog(values["building_data"], values["item_table"]["items"], data_hash="floorless-lift")
    assert result.storey("lift_a") is None and result.storey("central") is None
    assert result.clean("lift_a", [])["storey_id"] == ""
    assert result.storey("output_new")["unlockControlLevel"] == 2


def test_explicit_free_cost_and_zero_duration_stay_zero(definitions):
    first = definitions.room("function_a", "TRAINING", 1)
    second = definitions.room("function_a", "TRAINING", 2)
    assert first["duration"] == 0 and second["duration"] == 8
    assert first["items"] == [{"id": "material", "type": "MATERIAL", "count": 1}]
    assert first["labor"] == 3 and second["labor"] == 6


def test_transport_category_exception_is_explicit_and_missing_unlock_is_not_none(definitions):
    assert definitions.compatible_rooms("lift_a") == ("ELEVATOR",)
    assert definitions.compatible_rooms("hall_a") == ("CORRIDOR",)
    assert definitions.compatible_rooms("function_a") == ("HIRE", "TRAINING", "WORKSHOP")
    transport = definitions.room("lift_a", "ELEVATOR", 1)
    assert transport["requirement"] is None and transport["requirement_status"] == "transport_not_defined"
    assert definitions.room("central", "CONTROL", 1)["requirement"] == {"type": "NONE", "count": 0, "level": 0}


def test_per_instance_requirements_and_completed_level_are_not_collapsed(definitions):
    control_one = {"central": {"room_id": "CONTROL", "level": 1}}
    assert definitions.requirement_met("output_a", "MANUFACTURE", 1, control_one)
    assert not definitions.requirement_met("output_a", "MANUFACTURE", 1, control_one, instance_number=2)
    assert definitions.requirement_met("output_a", "MANUFACTURE", 1,
        {"central": {"room_id": "CONTROL", "level": 2}}, instance_number=2)
    assert not definitions.requirement_met("function_a", "TRAINING", 1, control_one)
    assert definitions.requirement_met("function_a", "TRAINING", 1,
        {"function_b": {"room_id": "HIRE", "level": 1}})


def test_automatic_transport_rule_cannot_authorize_ordinary_construction(definitions):
    with pytest.raises(DomainError) as failure:
        definitions.requirement_met("lift_a", "ELEVATOR", 1, {})
    assert failure.value.status == 501


def test_functional_requires_qualifying_completed_rooms_instead_of_an_unknown_rule(definitions):
    assert not definitions.requirement_met("central", "CONTROL", 2, {})


def test_power_uses_current_absolute_level_and_shared_room_limit(definitions):
    rooms = {"output_a": {"room_id": "POWER", "level": 2},
        "function_a": {"room_id": "TRAINING", "level": 2}, "dorm_a": {"room_id": "DORMITORY", "level": 1}}
    assert definitions.power(rooms) == {"generation": 50, "consumption": 27, "available": 23}
    rooms["function_a"]["level"] = 3
    assert definitions.power(rooms) == {"generation": 50, "consumption": 47, "available": 3}
    rooms["output_a"]["level"] = 1
    assert definitions.power(rooms) == {"generation": 20, "consumption": 47, "available": -27}
    assert definitions.power({}) == {"generation": 0, "consumption": 0, "available": 0}


@pytest.mark.parametrize("placements", [
    {key: {"room_id": "POWER", "level": 1} for key in ("output_a", "output_b", "output_c")},
    {"output_a": {"room_id": "POWER", "level": True}},
    {"output_a": {"room_id": "TRAINING", "level": 1}},
    {"unknown": {"room_id": "POWER", "level": 1}},
    {"output_a": {"room_id": "POWER", "level": 0}},
    {"output_a": {"room_id": "POWER", "level": 1, "unfinished": True}},
])
def test_ambiguous_or_impossible_power_state_is_rejected(definitions, placements):
    with pytest.raises(DomainError) as failure:
        definitions.power(placements)
    assert failure.value.status == 409


@pytest.mark.parametrize("cleaned", [["lift_a"], ["central", "central"], ["unknown"], "central", [True]])
def test_duplicate_already_cleared_and_unknown_slots_cannot_get_a_new_price(definitions, cleaned):
    with pytest.raises(DomainError):
        definitions.clean("lift_a", cleaned)


def test_input_and_returned_definitions_cannot_mutate_live_catalog():
    values = tables()
    result = ConstructionCatalog(values["building_data"], values["item_table"]["items"], data_hash="version-a")
    initial = result.hash
    values["building_data"]["rooms"]["POWER"]["phases"][0]["electricity"] = 999
    result.room("output_a", "POWER", 1)["items"][0]["count"] = 999
    result.clean("lift_a", ["lift_z"])["items"][0]["count"] = 999
    result.slot("central")["provideLabor"] = 999
    assert result.hash == initial
    assert result.power({"output_a": {"room_id": "POWER", "level": 1}})["generation"] == 20
    assert result.room("output_a", "POWER", 1)["items"][0]["count"] == 1
    assert result.clean("lift_a", ["lift_z"])["items"][0]["count"] == 3
    assert result.capacity(["central"]) == 18


def test_version_and_changed_prices_bind_different_domain_definition_identity():
    values = tables()
    args = values["building_data"], values["item_table"]["items"]
    first = ConstructionCatalog(*args, data_hash="a")
    assert first.hash != ConstructionCatalog(*args, data_hash="b").hash
    values["building_data"]["rooms"]["POWER"]["phases"][0]["buildCost"]["labor"] += 1
    assert first.hash != ConstructionCatalog(*args, data_hash="a").hash


def damage(values, case):
    table = values["building_data"]
    layout = table["layouts"]["v0"]
    phase = table["rooms"]["TRAINING"]["phases"][0]
    if case == "missing-marker":
        del table["initMaxLabor"]
    elif case == "missing-cost-tier":
        del layout["cleanCosts"]["LIFT"]["number"]["1"]
    elif case == "noncanonical-tier":
        layout["cleanCosts"]["LIFT"]["number"]["01"] = layout["cleanCosts"]["LIFT"]["number"].pop("1")
    elif case == "unknown-material":
        phase["buildCost"]["items"][0]["id"] = "unknown"
    elif case == "wrong-item-type":
        phase["buildCost"]["items"][0]["type"] = "GOLD"
    elif case == "duplicate-material":
        phase["buildCost"]["items"] *= 2
    elif case == "missing-build-condition":
        del table["roomUnlockConds"]["TRAINING#1"]
    elif case == "missing-instance-condition":
        del table["roomUnlockConds"]["MANUFACTURE#1"]["number"]["2"]
    elif case == "unknown-condition-kind":
        table["roomUnlockConds"]["TRAINING#1"]["number"]["1"]["type"] = "UNVERIFIED"
    elif case == "none-not-zero":
        table["roomUnlockConds"]["CONTROL#1"]["number"]["1"]["level"] = 1
    elif case == "unknown-floor":
        layout["slots"]["lift_a"]["storeyId"] = "unknown"
    elif case == "null-floor":
        layout["slots"]["lift_a"]["storeyId"] = None
    elif case == "bad-control-slot":
        table["controlSlotId"] = "lift_a"
    elif case == "bad-size":
        layout["slots"]["function_a"]["size"]["col"] = 7
    elif case == "boolean-power":
        phase["electricity"] = True
    elif case == "boolean-time":
        phase["buildCost"]["time"] = False
    elif case == "negative-labor":
        phase["buildCost"]["labor"] = -1
    elif case == "zero-recovery-time":
        table["laborRecoverTime"] = 0
    elif case == "unexpected-infinite-room":
        table["rooms"]["TRAINING"]["maxCount"] = -1
    else:
        raise AssertionError(case)


@pytest.mark.parametrize("case", ["missing-marker", "missing-cost-tier", "noncanonical-tier", "unknown-material",
    "wrong-item-type", "duplicate-material", "missing-build-condition", "missing-instance-condition",
    "unknown-condition-kind", "none-not-zero", "unknown-floor", "null-floor", "bad-control-slot",
    "bad-size", "boolean-power", "boolean-time", "negative-labor", "zero-recovery-time", "unexpected-infinite-room"])
def test_import_validation_rejects_bad_construction_instead_of_defaulting(case):
    values = tables()
    damage(values, case)
    before = copy.deepcopy(values)
    with pytest.raises(ValueError):
        validate_tables(values)
    assert values == before


def test_partial_feature_tables_do_not_silently_advertise_construction():
    assert validate_table({"rooms": {}, "trainingData": {}}, {}) is None
    assert catalog(None) is None
    with pytest.raises(ValueError):
        validate_table({"controlSlotId": "present-but-incomplete"}, {})


def accepted_authored_snapshot(tmp_path, values):
    """Constant test identities exercise loader wiring, not real GameData acceptance."""
    ident = "c" * 64
    directory, reference = tmp_path / "data/cache" / ident, tmp_path / "authored-reference" / ident
    manifest = {"schema": 1, "adapter": "cn-json-v1", "version": "authored-construction", "hash": ident,
        "tables": {name: "a" * 64 for name in values},
        "counts": {name: len(value[ROOTS[name]] if name in ROOTS else value) for name, value in values.items()},
        "source": "Authored loader fixture, not official or newly verified data", "client_verified": False}
    for target in (directory, reference):
        target.mkdir(parents=True)
        for name, value in {**values, "manifest": manifest}.items():
            (target / (name + ".json")).write_text(json.dumps(value), encoding="utf8")
    return Settings(data_dir=tmp_path / "data", gamedata_hash=ident, tls=False), AcceptedDataSnapshot(
        directory, reference, expected_hash=ident)


def test_runtime_exposes_versioned_catalog_without_initializing_a_base(tmp_path):
    settings, snapshot = accepted_authored_snapshot(tmp_path, tables())
    runtime = Runtime(settings, accepted_snapshot=snapshot)
    try:
        assert runtime.construction_catalog is runtime.data.construction_catalog
        assert runtime.construction_catalog.room("function_a", "TRAINING", 1)["duration"] == 0
        assert runtime.training_catalog is not None
        with runtime.database.transaction(write=False) as session:
            from terralocal.server.persistence import models as m

            assert session.query(m.NativeTrainingRoom).count() == 0
    finally:
        runtime.database.close()


def test_bad_catalog_is_refused_before_existing_database_is_opened_or_migrated(tmp_path):
    values = tables()
    damage(values, "missing-build-condition")
    settings, snapshot = accepted_authored_snapshot(tmp_path, values)
    settings.database_path.parent.mkdir(parents=True, exist_ok=True)
    sentinel = b"Preserved invalid save sentinel: must not be opened as SQLite"
    settings.database_path.write_bytes(sentinel)
    with pytest.raises(ValueError, match="解锁条件"):
        Runtime(settings, accepted_snapshot=snapshot)
    assert settings.database_path.read_bytes() == sentinel
