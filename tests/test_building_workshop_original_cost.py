"""Eligibility uses unmodified exact AP and category, independently of cost selection."""

import copy
from dataclasses import FrozenInstanceError
from fractions import Fraction

import pytest
from workshop_original_cost_fixture import UNIT, data, frame, tables
from workshop_processing_fixture import add_buff
from workshop_processing_fixture import tables as legacy_tables
from workshop_selected_fixture import IRON

from terralocal.server.domain import building_workshop_processing as processing
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.building_workshop_original_cost import (
    RULE,
    OriginalCostCatalog,
    validate_table,
)


@pytest.mark.parametrize("formula,selected,probability", [("skill", True, Fraction(19, 100)),
    ("build", False, Fraction(3, 20)), ("high", False, Fraction(3, 20)),
    ("chip", False, Fraction(3, 20)), ("self", False, Fraction(3, 20))])
def test_exact_original_cost_and_category(formula, selected, probability):
    subject = data()
    catalog, fixed = subject.building_workshop_original_cost_catalog, subject.building_workshop_skill_catalog
    recipe = subject.building_workshop_catalog.recipe(formula)
    quote = catalog.quote(RULE, formula)
    terms = fixed.terms("char_staff_third", phase=0, level=1, recipe=recipe, original_cost=catalog)
    assert quote["selected"] is selected and quote["original_ap_cost"] == recipe.ap_cost
    assert terms.probability == probability and terms.ap_cost == recipe.ap_cost and terms.gold_cost == recipe.gold_cost


@pytest.mark.parametrize("offset,selected", [(-1, False), (0, True), (1, False)])
def test_raw_cost_is_not_rounded_into_the_condition(offset, selected):
    values = tables()
    values["building_data"]["workshopFormulas"]["skill"]["apCost"] = 2 * UNIT + offset
    assert data(values).building_workshop_original_cost_catalog.quote(RULE, "skill")["selected"] is selected


@pytest.mark.parametrize("mode,formula,cost,probability", [("reduce-two", "skill", 1, Fraction(19, 100)),
    ("divide-four", "build", 2, Fraction(3, 20))])
def test_cost_modifiers_do_not_change_original_eligibility(mode, formula, cost, probability):
    values = tables()
    if mode == "reduce-two":
        rule = IRON
    else:
        rule = "authored-divide-four"
        add_buff(values, rule, "心情消耗为4的配方全部除以2心情消耗", scope="精英材料")
    values["building_data"]["chars"]["char_staff_third"]["buffChar"].append({"buffData": [
        {"buffId": rule, "cond": {"phase": 0, "level": 1}}]})
    subject = data(values)
    terms = subject.building_workshop_skill_catalog.terms("char_staff_third", phase=0, level=1,
        recipe=subject.building_workshop_catalog.recipe(formula), original_cost=subject.building_workshop_original_cost_catalog,
        selection=subject.building_workshop_selection_catalog if mode == "reduce-two" else None)
    assert terms.ap_cost == cost * UNIT and terms.probability == probability


def test_plan_saves_quote_and_exact_success_boundary_without_other_effects():
    subject, current = data(), frame()
    before = copy.deepcopy(current)
    plan = processing.plan(subject, current, {"3": {"phase": 0, "level": 1}}, "w", "skill", 2,
        original_cost=True, trace=[{"success": 18, "outcome": 0}, {"success": 19, "outcome": None}]).definition()
    assert plan["schema"] == processing.ORIGINAL_COST_SCHEMA
    assert plan["probability"] == {"numerator": 19, "denominator": 100}
    assert plan["primary"] == {"id": "skill_result", "type": "MATERIAL", "count": 4}
    assert plan["secondary"] == [{"id": "secondary", "type": "MATERIAL", "count": 1}]
    assert plan["original_cost_quotes"][RULE]["selected"] is True
    assert plan["frame_after"]["workers"]["3"]["ap"] == {"numerator": 20 * UNIT, "denominator": 1}
    assert processing.replay(subject, plan).definition() == plan and current == before


def test_source_is_immutable_and_does_not_change_prior_catalogs():
    subject = data()
    catalogs = [subject.building_workshop_skill_catalog, subject.building_workshop_selection_catalog,
        subject.building_workshop_family_catalog, subject.building_workshop_environment_catalog, subject.building_workshop_outcome_catalog]
    prior = [catalog.definition() for catalog in catalogs]
    catalog = subject.building_workshop_original_cost_catalog
    value = catalog.definition()
    value["rules"].clear()
    assert len(catalog.rules) == 1 and [row.definition() for row in catalogs] == prior
    with pytest.raises(TypeError):
        catalog.rules[RULE] = None
    with pytest.raises(FrozenInstanceError):
        catalog.rules[RULE].original_units = 4
    with pytest.raises(DomainError):
        subject.building_workshop_skill_catalog.terms("char_staff_third", phase=0, level=1,
            recipe=subject.building_workshop_catalog.recipe("skill"))


@pytest.mark.parametrize("damage", ["text", "extra-clause", "targets", "duplicate-target", "room", "id"])
def test_incomplete_or_changed_semantics_are_rejected(damage):
    values = tables()
    raw = values["building_data"]["buffs"][RULE]
    if damage == "text":
        raw["description"] = raw["description"].replace("额外提升40%", "额外提升50%")
    elif damage == "extra-clause":
        raw["description"] += "，并改变未知状态"
    elif damage == "targets":
        raw["targets"] = ["F_BUILDING"]
    elif damage == "duplicate-target":
        raw["targets"] *= 2
    elif damage == "room":
        raw["roomType"] = "DORMITORY"
    else:
        raw["buffId"] = "unknown"
    with pytest.raises(ValueError):
        validate_table(values["building_data"], values["character_table"], values["item_table"]["items"], values["stage_table"]["stages"])


def test_optional_absence_and_exact_version_object_binding():
    values = legacy_tables()
    assert validate_table(values["building_data"], values["character_table"], values["item_table"]["items"], values["stage_table"]["stages"]) is None
    subject = data()
    for other in (data(identity="other-version"), data()):
        with pytest.raises(DomainError):
            subject.building_workshop_skill_catalog.terms("char_staff_third", phase=0, level=1,
                recipe=subject.building_workshop_catalog.recipe("skill"), original_cost=other.building_workshop_original_cost_catalog)
    values = tables()
    with pytest.raises(ValueError):
        OriginalCostCatalog(values["building_data"], subject.building_workshop_catalog, subject.building_staff_catalog, data_hash="another")
