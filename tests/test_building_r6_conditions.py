"""Complete populations, provider qualification and source semantics are distinct inputs."""

import copy
from dataclasses import FrozenInstanceError
from fractions import Fraction

import pytest
from building_r6_fixture import CHARACTERS, IDS, data, frame, tables
from workshop_processing_fixture import tables as legacy_tables

from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.building_r6_conditions import (
    BLITZ,
    FROST,
    FUZE,
    IANA,
    INTELLIGENCE,
    R6_RECOVERY,
    STUDENT_RECOVERY,
    R6Conditions,
    validate_table,
)


@pytest.mark.parametrize("control,intelligence,drinks,bonus", [
    ((), 0, 0, Fraction(1, 2)),
    (("ash",), 1, 0, Fraction(11, 20)),
    (("ash", "tachanka", "ela", "doc", "fuze"), 5, 0, Fraction(3, 4)),
    (("tachanka", "zima", "istina", "gummy"), 0, 3, Fraction(1, 2)),
    (("tachanka", "zima", "istina", "gummy", "leto"), 0, 4, Fraction(13, 20)),
    (("ash", "tachanka", "zima", "istina", "gummy"), 2, 3, Fraction(3, 5)),
])
def test_real_population_shapes_and_four_drink_threshold(control, intelligence, drinks, bonus):
    current, qualified = frame(control)
    before = copy.deepcopy(current), copy.deepcopy(qualified)
    quote = data().building_r6_conditions_catalog.quote(FROST, current, qualified)
    assert quote["state"]["intelligence"] == intelligence and quote["state"]["drinks"] == drinks
    assert Fraction(**quote["probability_bonus"]) == bonus
    assert (current, qualified) == before


@pytest.mark.parametrize("mode", ["locked", "stopped", "tired"])
def test_provider_admission_is_not_replaced_by_population_alone(mode):
    current, qualified = frame(("ash", "tachanka", "zima", "istina", "gummy"),
        phases={"ash": 1, "tachanka": 1} if mode == "locked" else None,
        ap={"ash": 0, "tachanka": 0} if mode == "tired" else None, operating=mode != "stopped")
    state = data().building_r6_conditions_catalog.state(current, qualified)
    assert len(state["rainbow_worker_ids"]) == 2 and len(state["student_worker_ids"]) == 3
    assert state["intelligence"] == 0 and state["drinks"] == 0
    assert not state["intelligence_provider_ids"] and not state["drink_provider_ids"]


def test_exact_AP_boundary_and_nonprovider_tired_members_are_separate():
    subject = data()
    threshold = subject.building_morale_rules.tired_threshold
    current, qualified = frame(("ash", "tachanka"), ap={"ash": threshold, "tachanka": threshold})
    assert subject.building_r6_conditions_catalog.state(current, qualified)["intelligence"] == 0
    current["workers"][IDS["ash"]]["ap"] = threshold + Fraction(1, 2)
    state = subject.building_r6_conditions_catalog.state(current, qualified)
    assert state["intelligence"] == 2 and state["drinks"] == 0


def test_all_consumers_share_the_same_qualified_instant():
    current, qualified = frame(("ash", "tachanka", "zima", "istina", "gummy"), consumers=True)
    source = data().building_r6_conditions_catalog
    quotes = {key: source.quote(key, current, qualified) for key in (FROST, BLITZ, FUZE, IANA, R6_RECOVERY, STUDENT_RECOVERY)}
    assert all(quote["state"] == quotes[FROST]["state"] for quote in quotes.values())
    assert Fraction(**quotes[BLITZ]["hire_speed"]) == Fraction(9, 20)
    assert Fraction(**quotes[FUZE]["manufacture_speed"]) == Fraction(1, 5)
    assert quotes[FUZE]["manufacture_capacity"] == 6
    assert quotes[FUZE]["formula_types"] == ["F_GOLD", "F_EXP", "F_DIAMOND"]
    assert Fraction(**quotes[IANA]["meeting_speed"]) == Fraction(3, 20)
    assert Fraction(**quotes[R6_RECOVERY]["control_room_recovery"]) == Fraction(1, 10)
    assert Fraction(**quotes[STUDENT_RECOVERY]["control_room_recovery"]) == Fraction(3, 20)


def test_membership_is_complete_team_identity_not_nation_or_historical_name_list():
    subject = data()
    catalog = subject.building_r6_conditions_catalog
    assert len(catalog.members["R6"]) == 8 and len(catalog.members["ussg"]) == 7
    current, qualified = frame(("ash", "tachanka", "zima-alter", "outside"))
    state = catalog.state(current, qualified)
    assert state["intelligence"] == 2 and state["drinks"] == 1
    assert state["student_worker_ids"] == [IDS["zima-alter"]]
    assert IDS["outside"] not in state["student_worker_ids"]


