"""Independent qualification, complete semantics and source-integrity checks."""

import copy
from dataclasses import FrozenInstanceError
from fractions import Fraction

import pytest
from training_skills_fixture import UNIT, add, data, groups, instructor, tables

from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.building_training_skills import ALL, PROFESSIONS, TrainingSkillCatalog


def quote(catalog, member=None, *, trainee="student", target=1, running=True):
    return catalog.quote(instructor() if member is None else member,
        trainee_char_id=trainee, target_level=target, running=running)


@pytest.mark.parametrize("label,profession", list(PROFESSIONS.items()))
def test_all_professions_use_full_description_and_targets_instead_of_skill_id(label, profession):
    values = tables()
    values["character_table"]["student"]["profession"] = profession
    add(values, "unrelated-id", f"进驻训练室协助位时，{label}干员的专精技能训练速度+60%", [profession], 60)
    groups(values, [("unrelated-id", 0, 1)])
    catalog = data(values).catalog
    assert quote(catalog).speed == Fraction(33, 20)
    other = "caster" if profession != "CASTER" else "sniper"
    assert quote(catalog, trainee=other).speed == Fraction(21, 20)


@pytest.mark.parametrize("phase,target,expected,cost", [(0, 1, Fraction(13, 10), 0),
    (1, 1, Fraction(9, 5), 0), (1, 2, Fraction(27, 20), 0),
    (2, 1, Fraction(9, 5), 0), (2, 3, Fraction(9, 5), 1)])
def test_qualification_group_replaces_old_buff_and_separate_cost_group_adds(phase, target, expected, cost):
    terms = quote(data().catalog, instructor(phase=phase), target=target)
    assert terms.speed == expected and terms.additional_ap_per_hour == cost
    assert "universal" not in terms.active_buffs if phase > 0 else terms.active_buffs == ("universal",)


@pytest.mark.parametrize("target,expected", [(1, Fraction(21, 20)), (2, Fraction(21, 20)), (3, Fraction(7, 4))])
def test_grade_only_rule_uses_requested_target_grade(target, expected):
    values = tables()
    groups(values, [("third", 0, 1)])
    assert quote(data(values).catalog, target=target).speed == expected


@pytest.mark.parametrize("trainee,expected", [("student", Fraction(9, 5)), ("lord", Fraction(27, 20)),
    ("sniper", Fraction(21, 20))])
def test_subclass_speed_requires_imported_branch_and_matching_profession(trainee, expected):
    values = tables()
    groups(values, [("branch", 0, 1)])
    assert quote(data(values).catalog, trainee=trainee).speed == expected


def test_dual_profession_speed_does_not_narrow_separate_unconditional_morale_clause():
    values = tables()
    groups(values, [("dual", 0, 1)])
    catalog = data(values).catalog
    for trainee in ("student", "sniper"):
        terms = quote(catalog, trainee=trainee)
        assert terms.speed == Fraction(31, 20) and terms.additional_ap_per_hour == 1
    terms = quote(catalog, trainee="caster")
    assert terms.speed == Fraction(21, 20) and terms.additional_ap_per_hour == 1


@pytest.mark.parametrize("trainee,target,extra", [("student", 3, 1), ("student", 2, 0), ("sniper", 3, 0)])
def test_explicit_cost_condition_is_separate_from_unconditional_assistant_bonus(trainee, target, extra):
    values = tables()
    groups(values, [("cost", 0, 1)])
    terms = quote(data(values).catalog, trainee=trainee, target=target)
    assert terms.speed == Fraction(21, 20) and terms.additional_ap_per_hour == extra


@pytest.mark.parametrize("ap,running,effective", [(0, True, False), (10, True, False),
    (Fraction(21, 2), True, True), (UNIT, False, False)])
def test_idle_and_exact_fatigue_threshold_control_both_bonus_and_extra_cost(ap, running, effective):
    values = tables()
    groups(values, [("dual", 0, 1)])
    terms = quote(data(values).catalog, instructor(ap=ap), running=running)
    assert terms.effective is effective
    assert terms.speed == (Fraction(31, 20) if effective else 1)
    assert terms.additional_ap_per_hour == (1 if effective else 0)


def test_absent_or_skillless_assistant_has_only_the_applicable_base_bonus():
    catalog = data().catalog
    absent = catalog.quote(None, trainee_char_id="student", target_level=1, running=True)
    assert absent.speed == 1 and absent.working is False
    assert quote(catalog, instructor(char="caster")).speed == Fraction(21, 20)


@pytest.mark.parametrize("trainee,running,ap", [("student", True, UNIT), ("caster", True, 0), ("sniper", False, UNIT)])
def test_unknown_whole_skill_is_never_silently_ignored_for_mismatch_fatigue_or_idle(trainee, running, ap):
    values = tables()
    groups(values, [("unsupported", 0, 1)])
    with pytest.raises(DomainError) as failure:
        quote(data(values).catalog, instructor(ap=ap), trainee=trainee, running=running)
    assert failure.value.code == "TRAINING_ASSIST_SKILL_UNSUPPORTED"


