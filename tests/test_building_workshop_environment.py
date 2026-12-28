"""Dorm thresholds and grouping use current exact AP, with no source substitution."""

import copy
from dataclasses import FrozenInstanceError
from fractions import Fraction

import pytest
from workshop_environment_fixture import COMPANION, COST, DORM4, DORM12, DORM20, UNIT, data, frame, tables
from workshop_processing_fixture import tables as legacy_tables

from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.building_workshop_environment import EnvironmentCatalog, validate_table


@pytest.mark.parametrize("rule,threshold", [(DORM4, 4), (DORM12, 12), (DORM20, 20)])
def test_each_inclusive_threshold_uses_fractions_and_only_dorm_occupancy(rule, threshold):
    source = data(tables(rule=rule))
    environment = source.building_workshop_environment_catalog
    current = frame([0, threshold * UNIT, threshold * UNIT + Fraction(1, 2)], outside_ap=0)
    before = copy.deepcopy(current)
    quote = environment.quote(rule, "build", current)
    assert quote["eligible_worker_ids"] == ["100", "101"] and quote["groups"] == 2
    assert quote["probability_bonus"] == {"numerator": 1, "denominator": 10}
    assert quote["ap_reduction"] == 0 and current == before
    term = source.building_workshop_skill_catalog.terms("char_staff_third", phase=0, level=1,
        recipe=source.building_workshop_catalog.recipe("build"), environment=environment, frame=current)
    assert term.probability == Fraction(11, 100)
    other = environment.quote(rule, "chip", current)
    assert not other["matching_recipe"] and other["probability_bonus"] == {"numerator": 0, "denominator": 1}


@pytest.mark.parametrize("count,reduction", [(0, 0), (9, 0), (10, 1), (19, 1), (20, 2)])
def test_complete_ten_person_groups_reduce_only_original_four_cost(count, reduction):
    source = data(tables(rule=COST))
    current, environment = frame([12 * UNIT] * count), source.building_workshop_environment_catalog
    quote = environment.quote(COST, "build", current)
    assert quote["groups"] == reduction and quote["ap_reduction"] == reduction * UNIT
    result = source.building_workshop_skill_catalog.terms("char_staff_third", phase=0, level=1,
        recipe=source.building_workshop_catalog.recipe("build"), environment=environment, frame=current)
    assert result.ap_cost == (4 - reduction) * UNIT and result.probability == Fraction(1, 10)
    assert not environment.quote(COST, "high", current)["matching_recipe"]
    assert environment.quote(COST, "high", current)["ap_reduction"] == 0


def test_twelfth_unit_boundary_excludes_a_rounded_up_member_and_worker_outside_dorm():
    source = data(tables(rule=COST))
    environment = source.building_workshop_environment_catalog
    current = frame([12 * UNIT] * 9 + [12 * UNIT + Fraction(1, 2)], outside_ap=0)
    assert environment.quote(COST, "build", current)["groups"] == 0
    current["workers"]["109"]["ap"] = 12 * UNIT
    assert environment.quote(COST, "build", current)["groups"] == 1


@pytest.mark.parametrize("present,probability", [(False, Fraction(3, 20)), (True, Fraction(4, 25))])
def test_named_companion_is_a_dorm_condition_and_keeps_base_bonus_for_every_category(present, probability):
    source = data(tables(rule=COMPANION))
    current = frame([24 * UNIT], companion=present)
    environment, skills = source.building_workshop_environment_catalog, source.building_workshop_skill_catalog
    for formula in ("build", "chip", "skill", "high"):
        result = skills.terms("char_staff_third", phase=0, level=1, recipe=source.building_workshop_catalog.recipe(formula),
            environment=environment, frame=current)
        assert result.probability == probability
    if present:
        current["workers"]["100"].update(slot_id="", index=-1)
        result = skills.terms("char_staff_third", phase=0, level=1, recipe=source.building_workshop_catalog.recipe("build"),
            environment=environment, frame=current)
        assert result.probability == Fraction(3, 20)


