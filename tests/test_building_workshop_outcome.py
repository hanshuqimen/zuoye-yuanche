"""Only a realized eligible byproduct changes; random tickets and old source identities do not."""

import copy
from dataclasses import FrozenInstanceError
from fractions import Fraction

import pytest
from workshop_outcome_fixture import IRON, POLY, ROCK, UNIT, data, frame, tables, target
from workshop_processing_fixture import add_buff
from workshop_processing_fixture import tables as legacy_tables

from terralocal.server.domain import building_workshop_processing as processing
from terralocal.server.domain import building_workshop_state as source
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.building_workshop_outcome import OutcomeCatalog, validate_table


@pytest.mark.parametrize("rule", [POLY, IRON, ROCK])
def test_each_exact_target_changes_only_realized_T3_and_preserves_count_and_primary(rule):
    values = tables(rule=rule)
    subject = data(values)
    catalog = subject.building_workshop_outcome_catalog
    before = copy.deepcopy(frame())
    result = processing.plan(subject, before, {"3": {"phase": 0, "level": 1}}, "w", "build", 4,
        outcome=True, trace=[{"success": 0, "outcome": 0}, {"success": 0, "outcome": 2},
            {"success": 0, "outcome": 5}, {"success": 1, "outcome": None}]).definition()
    assert result["schema"] == processing.OUTCOME_SCHEMA and result["probability"] == {"numerator": 1, "denominator": 10}
    assert result["primary"] == {"id": "crafted", "type": "MATERIAL", "count": 4}
    assert result["secondary"] == [{"id": target(values, rule), "type": "MATERIAL", "count": 1},
        {"id": "material", "type": "MATERIAL", "count": 2}, {"id": "crafted", "type": "MATERIAL", "count": 1}]
    assert [quote["selected"] for quote in result["outcome_quotes"]] == [True, False, False]
    assert [quote["index"] for quote in result["outcome_quotes"]] == [0, 1, 2]
    assert result["outcome_quotes"][0]["original"]["id"] == "secondary"
    assert result["outcome_configuration"] == catalog.configuration([rule], "build")
    assert result["frame_after"]["workers"]["3"]["ap"] == {"numerator": 8 * UNIT, "denominator": 1}
    assert before == frame() and processing.replay(subject, result).definition() == result


@pytest.mark.parametrize("formula", ["chip", "self"])
def test_T3_from_other_formula_categories_is_never_replaced(formula):
    subject = data()
    catalog = subject.building_workshop_outcome_catalog
    assert subject.building_workshop_catalog.recipe(formula).formula_type != "F_EVOLVE"
    quote = catalog.quote([POLY], formula, item_id="secondary", count=1)
    assert not quote["selected"] and quote["result"] == quote["original"]
    result = processing.plan(subject, frame(), {"3": {"phase": 0, "level": 1}}, "w", formula, 1,
        outcome=True, trace=[{"success": 0, "outcome": 0}]).definition()
    assert result["secondary"] == [{"id": "secondary", "type": "MATERIAL", "count": 1}]


def test_exact_original_weight_boundaries_and_success_denominator_are_used_without_extra_rolls():
    subject, draws, tickets = data(), [], iter([0, 1, 0, 2, 0, 4, 0, 5, 0, 6, 1])

    def roll(upper):
        draws.append(upper)
        return next(tickets)

    result = processing.plan(subject, frame(), {"3": {"phase": 0, "level": 1}}, "w", "skill", 6,
        outcome=True, randbelow=roll).definition()
    assert draws == [10, 7] * 5 + [10]
    assert [row["id"] for row in result["secondary"]] == [subject.building_workshop_outcome_catalog.rules[POLY].item_id,
        "material", "material", "crafted", "crafted"]
    assert result["trace"][-1] == {"success": 1, "outcome": None}


def test_source_is_explicit_immutable_and_does_not_rewrite_fixed_or_prior_catalogs():
    subject = data()
    old = tuple(value.definition() for value in (subject.building_workshop_skill_catalog,
        subject.building_workshop_selection_catalog, subject.building_workshop_family_catalog, subject.building_workshop_environment_catalog))
    catalog = subject.building_workshop_outcome_catalog
    definition = catalog.definition()
    definition["rules"].clear()
    assert len(catalog.rules) == 3
    with pytest.raises(TypeError):
        catalog.rules[POLY] = catalog.rules[IRON]
    with pytest.raises(FrozenInstanceError):
        catalog.rules[POLY].item_id = "material"
    with pytest.raises(DomainError, match="当前加工技能"):
        subject.building_workshop_skill_catalog.terms("char_staff_third", phase=0, level=1,
            recipe=subject.building_workshop_catalog.recipe("build"))
    assert old == tuple(value.definition() for value in (subject.building_workshop_skill_catalog,
        subject.building_workshop_selection_catalog, subject.building_workshop_family_catalog, subject.building_workshop_environment_catalog))


