"""Counter thresholds, ordering and conservation, independent from random probability."""

import copy
from dataclasses import FrozenInstanceError
from fractions import Fraction

import pytest
from workshop_bonus_fixture import OWNER, UNIT, catalog, data, tables
from workshop_processing_fixture import tables as legacy_tables

from terralocal.server.domain import building_workshop_bonus as bonus
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.building_workshop_bonus import CAUSE, KARMA, BonusCatalog, validate_table


def make(subject, counts, *, units=4, successes=(False,), phase=1, char_id=OWNER):
    return bonus.plan(subject, char_id, phase=phase, level=1, formula_id="build", paid_ap_cost=units * UNIT,
        before={OWNER: list(counts)}, natural_successes=successes).definition()


@pytest.mark.parametrize("units,cause,karma", [(1, True, False), (2, True, False), (3, True, False),
    (4, True, False), (5, False, False), (6, False, False), (7, False, False), (8, False, True), (9, False, False)])
def test_paid_cost_eligibility_has_inclusive_four_and_exact_eight(units, cause, karma):
    subject = catalog()
    quote = subject.quote(OWNER, phase=1, level=1, formula_id="build", paid_ap_cost=units * UNIT)
    assert [(row["buff_id"], row["eligible"]) for row in quote["rules"]] == [(CAUSE, cause), (KARMA, karma)]
    assert quote["original_ap_cost"] == 2 * UNIT
    assert quote["display_units"] == units


@pytest.mark.parametrize("units,before,after,guaranteed", [(1, (39, 72), (0, 72), True),
    (2, (39, 72), (1, 72), True), (3, (39, 72), (2, 72), True),
    (4, (39, 72), (3, 72), True), (4, (35, 72), (39, 72), False),
    (8, (39, 72), (39, 0), True), (8, (39, 71), (39, 79), False),
    (8, (39, 79), (39, 7), True)])
def test_failure_threshold_triggers_on_this_step_and_preserves_remainder(units, before, after, guaranteed):
    subject = catalog()
    value = make(subject, before, units=units)
    assert value["after"] == {OWNER: list(after)} and value["before"] == {OWNER: list(before)}
    assert value["steps"][0]["guaranteed"] is guaranteed
    assert value["steps"][0]["produces_secondary"] is guaranteed
    assert bonus.replay(subject, value).definition() == value


@pytest.mark.parametrize("units", [1, 2, 3, 4, 8])
def test_natural_success_does_not_consume_or_increase_near_threshold_counters(units):
    value = make(catalog(), (39, 79), units=units, successes=(True,))
    assert value["after"] == value["before"] == {OWNER: [39, 79]}
    assert value["steps"][0]["produces_secondary"] is True
    assert value["steps"][0]["guaranteed"] is False
    assert all(row["gain"] == 0 and not row["guaranteed"] for row in value["steps"][0]["changes"])


def test_cause_and_karma_are_independent_across_recipe_categories_and_batches():
    subject = catalog()
    first = make(subject, (38, 72), units=2)
    second = bonus.plan(subject, OWNER, phase=1, level=1, formula_id="high", paid_ap_cost=8 * UNIT,
        before=first["after"], natural_successes=[False]).definition()
    assert first["after"] == {OWNER: [0, 72]} and second["after"] == {OWNER: [0, 0]}
    assert first["steps"][0]["guaranteed"] and second["steps"][0]["guaranteed"]


def test_six_step_paid_batch_matches_every_split_without_success_reset():
    subject, successes = catalog(), [False, True, False, False, False, False]
    entire = make(subject, (32, 71), successes=successes)
    assert entire["after"] == {OWNER: [12, 71]}
    assert [row["index"] for row in entire["steps"] if row["guaranteed"]] == [2]
    for cut in range(1, len(successes)):
        first = make(subject, (32, 71), successes=successes[:cut])
        second = make(subject, first["after"][OWNER], successes=successes[cut:])
        assert second["after"] == entire["after"]
        assert [row["produces_secondary"] for row in first["steps"] + second["steps"]] == [
            row["produces_secondary"] for row in entire["steps"]]


def test_locked_second_skill_and_non_owner_cannot_accrue_karma():
    subject = catalog()
    locked = make(subject, (39, 72), units=8, phase=0)
    assert locked["after"] == {OWNER: [39, 72]} and not locked["steps"][0]["produces_secondary"]
    unlocked = make(subject, locked["after"][OWNER], units=8, phase=1)
    assert unlocked["after"] == {OWNER: [39, 0]} and unlocked["steps"][0]["guaranteed"]
    unrelated = make(subject, (39, 79), char_id="char_other")
    assert unrelated["after"] == unrelated["before"] and unrelated["steps"][0]["changes"] == []
    assert unrelated["steps"][0]["produces_secondary"] is False


