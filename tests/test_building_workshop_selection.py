"""Explicit output selectors never infer craftability from a material family name."""

import copy
from dataclasses import FrozenInstanceError

import pytest
from workshop_processing_fixture import UNIT, add_buff, data, frame, groups, qualifications
from workshop_processing_fixture import tables as base_tables

from terralocal.server.domain import building_workshop_processing as processing
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.building_workshop import WorkshopCatalog
from terralocal.server.gamedata.building_workshop_selection import (
    TEXT,
    SelectionCatalog,
    validate_table,
)

CRYSTAL, IRON = "workshop_formula_cost5[000]", "workshop_formula_cost5[100]"


def tables():
    values = base_tables()
    items, building = values["item_table"]["items"], values["building_data"]
    items["authored-noncraftable"] = {
        "itemId": "authored-noncraftable", "itemType": "MATERIAL", "name": "晶体元件", "buildingProductList": [],
    }
    for ident, name, formula, cost in (
        ("crafted", "晶体电路", "build", 4),
        ("high", "晶体电子单元", "high", 8),
        ("skill_result", "异铁组", "skill", 2),
    ):
        items[ident].update(name=name, buildingProductList=[{"roomType": "WORKSHOP", "formulaId": formula}])
        building["workshopFormulas"][formula].update(formulaType="F_EVOLVE", buffType="W_EVOLVE", apCost=cost * UNIT)
    for ident in (CRYSTAL, IRON):
        add_buff(values, ident, "明确人工占位", scope="精英材料")
        building["buffs"][ident]["description"] = TEXT[ident]
    return values


def catalog(values=None, *, identity="authored-selection"):
    values = tables() if values is None else values
    workshop = WorkshopCatalog(values["building_data"], values["item_table"]["items"], values["stage_table"]["stages"], data_hash=identity)
    return SelectionCatalog(values["building_data"], values["item_table"]["items"], workshop, data_hash=identity)


def test_family_members_use_exact_outputs_and_noncraftable_member_never_gets_an_invented_formula():
    source = catalog()
    assert source.rules[CRYSTAL].formula_ids == ("build", "high")
    assert source.rules[IRON].formula_ids == ("skill",)
    assert source.definition()["members"]["authored-noncraftable"]["formula_ids"] == []
    with pytest.raises(DomainError) as error:
        source.quote(CRYSTAL, "authored-noncraftable")
    assert error.value.status == 404


@pytest.mark.parametrize("buff,formula,selected,cost", [
    (CRYSTAL, "build", True, 3), (CRYSTAL, "high", True, 7),
    (CRYSTAL, "skill", False, 2), (CRYSTAL, "chip", False, 2),
    (IRON, "skill", True, 1), (IRON, "high", False, 8),
])
def test_pure_quotes_apply_only_exact_formula_and_original_cost(buff, formula, selected, cost):
    result = catalog().quote(buff, formula)
    assert result["selected"] is selected and result["ap_cost"] == cost * UNIT
    assert result["reduction"] == (UNIT if selected else 0)


def test_iron_original_cost_is_a_condition_and_room_stage_unlocks_are_not_granted_by_selection():
    values = tables()
    values["building_data"]["workshopFormulas"]["skill"]["apCost"] = 4 * UNIT
    source = catalog(values)
    result = source.quote(IRON, "skill")
    assert not result["selected"] and result["ap_cost"] == 4 * UNIT
    assert source.workshop.recipe("high").stage_requirements == (("main_00-11", 2),)
    assert source.quote(CRYSTAL, "high")["selected"]


