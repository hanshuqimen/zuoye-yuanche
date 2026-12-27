"""Declared recipe/condition parsing, source immutability and pre-open admission."""

import copy
from dataclasses import FrozenInstanceError
from types import SimpleNamespace

import pytest
from workshop_fixture import tables

from terralocal.server.domain import building_workshop as workshop
from terralocal.server.gamedata.building_workshop import WorkshopCatalog, catalog


def make(values=None):
    data = tables() if values is None else values
    return WorkshopCatalog(
        data["building_data"],
        data["item_table"]["items"],
        data["stage_table"]["stages"],
        data_hash="authored-workshop-v1",
    )


def test_full_formula_kinds_costs_units_secondary_and_rank_are_retained():
    value = make()
    assert len(value.recipes) == 5
    assert {r.formula_type for r in value.recipes.values()} == {"F_BUILDING", "F_SKILL", "F_EVOLVE", "F_ASC"}
    first, last = value.recipe("build"), value.recipe("high")
    assert first.ap_cost == 19 and first.gold_cost == 7 and first.costs[0].count == 2
    assert str(first.secondary_rate) == "1/10" and first.secondary == (("secondary", 1, 1),)
    assert last.room_requirements == (("WORKSHOP", 3, 1),)
    assert last.stage_requirements == (("main_00-11", 2),)


def test_input_output_and_recipe_attributes_cannot_mutate_the_live_catalog():
    values = tables()
    result = make(values)
    expected = result.definition()
    values["building_data"]["workshopFormulas"]["build"]["goldCost"] = 12345
    exported = result.definition()
    exported["formulas"]["build"]["costs"][0]["count"] = 9999
    assert result.definition() == expected and result.recipe("build").gold_cost == 7
    with pytest.raises(TypeError):
        result.recipes["fake"] = result.recipe("build")
    with pytest.raises(FrozenInstanceError):
        result.recipe("build").gold_cost = 0
    with pytest.raises(FrozenInstanceError):
        result.data_hash = "other"


@pytest.mark.parametrize(
    "damage",
    [
        "extra-field",
        "wrong-id",
        "kind",
        "buff-kind",
        "unknown-item",
        "wrong-item-type",
        "null-item-type",
        "negative-cost",
        "boolean-cost",
        "zero-cost",
        "duplicate-cost",
        "unknown-room",
        "high-room",
        "many-rooms",
        "duplicate-room",
        "unknown-stage",
        "boolean-rank",
        "zero-rank",
        "duplicate-stage",
        "nan-rate",
        "boolean-rate",
        "high-rate",
        "empty-secondary",
        "duplicate-secondary",
        "zero-weight",
        "wrong-phase",
        "boolean-factor",
    ],
)
def test_ambiguous_or_invalid_declared_inputs_are_rejected_without_rewriting_them(damage):
    values = tables()
    building = values["building_data"]
    raw = building["workshopFormulas"]["build"]
    if damage == "extra-field":
        raw["unverified"] = True
    elif damage == "wrong-id":
        raw["formulaId"] = "other"
    elif damage == "kind":
        raw["formulaType"] = "F_FURNITURE"
    elif damage == "buff-kind":
        raw["buffType"] = "W_EVOLVE"
    elif damage == "unknown-item":
        raw["itemId"] = "missing"
    elif damage == "wrong-item-type":
        raw["costs"][0]["type"] = "GOLD"
    elif damage == "null-item-type":
        raw["costs"][0]["type"] = None
    elif damage in {"negative-cost", "boolean-cost", "zero-cost"}:
        raw["costs"][0]["count"] = {"negative-cost": -1, "boolean-cost": True, "zero-cost": 0}[damage]
    elif damage == "duplicate-cost":
        raw["costs"].append(copy.deepcopy(raw["costs"][0]))
    elif damage == "unknown-room":
        raw["requireRooms"][0]["roomId"] = "missing"
    elif damage == "high-room":
        raw["requireRooms"][0]["roomLevel"] = 4
    elif damage == "many-rooms":
        raw["requireRooms"][0]["roomCount"] = 2
    elif damage == "duplicate-room":
        raw["requireRooms"].append(copy.deepcopy(raw["requireRooms"][0]))
    elif damage in {"unknown-stage", "boolean-rank", "zero-rank", "duplicate-stage"}:
        raw["requireStages"] = [{"stageId": "main_00-11", "rank": 2}]
        if damage == "unknown-stage":
            raw["requireStages"][0]["stageId"] = "missing"
        elif damage == "boolean-rank":
            raw["requireStages"][0]["rank"] = True
        elif damage == "zero-rank":
            raw["requireStages"][0]["rank"] = 0
        else:
            raw["requireStages"].append(dict(raw["requireStages"][0]))
    elif damage in {"nan-rate", "boolean-rate", "high-rate"}:
        raw["extraOutcomeRate"] = {"nan-rate": float("nan"), "boolean-rate": True, "high-rate": 1.1}[damage]
    elif damage == "empty-secondary":
        raw["extraOutcomeGroup"] = []
    elif damage == "duplicate-secondary":
        raw["extraOutcomeGroup"].append(dict(raw["extraOutcomeGroup"][0]))
    elif damage == "zero-weight":
        raw["extraOutcomeGroup"][0]["weight"] = 0
    elif damage == "wrong-phase":
        building["workshopData"]["phases"].pop()
    elif damage == "boolean-factor":
        building["workshopData"]["phases"][0]["manpowerFactor"] = True
    frozen = copy.deepcopy(values)
    with pytest.raises(ValueError):
        make(values)
    # NaN does not compare equal to itself in a copied document.
    if damage != "nan-rate":
        assert values == frozen


def test_no_optional_workshop_input_does_not_advertise_material_processing():
    assert catalog(None) is None


def test_extra_room_count_and_level_both_apply_instead_of_only_workshop_level():
    values = tables()
    values["building_data"]["workshopFormulas"]["build"]["requireRooms"].append(
        {"roomId": "POWER", "roomLevel": 2, "roomCount": 2}
    )
    catalog = make(values)
    rooms = {
        "workshop": SimpleNamespace(id="workshop", room_id="WORKSHOP", level=3),
        "power-a": SimpleNamespace(id="power-a", room_id="POWER", level=3),
    }
    with pytest.raises(workshop.DomainError):
        workshop.quote(catalog, catalog.recipe("build"), 1, rooms, {})
    rooms["power-b"] = SimpleNamespace(id="power-b", room_id="POWER", level=1)
    with pytest.raises(workshop.DomainError):
        workshop.quote(catalog, catalog.recipe("build"), 1, rooms, {})
    rooms["power-b"].level = 2
    assert workshop.quote(catalog, catalog.recipe("build"), 1, rooms, {})["response"]["results"]["count"] == 1


def test_bad_declared_cost_type_is_rejected_before_database_creation(tmp_path):
    from test_building_construction import accepted_authored_snapshot

    from terralocal.server.services.runtime import Runtime

    values = tables()
    values["building_data"]["workshopFormulas"]["build"]["costs"][0]["type"] = None
    settings, accepted = accepted_authored_snapshot(tmp_path, values)
    with pytest.raises(ValueError, match="加工"):
        Runtime(settings, accepted_snapshot=accepted)
    assert not settings.database_path.exists()
