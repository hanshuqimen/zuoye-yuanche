"""Scope, unlock replacement and exact fixed recipe terms independent of old skill saves."""

import copy
from dataclasses import FrozenInstanceError
from fractions import Fraction

import pytest
from workshop_processing_fixture import UNIT, add_buff, data, groups, tables

from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.building_skill_effects import SkillEffectCatalog
from terralocal.server.gamedata.building_workshop_skills import WorkshopSkills, catalog, compile_buff


def terms(source, recipe="build", level=1):
    return source.building_workshop_skill_catalog.terms(
        "char_synthetic", phase=0, level=level, recipe=source.building_workshop_catalog.recipe(recipe)
    )


def test_relative_bonus_uses_recipe_base_and_not_absolute_percentage_points():
    result = terms(data())
    assert result.probability == Fraction(9, 50)
    assert result.ap_cost == 2 * UNIT and result.gold_cost == 7
    assert result.active_buff_ids == ("probability",)


def test_distinct_groups_add_bonuses_and_free_gold_without_changing_base_ap():
    values = tables()
    add_buff(values, "second", "副产品的产出概率提升20%，同时减免龙门币消耗")
    groups(values, [("probability", 0, 1)], [("second", 0, 1)])
    result = terms(data(values))
    assert result.probability == Fraction(1, 5) and result.gold_cost == 0
    assert result.ap_cost == 2 * UNIT and result.active_buff_ids == ("probability", "second")


def test_newly_unlocked_skill_replaces_earlier_group_instead_of_stacking():
    values = tables()
    add_buff(values, "later", "副产品的产出概率提升100%")
    groups(values, [("probability", 0, 1), ("later", 0, 3)])
    source = data(values)
    assert terms(source, level=2).probability == Fraction(9, 50)
    assert terms(source, level=3).probability == Fraction(1, 5)
    assert terms(source, level=3).active_buff_ids == ("later",)


def test_category_and_original_cost_conditions_use_unmodified_recipe_units():
    values = tables()
    add_buff(values, "probability", "副产品的产出概率提升50%", original=8)
    values["building_data"]["workshopFormulas"]["high"]["apCost"] = 8 * UNIT
    source = data(values)
    assert terms(source).probability == Fraction(1, 10)
    assert terms(source, "high").probability == Fraction(3, 20)
    add_buff(values, "probability", "副产品的产出概率提升80%", scope="技巧概要")
    source = data(values)
    assert terms(source).probability == Fraction(1, 10)
    assert terms(source, "skill").probability == Fraction(9, 50)


@pytest.mark.parametrize(
    ("body", "original", "expected"),
    [
        ("心情消耗为2的配方全部-1心情消耗", 2, 1),
        ("心情消耗为4的配方全部-2心情消耗", 4, 2),
        ("心情消耗为4以上的配方全部-2心情消耗", 8, 6),
        ("心情消耗为4以上的配方全部除以4心情消耗", 8, 2),
        ("相应配方的心情消耗恒定为3", 8, 3),
        ("相应配方全部+2心情消耗", 8, 10),
        ("心情消耗为4的配方全部-2心情消耗", 8, 8),
        ("心情消耗为4以上的配方全部-2心情消耗", 2, 2),
    ],
)
def test_cost_modifiers_are_exact_and_thresholds_do_not_use_room_manpower_factor(body, original, expected):
    values = tables()
    add_buff(values, "probability", body)
    values["building_data"]["workshopFormulas"]["build"]["apCost"] = original * UNIT
    assert terms(data(values)).ap_cost == expected * UNIT


def test_multiple_cost_modifiers_are_not_silently_given_an_unverified_order():
    values = tables()
    add_buff(values, "probability", "相应配方全部+2心情消耗")
    add_buff(values, "second", "相应配方的心情消耗恒定为3")
    groups(values, [("probability", 0, 1)], [("second", 0, 1)])
    with pytest.raises(DomainError, match="顺序") as raised:
        terms(data(values))
    assert raised.value.status == 501


@pytest.mark.parametrize(
    "body",
    [
        "副产品的产出概率提升80%；如果其他干员在宿舍，则额外提升10%",
        "副产品的产出概率提升80%，同时每2次失败恢复1心情",
        "副产品的产出概率额外提升40%",
        "副产品的产出概率提升80%，同时副产品的产出概率提升20%",
        "副产品的产出概率提升1001%",
    ],
)
def test_unknown_or_ambiguous_complete_statements_never_apply_only_the_known_prefix(body):
    values = tables()
    add_buff(values, "probability", body)
    source = data(values)
    assert "probability" in source.building_workshop_skill_catalog.unsupported
    with pytest.raises(DomainError) as raised:
        terms(source)
    assert raised.value.code == "BUILDING_WORKSHOP_SKILL_UNIMPLEMENTED"


def test_mismatched_declared_targets_and_non_workshop_buffs_are_not_compiled():
    values = tables()
    raw = values["building_data"]["buffs"]["probability"]
    raw["targets"] = ["F_EVOLVE"]
    assert compile_buff(raw) is None
    raw["roomType"] = "MEETING"
    assert compile_buff(raw) is None


def test_separate_catalog_is_immutable_and_does_not_change_legacy_global_skill_identity():
    values = tables()
    source = data(values)
    staff = source.building_staff_catalog
    old = SkillEffectCatalog(staff)
    before = copy.deepcopy(old.definition)
    skills = WorkshopSkills(staff, source.building_workshop_catalog)
    exported = skills.definition()
    exported["supported"].clear()
    values["building_data"]["buffs"].clear()
    assert skills.definition()["supported"] and terms(source).probability == Fraction(9, 50)
    assert SkillEffectCatalog(staff).definition == before
    assert SkillEffectCatalog(staff).hash == old.hash
    assert "probability" in old.unsupported
    with pytest.raises(TypeError):
        skills.supported["fake"] = skills.supported["probability"]
    with pytest.raises(FrozenInstanceError):
        skills.hash = "changed"


def test_cross_source_recipe_and_version_mismatch_are_rejected_and_optional_absence_stays_absent():
    source, other = data(), data(identity="other")
    with pytest.raises(ValueError, match="版本"):
        WorkshopSkills(source.building_staff_catalog, other.building_workshop_catalog)
    with pytest.raises(DomainError) as raised:
        source.building_workshop_skill_catalog.terms(
            "char_synthetic", phase=0, level=1, recipe=other.building_workshop_catalog.recipe("build")
        )
    assert raised.value.status == 503
    assert catalog(None) is None


def test_negative_cost_is_rejected_and_probability_is_bounded_as_a_probability():
    values = tables()
    add_buff(values, "probability", "心情消耗为2的配方全部-3心情消耗")
    with pytest.raises(DomainError) as raised:
        terms(data(values))
    assert raised.value.status == 501
    add_buff(values, "probability", "副产品的产出概率提升1000%")
    assert terms(data(values)).probability == 1