def test_sources_are_immutable_and_existing_fixed_skill_identity_and_player_refusal_are_preserved():
    values = tables()
    groups(values, [(CRYSTAL, 0, 1)])
    current = data(values)
    old_hash = current.building_workshop_skill_catalog.hash
    source = catalog(values)
    assert CRYSTAL in current.building_workshop_skill_catalog.unsupported
    assert IRON in current.building_workshop_skill_catalog.unsupported
    with pytest.raises(DomainError) as error:
        processing.plan(current, frame(), qualifications(), "w", "build", 1)
    assert error.value.code == "BUILDING_WORKSHOP_SKILL_UNIMPLEMENTED"
    assert current.building_workshop_skill_catalog.hash == old_hash
    definition = source.definition()
    definition["members"]["crafted"]["formula_ids"].clear()
    values["item_table"]["items"]["crafted"]["buildingProductList"].clear()
    assert source.rules[CRYSTAL].formula_ids == ("build", "high")
    assert source.definition()["members"]["crafted"]["formula_ids"] == ["build"]
    with pytest.raises(TypeError):
        source.rules[CRYSTAL] = source.rules[IRON]
    with pytest.raises(FrozenInstanceError):
        source.rules[CRYSTAL].original_units = 1


def test_undeclared_legacy_inputs_remain_optional_and_zero_source_cost_does_not_enable_player_processing():
    old = base_tables()
    assert validate_table(old["building_data"], old["item_table"]["items"], old["stage_table"]["stages"]) is None
    values = tables()
    values["building_data"]["workshopFormulas"]["build"]["apCost"] = UNIT
    assert catalog(values).quote(CRYSTAL, "build")["ap_cost"] == 0
    # This is an authored boundary only, not evidence of an imported zero-cost recipe.
    assert catalog(values).definition()["policy"]["existing_fixed_catalog"] == "unchanged-no-v8-activation"


@pytest.mark.parametrize("damage", [
    "missing-name", "ambiguous-name", "item-type", "item-id", "missing-products", "products-object",
    "product-extra-field", "unknown-formula", "other-output", "duplicate-reference", "missing-backlink",
    "wrong-category", "changed-semantics", "wrong-target", "wrong-room", "unit-bool", "unit-zero", "negative-result",
])
def test_missing_ambiguous_or_changed_sources_are_rejected_without_partial_selection(damage):
    values = tables()
    items, building = values["item_table"]["items"], values["building_data"]
    item = items["crafted"]
    if damage == "missing-name":
        item["name"] = "renamed"
    elif damage == "ambiguous-name":
        items["other-crystal"] = {**copy.deepcopy(item), "itemId": "other-crystal"}
    elif damage == "item-type":
        item["itemType"] = "GOLD"
    elif damage == "item-id":
        item["itemId"] = "other"
    elif damage == "missing-products":
        del item["buildingProductList"]
    elif damage == "products-object":
        item["buildingProductList"] = {}
    elif damage == "product-extra-field":
        item["buildingProductList"][0]["unknown"] = 1
    elif damage == "unknown-formula":
        item["buildingProductList"][0]["formulaId"] = "unknown"
    elif damage == "other-output":
        item["buildingProductList"][0]["formulaId"] = "high"
    elif damage == "duplicate-reference":
        item["buildingProductList"] *= 2
    elif damage == "missing-backlink":
        item["buildingProductList"] = []
    elif damage == "wrong-category":
        building["workshopFormulas"]["build"].update(formulaType="F_BUILDING", buffType="W_BUILDING")
    elif damage == "changed-semantics":
        building["buffs"][CRYSTAL]["description"] += "，另有未实现的效果"
    elif damage == "wrong-target":
        building["buffs"][CRYSTAL]["targets"] = ["F_BUILDING"]
    elif damage == "wrong-room":
        building["buffs"][CRYSTAL]["roomType"] = "DORMITORY"
    elif damage == "unit-bool":
        building["manpowerDisplayFactor"] = True
    elif damage == "unit-zero":
        building["manpowerDisplayFactor"] = 0
    else:
        building["workshopFormulas"]["build"]["apCost"] = UNIT - 1
    with pytest.raises(ValueError):
        catalog(values)


def test_catalog_identity_binds_declared_materials_conditions_and_version():
    values = tables()
    first = catalog(values)
    second = catalog(values, identity="different-version")
    assert first.hash != second.hash
    values["building_data"]["workshopFormulas"]["skill"]["apCost"] = 4 * UNIT
    assert catalog(values).hash != first.hash
    with pytest.raises(DomainError) as error:
        first.quote("unknown", "build")
    assert error.value.status == 404