@pytest.mark.parametrize("damage", ["text", "target", "buff-id", "room", "missing-item", "ambiguous-item", "target-tier",
    "pool-tier", "missing-pool-tier", "reference", "missing-reference"])
def test_incomplete_semantics_identity_quality_or_bidirectional_reference_rejects_source(damage):
    values = tables()
    building, items = values["building_data"], values["item_table"]["items"]
    material = target(values, POLY)
    if damage == "text":
        building["buffs"][POLY]["description"] += "，额外触发一次"
    elif damage == "target":
        building["buffs"][POLY]["targets"] = ["F_BUILDING"]
    elif damage == "buff-id":
        building["buffs"][POLY]["buffId"] = "unknown"
    elif damage == "room":
        building["buffs"][POLY]["roomType"] = "DORMITORY"
    elif damage == "missing-item":
        items[material]["name"] = "Other name"
    elif damage == "ambiguous-item":
        items["secondary"]["name"] = items[material]["name"]
    elif damage == "target-tier":
        items[material]["rarity"] = "TIER_4"
    elif damage == "pool-tier":
        items["secondary"]["rarity"] = "TIER_UNKNOWN"
    elif damage == "missing-pool-tier":
        del items["secondary"]["rarity"]
    elif damage == "reference":
        items[material]["buildingProductList"] = [{"roomType": "WORKSHOP", "formulaId": "build"}]
    else:
        items[material]["buildingProductList"] = []
    with pytest.raises(ValueError):
        validate_table(building, values["character_table"], items, values["stage_table"]["stages"])


@pytest.mark.parametrize("buffs,item_id,count", [([POLY, POLY], "secondary", 1), (["unknown"], "secondary", 1),
    ([POLY], "secondary", True), ([POLY], "secondary", 2), ([POLY], "not-in-pool", 1)])
def test_invalid_realized_pool_identity_quantity_or_rule_is_not_a_grant(buffs, item_id, count):
    with pytest.raises(DomainError):
        data().building_workshop_outcome_catalog.quote(buffs, "build", item_id=item_id, count=count)


def test_conflicting_targets_are_rejected_before_any_rng_and_inactive_target_does_not_change_chance():
    subject = data(tables(second=IRON))
    with pytest.raises(DomainError) as error:
        processing.plan(subject, frame(), {"3": {"phase": 0, "level": 1}}, "w", "build", 1, outcome=True,
            randbelow=lambda upper: pytest.fail("Conflicting targets must be rejected before RNG"))
    assert error.value.code == "BUILDING_WORKSHOP_OUTCOME_COMPOSITION_UNVERIFIED"
    result = data(tables(level=3))
    before = processing.plan(result, frame(), {"3": {"phase": 0, "level": 1}}, "w", "build", 1,
        trace=[{"success": 0, "outcome": 0}]).definition()
    after = processing.plan(result, frame(), {"3": {"phase": 0, "level": 1}}, "w", "build", 1,
        outcome=True, trace=before["trace"]).definition()
    assert before["secondary"] == after["secondary"] and not after["outcome_quotes"][0]["selected"]


def test_optional_absence_and_cross_version_or_cross_object_bindings_remain_strict():
    legacy = legacy_tables()
    assert validate_table(legacy["building_data"], legacy["character_table"], legacy["item_table"]["items"], legacy["stage_table"]["stages"]) is None
    subject, other = data(), data(identity="other-outcome-version")
    for catalog in (other.building_workshop_outcome_catalog, data().building_workshop_outcome_catalog):
        with pytest.raises(DomainError):
            subject.building_workshop_skill_catalog.terms("char_staff_third", phase=0, level=1,
                recipe=subject.building_workshop_catalog.recipe("build"), outcome=catalog)
    values = tables()
    with pytest.raises(ValueError):
        OutcomeCatalog(values["building_data"], values["item_table"]["items"], subject.building_workshop_catalog,
            subject.building_staff_catalog, data_hash="other-outcome-version")


def test_probability_and_cost_modifiers_compose_without_changing_outcome_roll_contract():
    values = tables()
    add_buff(values, "authored-fixed-probability", "副产品的产出概率提升80%")
    values["building_data"]["chars"]["char_staff_third"]["buffChar"].append({"buffData": [
        {"buffId": "authored-fixed-probability", "cond": {"phase": 0, "level": 1}}]})
    subject = data(values)
    terms = subject.building_workshop_skill_catalog.terms("char_staff_third", phase=0, level=1,
        recipe=subject.building_workshop_catalog.recipe("build"), outcome=subject.building_workshop_outcome_catalog)
    assert terms.probability == Fraction(9, 50) and terms.ap_cost == 4 * UNIT
    context = source.context(subject, {"3": {"char_id": "char_staff_third", "phase": 0, "level": 1}}, outcome=True)
    assert source.outcome_enabled({"workshop_context": context}) and not source.environment_enabled({"workshop_context": context})