@pytest.mark.parametrize("damage", ["missing-frame", "missing-qualification", "extra-qualification", "wrong-phase-type",
    "duplicate-character", "unknown-slot", "over-capacity", "AP-bool"])
def test_missing_or_invalid_complete_inputs_never_mean_zero(damage):
    current, qualified = frame(("ash", "tachanka"))
    if damage == "missing-frame":
        current = None
    elif damage == "missing-qualification":
        del qualified[IDS["ash"]]
    elif damage == "extra-qualification":
        qualified["999"] = {"phase": 0, "level": 1}
    elif damage == "wrong-phase-type":
        qualified[IDS["ash"]]["phase"] = True
    elif damage == "duplicate-character":
        current["workers"][IDS["outside"]]["char_id"] = CHARACTERS["ash"]
    elif damage == "unknown-slot":
        current["workers"][IDS["ash"]]["slot_id"] = "not-present"
    elif damage == "over-capacity":
        current, qualified = frame(("ash", "tachanka", "ela", "doc", "fuze", "zima"))
    else:
        current["workers"][IDS["ash"]]["ap"] = True
    with pytest.raises(DomainError):
        data().building_r6_conditions_catalog.state(current, qualified)


@pytest.mark.parametrize("damage", ["statement", "targets", "room", "anchor-missing", "anchor-ambiguous", "team-marker", "unknown-dependent"])
def test_changed_source_is_rejected_as_a_whole(damage):
    values = tables()
    building, characters = values["building_data"], values["character_table"]
    if damage == "statement":
        building["buffs"][FROST]["description"] += "，另附未绑定条件"
    elif damage == "targets":
        building["buffs"][FUZE]["targets"].append("F_ASC")
    elif damage == "room":
        building["buffs"][INTELLIGENCE]["roomType"] = "DORMITORY"
    elif damage == "anchor-missing":
        characters[CHARACTERS["ash"]]["name"] = "Not the declared anchor"
    elif damage == "anchor-ambiguous":
        characters[CHARACTERS["outside"]]["name"] = "灰烬"
    elif damage == "team-marker":
        characters[CHARACTERS["ash"]]["teamId"] = "other-group"
    else:
        building["buffs"]["authored-unknown-provider"] = {**building["buffs"][INTELLIGENCE],
            "buffId": "authored-unknown-provider", "description": "额外<$cc.bd_ash>情报储备</>尚未绑定"}
    with pytest.raises(ValueError):
        validate_table(building, characters, values["item_table"]["items"], values["stage_table"]["stages"])


def test_duplicate_counter_provider_composition_is_explicitly_unverified():
    values = tables()
    values["building_data"]["chars"][CHARACTERS["outside"]]["buffChar"] = [{"buffData": [
        {"buffId": INTELLIGENCE, "cond": {"phase": 0, "level": 1}}]}]
    current, qualified = frame(("ash", "outside"))
    with pytest.raises(DomainError) as error:
        data(values).building_r6_conditions_catalog.state(current, qualified)
    assert error.value.code == "BUILDING_R6_PROVIDER_COMPOSITION_UNVERIFIED"


def test_immutable_catalog_keeps_all_prior_definitions_and_optional_absence():
    subject, other = data(), data(identity="other-r6-version")
    catalog = subject.building_r6_conditions_catalog
    prior = [value.definition() for value in (subject.building_workshop_skill_catalog, subject.building_workshop_selection_catalog,
        subject.building_workshop_family_catalog, subject.building_workshop_environment_catalog,
        subject.building_workshop_outcome_catalog, subject.building_workshop_original_cost_catalog)]
    definition = catalog.definition()
    definition["team_bindings"].clear()
    assert len(catalog.rules) == 8 and catalog.hash != other.building_r6_conditions_catalog.hash
    with pytest.raises(TypeError):
        catalog.rules[FROST] = None
    with pytest.raises(FrozenInstanceError):
        catalog.rules[FROST].room_type = "CONTROL"
    assert prior == [value.definition() for value in (subject.building_workshop_skill_catalog, subject.building_workshop_selection_catalog,
        subject.building_workshop_family_catalog, subject.building_workshop_environment_catalog,
        subject.building_workshop_outcome_catalog, subject.building_workshop_original_cost_catalog)]
    values = legacy_tables()
    assert validate_table(values["building_data"], values["character_table"], values["item_table"]["items"], values["stage_table"]["stages"]) is None
    values = tables()
    with pytest.raises(ValueError):
        R6Conditions(values["building_data"], values["character_table"], subject.building_staff_catalog,
            subject.building_workshop_catalog, subject.building_morale_rules, data_hash="different-data")