def test_cost_and_probability_conditions_share_one_unchanged_twenty_person_snapshot():
    source = data(tables(rule=COST, second=DORM12))
    current = frame([12 * UNIT] * 20)
    result = source.building_workshop_skill_catalog.terms("char_staff_third", phase=0, level=1,
        recipe=source.building_workshop_catalog.recipe("build"), environment=source.building_workshop_environment_catalog, frame=current)
    assert result.ap_cost == 2 * UNIT and result.probability == Fraction(1, 5)
    assert all(value["ap"] == 12 * UNIT for key, value in current["workers"].items() if key != "3")


def test_environment_catalog_does_not_mutate_fixed_family_or_selection_definitions_and_is_immutable():
    source = data()
    environment = source.building_workshop_environment_catalog
    fixed, family, selected = source.building_workshop_skill_catalog, source.building_workshop_family_catalog, source.building_workshop_selection_catalog
    frozen = fixed.definition(), family.definition(), selected.definition()
    value = environment.definition()
    value["rules"].clear()
    assert len(environment.rules) == 5 and (fixed.definition(), family.definition(), selected.definition()) == frozen
    with pytest.raises(TypeError):
        environment.rules[DORM4] = environment.rules[DORM20]
    with pytest.raises(FrozenInstanceError):
        environment.rules[DORM4].threshold_units = 24
    with pytest.raises(DomainError):
        fixed.terms("char_staff_third", phase=0, level=1, recipe=source.building_workshop_catalog.recipe("build"))


@pytest.mark.parametrize("damage", ["statement", "targets", "duplicate-target", "room", "buff-id", "missing-companion", "ambiguous-companion", "missing-base-companion"])
def test_changed_semantics_or_named_identity_refuses_the_whole_source(damage):
    values = tables()
    building, characters = values["building_data"], values["character_table"]
    if damage == "statement":
        building["buffs"][DORM4]["description"] += "，并附带另一个未知条件"
    elif damage == "targets":
        building["buffs"][DORM4]["targets"] = ["F_BUILDING"]
    elif damage == "duplicate-target":
        building["buffs"][DORM4]["targets"] *= 2
    elif damage == "room":
        building["buffs"][DORM4]["roomType"] = "DORMITORY"
    elif damage == "buff-id":
        building["buffs"][DORM4]["buffId"] = "unknown"
    elif damage == "missing-companion":
        characters["char_other"]["name"] = "Other"
    elif damage == "ambiguous-companion":
        characters["char_synthetic"]["name"] = "白铁"
    else:
        del building["chars"]["char_other"]
    with pytest.raises(ValueError):
        validate_table(building, characters, values["item_table"]["items"], values["stage_table"]["stages"])


def test_absence_remains_optional_and_cross_version_or_cross_object_terms_are_rejected():
    old = legacy_tables()
    assert validate_table(old["building_data"], old["character_table"], old["item_table"]["items"], old["stage_table"]["stages"]) is None
    source, other = data(), data(identity="other-version")
    assert source.building_workshop_environment_catalog.hash != other.building_workshop_environment_catalog.hash
    with pytest.raises(DomainError):
        source.building_workshop_skill_catalog.terms("char_staff_third", phase=0, level=1,
            recipe=source.building_workshop_catalog.recipe("build"), environment=other.building_workshop_environment_catalog, frame=frame())
    values = tables()
    with pytest.raises(ValueError):
        EnvironmentCatalog(values["building_data"], values["character_table"], source.building_workshop_catalog,
            source.building_staff_catalog, source.building_morale_rules, data_hash="another-version")


@pytest.mark.parametrize("damage", ["missing", "bool-ap", "over-capacity", "unknown-slot", "unknown-worker"])
def test_environment_never_substitutes_empty_dorm_for_missing_or_invalid_full_frame(damage):
    source = data()
    current = frame([0])
    if damage == "missing":
        current = None
    elif damage == "bool-ap":
        current["workers"]["100"]["ap"] = True
    elif damage == "over-capacity":
        current = frame([0] * 21)
    elif damage == "unknown-slot":
        current["workers"]["100"]["slot_id"] = "unknown"
    else:
        current["workers"]["100"]["char_id"] = "unknown"
    with pytest.raises(DomainError):
        source.building_workshop_skill_catalog.terms("char_staff_third", phase=0, level=1,
            recipe=source.building_workshop_catalog.recipe("build"), environment=source.building_workshop_environment_catalog, frame=current)
