"""An independent source must never hide an unimplemented active clause."""

import copy
from dataclasses import FrozenInstanceError
from fractions import Fraction

import pytest
from training_carry_fixture import TEXT, data, instructor, values
from training_skills_fixture import add, groups

from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.building_training_carry import CarryCatalog
from terralocal.server.gamedata.building_training_skills import ALL


def test_two_complete_sources_preserve_the_ordinary_catalog_identity_and_full_terms():
    world = data()
    base, source = world.catalog, world.carry
    frozen = base.definition()
    assert set(source.rules) == {"carry", "other-carry"}
    assert source.rules["carry"].assisted_seconds == 18000
    assert source.rules["carry"].initial_progress == Fraction(1, 2)
    with pytest.raises(DomainError):
        base.quote(instructor(phase=2), trainee_char_id="student", target_level=1, running=True)
    quote = source.quote(instructor(phase=2), trainee_char_id="student", target_level=1, running=True)
    assert quote.rule_id == "carry" and quote.ordinary_terms.speed == Fraction(13, 10)
    assert quote.active_buffs == ("universal", "carry")
    assert quote.ordinary_terms.active_buffs == ("universal",)
    assert quote.ordinary_terms.catalog_hash == base.hash != source.hash == quote.catalog_hash
    assert quote.definition()["schema"] == "building-training-carry-source-v1"
    assert quote.definition()["carry_rule"]["initial_progress"] == {"numerator": 1, "denominator": 2}
    assert base.definition() == frozen
    assert "carry" in base.unsupported and "carry" not in base.rules


@pytest.mark.parametrize(
    "phase,ap,running,expected",
    [
        (0, 86400, True, Fraction(13, 10)),
        (2, 86400, True, Fraction(13, 10)),
        (2, 0, True, Fraction(1)),
        (2, 86400, False, Fraction(1)),
    ],
)
def test_qualification_AP_and_idle_do_not_turn_a_progress_grant_into_speed(phase, ap, running, expected):
    offer = data().carry.quote(
        instructor(phase=phase, ap=ap), trainee_char_id="student", target_level=3, running=running
    )
    assert offer.ordinary_terms.speed == expected
    assert (offer.rule_id is not None) == (phase == 2)


@pytest.mark.parametrize("trainee", ["student", "lord", "sniper", "caster"])
@pytest.mark.parametrize("target", [1, 2, 3])
def test_ordinary_quote_is_identical_when_no_carry_skill_is_active(trainee, target):
    world = data()
    member = instructor(phase=0)
    base = world.catalog.quote(member, trainee_char_id=trainee, target_level=target, running=True)
    extended = world.carry.quote(member, trainee_char_id=trainee, target_level=target, running=True)
    assert extended.rule is None and extended.rule_id is None
    assert {key: value for key, value in base.definition().items() if key != "catalog_hash"} == {
        key: value for key, value in extended.ordinary_terms.definition().items() if key != "catalog_hash"
    }


def test_other_unknown_active_conditions_are_rejected_even_when_a_carry_skill_is_available():
    source = values()
    groups(source, [("carry", 2, 1)], [("unsupported", 0, 1)])
    with pytest.raises(DomainError) as error:
        data(source).carry.quote(instructor(phase=2), trainee_char_id="student", target_level=1, running=True)
    assert error.value.code == "TRAINING_CARRY_SKILL_UNSUPPORTED"


def test_two_active_carry_descriptions_require_an_independent_composition_rule():
    source = values()
    groups(source, [("carry", 2, 1)], [("other-carry", 2, 1)])
    with pytest.raises(DomainError) as error:
        data(source).carry.quote(
            instructor(phase=2), trainee_char_id="student", target_level=1, running=False
        )
    assert error.value.code == "TRAINING_CARRY_COMPOSITION_UNVERIFIED"


@pytest.mark.parametrize("change", ["suffix", "threshold-zero", "immediate", "targets", "efficiency"])
def test_incomplete_or_different_semantics_stay_unsupported_as_a_whole(change):
    source = values()
    raw = source["building_data"]["buffs"]["carry"]
    if change == "suffix":
        raw["description"] += "，另有尚未提供的条件"
    elif change == "threshold-zero":
        raw["description"] = TEXT.replace("5小时", "0小时")
    elif change == "immediate":
        raw["description"] = TEXT.replace("-50%", "-100%")
    elif change == "targets":
        raw["targets"] = ["WARRIOR"]
    else:
        raw["efficiency"] = 50
    world = data(source)  # Other provider still has one complete independent source.
    assert "carry" not in world.carry.rules
    with pytest.raises(DomainError):
        world.carry.quote(instructor(phase=2), trainee_char_id="student", target_level=1, running=True)


def test_source_and_export_are_immutable_and_have_explicit_qualification_bindings():
    world = data()
    source = world.carry
    frozen = copy.deepcopy(source.definition())
    with pytest.raises(FrozenInstanceError):
        source.hash = "changed"
    with pytest.raises(TypeError):
        source.rules["carry"] = None
    source.definition()["rules"]["carry"]["initial_progress"]["numerator"] = 0
    assert source.definition() == frozen
    assert source.providers["teacher"] == ("carry",)
    assert frozen["providers"]["teacher"]["groups"][1] == [[2, 1, "carry"]]


def test_an_orphan_carry_rule_has_no_provider_and_is_not_admitted():
    source = values()
    add(source, "orphan", TEXT, ALL, 0)
    with pytest.raises(ValueError, match="提供者"):
        CarryCatalog(data(source).catalog)