@pytest.mark.parametrize("units", [5, 6, 7, 9])
def test_unmatched_costs_preserve_both_counters(units):
    value = make(catalog(), (39, 79), units=units)
    assert value["after"] == value["before"] and not value["steps"][0]["produces_secondary"]


def test_explicit_initial_bank_and_immutable_sources_do_not_modify_fixed_catalog():
    subject = data()
    fixed, staff, source = subject.building_workshop_skill_catalog, subject.building_staff_catalog, subject.building_workshop_bonus_catalog
    old = fixed.definition()
    first = source.initial()
    first[OWNER][0] = 39
    value = source.definition()
    value["rules"].clear()
    assert source.initial() == {OWNER: [0, 0]} and len(source.rules) == 2 and fixed.definition() == old
    with pytest.raises(TypeError):
        source.owners[OWNER] = ()
    with pytest.raises(FrozenInstanceError):
        source.rules[CAUSE].threshold = 1
    # A catalog alone never pretends the original staffed processing path is implemented.
    with pytest.raises(DomainError) as error:
        fixed.terms(OWNER, phase=0, level=1, recipe=source.workshop.recipe("build"))
    assert error.value.code == "BUILDING_WORKSHOP_SKILL_UNIMPLEMENTED"
    assert source.staff is staff


@pytest.mark.parametrize("damage", ["description", "extra-clause", "term", "term-id", "targets", "duplicate-target",
    "room", "missing-rule", "key-order", "unknown-key", "missing-owner", "unknown-owner", "duplicate-skill", "unmapped-owner"])
def test_incomplete_semantics_or_mapping_are_rejected(damage):
    values = tables()
    building, terms = values["building_data"], values["gamedata_const"]["termDescriptionDict"]
    if damage == "description":
        building["buffs"][CAUSE]["description"] = building["buffs"][CAUSE]["description"].replace("40", "41")
    elif damage == "extra-clause":
        building["buffs"][CAUSE]["description"] += "，并给予未知奖励"
    elif damage == "term":
        terms["cc.w.ncdeer1"]["description"] = terms["cc.w.ncdeer1"]["description"].replace("4以下", "3以下")
    elif damage == "term-id":
        terms["cc.w.ncdeer1"]["termId"] = "different"
    elif damage == "targets":
        building["buffs"][CAUSE]["targets"] = ["F_EVOLVE"]
    elif damage == "duplicate-target":
        building["buffs"][CAUSE]["targets"] *= 2
    elif damage == "room":
        building["buffs"][CAUSE]["roomType"] = "DORMITORY"
    elif damage == "missing-rule":
        del building["buffs"][KARMA]
    elif damage == "key-order":
        building["workshopBonus"][OWNER].reverse()
    elif damage == "unknown-key":
        building["workshopBonus"][OWNER][0] = "unknown_40"
    elif damage == "missing-owner":
        building["workshopBonus"] = {}
    elif damage == "unknown-owner":
        building["workshopBonus"] = {"unknown": building["workshopBonus"][OWNER]}
    elif damage == "duplicate-skill":
        building["chars"][OWNER]["buffChar"].append(copy.deepcopy(building["chars"][OWNER]["buffChar"][0]))
    else:
        building["chars"]["char_other"]["buffChar"] = copy.deepcopy(building["chars"][OWNER]["buffChar"])
    with pytest.raises(ValueError):
        validate_table(building, values["gamedata_const"], values["character_table"], values["item_table"]["items"],
            values["stage_table"]["stages"])


def test_absence_remains_optional_and_source_version_must_match():
    values = legacy_tables()
    assert validate_table(values["building_data"], values["gamedata_const"], values["character_table"],
        values["item_table"]["items"], values["stage_table"]["stages"]) is None
    subject, values = data(), tables()
    with pytest.raises(ValueError):
        BonusCatalog(values["building_data"], values["gamedata_const"], subject.building_workshop_catalog,
            subject.building_staff_catalog, data_hash="other-version")


@pytest.mark.parametrize("cost", [True, False, 0, -UNIT, UNIT / 2, Fraction(UNIT, 2), "3600"])
def test_invalid_or_fractional_display_costs_are_not_rounded_or_defaulted(cost):
    with pytest.raises(DomainError):
        bonus.plan(catalog(), OWNER, phase=1, level=1, formula_id="build", paid_ap_cost=cost,
            before={OWNER: [0, 0]}, natural_successes=[False])
