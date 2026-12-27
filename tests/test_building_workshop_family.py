"""Complete statements and explicit family outputs, never item-id prefix matching."""

import copy
from dataclasses import FrozenInstanceError
from fractions import Fraction

import pytest
from workshop_family_fixture import CRYSTAL, CRYSTAL_FAMILY, IRON_FAMILY, data, frame, tables
from workshop_processing_fixture import add_buff
from workshop_processing_fixture import tables as legacy_tables

from terralocal.server.domain import building_workshop_processing as processing
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.building_workshop_family import (
    BONUSES,
    REGISTERED,
    FamilyCatalog,
    validate_table,
)


@pytest.mark.parametrize("rule,name,probability", [
    ("workshop_formula_device[000]", "改量装置", Fraction(19, 100)),
    ("workshop_formula_device[020]", "异铁块", Fraction(19, 100)),
    (IRON_FAMILY, "异铁组", Fraction(19, 100)),
    ("workshop_formula_device[030]", "聚酸酯组", Fraction(19, 100)),
    ("workshop_formula_device[050]", "提纯源岩", Fraction(19, 100)),
    ("workshop_formula_device[060]", "酮阵列", Fraction(9, 50)),
    (CRYSTAL_FAMILY, "晶体电路", Fraction(9, 50)),
    ("workshop_formula_device[111]", "炽合金块", Fraction(1, 5)),
])
def test_each_complete_rule_changes_exact_family_and_keeps_other_categories_and_costs(rule, name, probability):
    source = data(tables(rule=rule))
    family, skills = source.building_workshop_family_catalog, source.building_workshop_skill_catalog
    member = next(value for value in family.definition()["members"].values() if value["name"] == name)
    formula = member["formula_ids"][0]
    for ident, expected in ((formula, probability), ("chip", Fraction(1, 10))):
        recipe = source.building_workshop_catalog.recipe(ident)
        result = skills.terms("char_staff_third", phase=0, level=1, recipe=recipe, family=family)
        assert result.probability == expected and result.ap_cost == recipe.ap_cost and result.gold_cost == recipe.gold_cost
    with pytest.raises(DomainError) as raised:
        skills.terms("char_staff_third", phase=0, level=1, recipe=recipe)
    assert raised.value.code == "BUILDING_WORKSHOP_SKILL_UNIMPLEMENTED"


def test_single_iron_group_is_distinct_from_whole_iron_family_and_raw_members_stay_noncraftable():
    source = data()
    family = source.building_workshop_family_catalog
    members = family.definition()["members"]
    iron_block = next(value["formula_ids"][0] for value in members.values() if value["name"] == "异铁块")
    assert family.quote("workshop_formula_device[020]", iron_block)["selected"]
    assert not family.quote(IRON_FAMILY, iron_block)["selected"]
    assert len([value for value in members.values() if not value["formula_ids"]]) == 6
    assert family.rules[CRYSTAL_FAMILY].formula_ids == ("build", "high")


def test_known_cost_and_relative_probability_compose_before_base_probability_and_cap():
    values = tables(cost_rule=CRYSTAL)
    add_buff(values, "authored-fixed", "副产品的产出概率提升50%")
    values["building_data"]["chars"]["char_staff_third"]["buffChar"].append({
        "buffData": [{"buffId": "authored-fixed", "cond": {"phase": 0, "level": 1}}]})
    source = data(values)
    recipe = source.building_workshop_catalog.recipe("build")
    result = source.building_workshop_skill_catalog.terms("char_staff_third", phase=0, level=1, recipe=recipe,
        family=source.building_workshop_family_catalog, selection=source.building_workshop_selection_catalog)
    assert result.ap_cost == recipe.ap_cost - source.building_staff_catalog.display_factor
    assert result.probability == Fraction(23, 100)
    values["building_data"]["workshopFormulas"]["build"]["extraOutcomeRate"] = 0.9
    changed = data(values)
    result = changed.building_workshop_skill_catalog.terms("char_staff_third", phase=0, level=1,
        recipe=changed.building_workshop_catalog.recipe("build"), family=changed.building_workshop_family_catalog,
        selection=changed.building_workshop_selection_catalog)
    assert result.probability == 1