@pytest.mark.parametrize("damage", ["extra-clause", "efficiency", "target", "duplicate-target", "unmapped-branch"])
def test_partial_or_inconsistent_semantics_do_not_compile_to_a_plausible_base_speed(damage):
    values = tables()
    raw = values["building_data"]["buffs"]["branch"]
    groups(values, [("branch", 0, 1)])
    if damage == "extra-clause":
        raw["description"] += "，并重置未知累计"
    elif damage == "efficiency":
        raw["efficiency"] = 45
    elif damage == "target":
        raw["targets"] = ["CASTER"]
    elif damage == "duplicate-target":
        raw["targets"] *= 2
    else:
        values["subclasses"].pop("fighter")
    catalog = data(values).catalog
    assert "branch" in catalog.unsupported and "branch" not in catalog.rules
    with pytest.raises(DomainError):
        quote(catalog)


def test_ambiguous_branch_name_and_cross_profession_reference_are_not_guessed():
    values = tables()
    values["subclasses"]["lord"]["subProfessionName"] = "斗士"
    assert "branch" in data(values).catalog.unsupported
    values = tables()
    for raw in values["character_table"].values():
        if raw["subProfessionId"] == "fighter":
            raw["profession"] = "SNIPER"
    with pytest.raises(ValueError):
        data(values)


def test_source_objects_are_immutable_detached_and_preserve_staff_identity():
    subject = data()
    catalog, old_hash = subject.catalog, subject.staff.hash
    expected = quote(catalog).definition()
    detached = catalog.definition()
    detached["rules"].clear()
    subject.values["building_data"]["buffs"]["universal"]["description"] = "changed"
    subject.staff.characters["teacher"]["groups"].clear()
    assert quote(catalog).definition() == expected and subject.staff.hash == old_hash
    with pytest.raises(TypeError):
        catalog.rules["universal"] = None
    with pytest.raises(FrozenInstanceError):
        catalog.basic_speed = Fraction(1)
    with pytest.raises(FrozenInstanceError):
        catalog.rules["universal"].base_speed = Fraction(1)


@pytest.mark.parametrize("change", ["version", "basic-bool", "basic-negative", "missing-basic"])
def test_missing_or_mismatched_training_source_fails_admission(change):
    subject = data()
    table = copy.deepcopy(subject.values["building_data"])
    identity = "different-version" if change == "version" else subject.staff.data_hash
    if change == "basic-bool":
        table["trainingData"]["basicSpeedBuff"] = True
    elif change == "basic-negative":
        table["trainingData"]["basicSpeedBuff"] = -0.05
    elif change == "missing-basic":
        table["trainingData"].clear()
    with pytest.raises(ValueError):
        TrainingSkillCatalog(table, subject.values["character_table"], subject.staff, data_hash=identity)


@pytest.mark.parametrize("member,trainee,target,running", [
    (instructor(phase=True), "student", 1, True), (instructor(level=0), "student", 1, True),
    (instructor(ap=True), "student", 1, True), (instructor(ap=0.5), "student", 1, True),
    (instructor(ap=25 * UNIT), "student", 1, True), (instructor(char="missing"), "student", 1, True),
    (instructor(), "missing", 1, True), (instructor(), "student", True, True),
    (instructor(), "student", 4, True), (instructor(), "student", 1, 1)])
def test_quote_rejects_boolean_float_foreign_or_out_of_range_inputs(member, trainee, target, running):
    with pytest.raises(DomainError):
        quote(data().catalog, member, trainee=trainee, target=target, running=running)


def test_universal_targets_must_be_the_complete_distinct_profession_set():
    values = tables()
    values["building_data"]["buffs"]["universal"]["targets"] = list(ALL[:-1])
    assert "universal" in data(values).catalog.unsupported


def test_stale_staff_catalog_cannot_hide_changed_training_source():
    subject = data()
    values = copy.deepcopy(subject.values)
    values["building_data"]["buffs"]["universal"]["efficiency"] = 50
    with pytest.raises(ValueError):
        TrainingSkillCatalog(values["building_data"], values["character_table"], subject.staff,
            data_hash=subject.staff.data_hash, subclasses=values["subclasses"])


@pytest.mark.parametrize("field,value", [("profession", None), ("subProfessionId", 1)])
def test_malformed_trainee_identity_never_becomes_a_default_profession(field, value):
    values = tables()
    values["character_table"]["student"][field] = value
    with pytest.raises(ValueError):
        data(values)


def test_duplicate_active_skill_sources_cannot_double_the_effect():
    values = tables()
    groups(values, [("universal", 0, 1)], [("universal", 1, 1)])
    with pytest.raises(DomainError) as failure:
        quote(data(values).catalog, instructor(phase=1))
    assert failure.value.code == "TRAINING_ASSIST_SOURCE_INVALID"