def test_new_catalog_is_immutable_and_does_not_rewrite_fixed_or_cost_selection_identities():
    values = tables()
    source = data(values)
    fixed, selected = source.building_workshop_skill_catalog, source.building_workshop_selection_catalog
    before = fixed.definition(), selected.definition()
    family = source.building_workshop_family_catalog
    exported = family.definition()
    exported["rules"].clear()
    values["building_data"]["buffs"].clear()
    assert len(family.rules) == 8 and fixed.definition() == before[0] and selected.definition() == before[1]
    assert set(REGISTERED) <= fixed.unsupported.keys()
    with pytest.raises(TypeError):
        family.rules[CRYSTAL_FAMILY] = family.rules[IRON_FAMILY]
    with pytest.raises(FrozenInstanceError):
        family.rules[CRYSTAL_FAMILY].probability_bonus = 0


@pytest.mark.parametrize("damage", [
    "missing-name", "ambiguous-name", "item-id", "item-type", "missing-products", "object-products",
    "unknown-formula", "other-output", "duplicate-reference", "missing-backlink", "wrong-category",
    "changed-statement", "wrong-room", "wrong-target", "bool-unit", "zero-unit",
])
def test_incomplete_or_ambiguous_data_refuses_the_whole_catalog(damage):
    values = tables()
    items, building = values["item_table"]["items"], values["building_data"]
    item = items["crafted"]
    if damage == "missing-name":
        item["name"] = "renamed"
    elif damage == "ambiguous-name":
        items["ambiguous"] = {**copy.deepcopy(item), "itemId": "ambiguous"}
    elif damage == "item-id":
        item["itemId"] = "other"
    elif damage == "item-type":
        item["itemType"] = "GOLD"
    elif damage == "missing-products":
        del item["buildingProductList"]
    elif damage == "object-products":
        item["buildingProductList"] = {}
    elif damage == "unknown-formula":
        item["buildingProductList"][0]["formulaId"] = "absent"
    elif damage == "other-output":
        item["buildingProductList"][0]["formulaId"] = "high"
    elif damage == "duplicate-reference":
        item["buildingProductList"] *= 2
    elif damage == "missing-backlink":
        item["buildingProductList"] = []
    elif damage == "wrong-category":
        building["workshopFormulas"]["build"].update(formulaType="F_BUILDING", buffType="W_BUILDING")
    elif damage == "changed-statement":
        building["buffs"][CRYSTAL_FAMILY]["description"] += "，附带未实现的条件"
    elif damage == "wrong-room":
        building["buffs"][CRYSTAL_FAMILY]["roomType"] = "DORMITORY"
    elif damage == "wrong-target":
        building["buffs"][CRYSTAL_FAMILY]["targets"] = ["F_BUILDING"]
    else:
        building["manpowerDisplayFactor"] = True if damage == "bool-unit" else 0
    with pytest.raises(ValueError):
        validate_table(building, items, values["stage_table"]["stages"])


def test_version_identity_source_object_and_optional_absence_are_enforced():
    legacy = legacy_tables()
    assert validate_table(legacy["building_data"], legacy["item_table"]["items"], legacy["stage_table"]["stages"]) is None
    first, other = data(), data(identity="another-version")
    assert first.building_workshop_family_catalog.hash != other.building_workshop_family_catalog.hash
    with pytest.raises(DomainError):
        first.building_workshop_skill_catalog.terms("char_staff_third", phase=0, level=1,
            recipe=first.building_workshop_catalog.recipe("build"), family=other.building_workshop_family_catalog)
    with pytest.raises(ValueError):
        FamilyCatalog(tables()["building_data"], tables()["item_table"]["items"], first.building_workshop_catalog, data_hash="another-version")


def test_saved_probability_tickets_replay_without_new_rolls_and_do_not_change_legacy_input_definitions():
    source = data(tables(cost_rule=CRYSTAL))
    plan = processing.plan(source, frame(), {"3": {"phase": 0, "level": 1}}, "w", "build", 2,
        selection=True, family=True, trace=[{"success": 8, "outcome": 4}, {"success": 9, "outcome": None}]).definition()
    assert plan["schema"] == processing.FAMILY_SCHEMA and plan["probability"] == {"numerator": 9, "denominator": 50}
    assert plan["secondary"] == [{"id": "material", "type": "MATERIAL", "count": 2}]
    assert processing.replay(source, plan).definition() == plan
    assert plan["family_catalog_hash"] == source.building_workshop_family_catalog.hash
    assert BONUSES[CRYSTAL_FAMILY] == Fraction(4, 5)
