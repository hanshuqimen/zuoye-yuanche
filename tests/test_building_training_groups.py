"""Explicit RIIC term sets, scoped people counts and exact rate/AP boundaries."""

import json
from dataclasses import FrozenInstanceError
from fractions import Fraction

import pytest
from training_groups_fixture import source, values
from training_skills_fixture import UNIT, groups, instructor

from terralocal.server.domain.building_training_math import advance
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.building_training_groups import Placement, catalog


def quote(context, *, phase=1, ap=24 * UNIT, running=True, trainee="student"):
    return context.quote(instructor(phase=phase, ap=ap), trainee_char_id=trainee, target_level=3, running=running)


@pytest.mark.parametrize("members,expected", [([], Fraction(7, 5)), (["student"], Fraction(3, 2)),
    (["student", "lord"], Fraction(3, 2)), (["outsider"], Fraction(7, 5))])
def test_term_members_count_self_and_other_stationed_people_up_to_explicit_cap(members, expected):
    subject = source()
    context = subject.catalog.bind([Placement(1, "teacher", "BASE")] + [
        Placement(index, char, "BASE") for index, char in enumerate(members, 2)])
    assert quote(context).speed == expected
    assert quote(context).catalog_hash == subject.catalog.hash != subject.ordinary.hash
    assert "outsider" not in subject.catalog.members["authored.a"]  # Same groupId does not establish membership.


@pytest.mark.parametrize("kind", ["VICE", "ACTIVITY", "UNASSIGNED"])
def test_excluded_roles_do_not_count_and_can_coexist_with_the_same_base_instance(kind):
    subject = source()
    context = subject.catalog.bind([Placement(1, "teacher", "BASE"), Placement(1, "teacher", kind),
                                   Placement(2, "student", kind)])
    assert context.counts["authored.a"] == 1 and quote(context).speed == Fraction(7, 5)


@pytest.mark.parametrize("running,ap,effective", [(False, 86400, False), (True, 0, False),
    (True, 10, False), (True, Fraction(21, 2), True)])
def test_idle_zero_and_fatigue_threshold_stop_all_speed_and_extra_cost(running, ap, effective):
    context = source().catalog.bind([Placement(1, "teacher", "BASE"), Placement(2, "caster", "BASE")])
    result = quote(context, phase=2, running=running, ap=ap)
    assert result.effective is effective
    assert result.speed == (Fraction(29, 20) if effective else 1)
    assert result.additional_ap_per_hour == (1 if effective else 0)


def test_unconditional_cost_does_not_require_a_member_or_matching_ordinary_profession():
    inputs = values()
    groups(inputs, [("group_b", 0, 1)])
    context = source(inputs).catalog.bind([Placement(1, "teacher", "BASE")])
    assert context.counts["authored.b"] == 0
    assert quote(context, phase=0, trainee="caster").speed == Fraction(21, 20)
    assert quote(context, phase=0, trainee="caster").additional_ap_per_hour == 1


def test_group_in_unlock_group_replaces_previous_source_and_unknown_skill_never_becomes_zero():
    inputs = values()
    groups(inputs, [("universal", 0, 1), ("group_a", 1, 1), ("unsupported", 2, 1)])
    context = source(inputs).catalog.bind([Placement(1, "teacher", "BASE")])
    assert quote(context, phase=0).speed == Fraction(13, 10)
    assert quote(context, phase=1).speed == Fraction(23, 20)
    for running in (False, True):
        with pytest.raises(DomainError) as error:
            quote(context, phase=2, running=running, trainee="caster")
        assert error.value.code == "TRAINING_GROUP_SKILL_UNSUPPORTED"


def test_duplicate_term_rules_are_not_assumed_additive():
    inputs = values()
    inputs["building_data"]["buffs"]["alias"] = {**inputs["building_data"]["buffs"]["group_a"], "buffId": "alias"}
    groups(inputs, [("group_a", 0, 1)], [("alias", 0, 1)])
    context = source(inputs).catalog.bind([Placement(1, "teacher", "BASE")])
    with pytest.raises(DomainError) as error:
        quote(context, phase=0)
    assert error.value.code == "TRAINING_GROUP_COMBINATION_UNVERIFIED"


@pytest.mark.parametrize("change", ["missing", "wrong-id", "wrong-label", "empty", "duplicate", "unknown-name", "ambiguous", "unobtainable"])
def test_incomplete_or_ambiguous_term_membership_is_rejected_without_affiliation_fallback(change):
    inputs = values()
    term = inputs["terms"]["authored.a"]
    if change == "missing":
        del inputs["terms"]["authored.a"]
    elif change == "wrong-id":
        term["termId"] = "authored.b"
    elif change == "wrong-label":
        term["termName"] = "其他"
    elif change == "empty":
        term["description"] = "包含以下干员\n"
    elif change == "duplicate":
        term["description"] = "包含以下干员\n导师、导师"
    elif change == "unknown-name":
        term["description"] = "包含以下干员\n未提供"
    elif change == "ambiguous":
        inputs["character_table"]["outsider"]["name"] = "导师"
    else:
        inputs["character_table"]["teacher"]["isNotObtainable"] = True
    with pytest.raises(ValueError):
        source(inputs)


@pytest.mark.parametrize("field,value", [("targets", ["WARRIOR"]), ("efficiency", 10),
    ("description", "进驻训练室协助位时，基建内未提供完整排除范围，每名群体甲干员加速10%")])
def test_incomplete_rule_is_not_partially_applied(field, value):
    inputs = values()
    inputs["building_data"]["buffs"]["group_a"][field] = value
    context = source(inputs).catalog.bind([Placement(1, "teacher", "BASE")])
    with pytest.raises(DomainError) as error:
        quote(context)
    assert error.value.code == "TRAINING_GROUP_SKILL_UNSUPPORTED"


@pytest.mark.parametrize("placements", [[Placement(1, "teacher", "BASE")] * 2,
    [Placement(1, "teacher", "BASE"), Placement(2, "teacher", "BASE")],
    [Placement(1, "teacher", "BASE"), Placement(1, "student", "VICE")],
    [Placement(1, "missing", "VICE")]])
def test_duplicate_instances_characters_and_identity_conflicts_cannot_inflate_counts(placements):
    with pytest.raises(DomainError):
        source().catalog.bind(placements)


@pytest.mark.parametrize("ident,kind", [(True, "BASE"), (0, "BASE"), (1, "unknown")])
def test_local_position_identity_is_explicit(ident, kind):
    with pytest.raises(DomainError):
        Placement(ident, "teacher", kind)


def test_missing_instructor_and_noncanonical_context_do_not_fall_back_to_defaults():
    subject = source()
    with pytest.raises(DomainError):
        quote(subject.catalog.bind([]))
    context = subject.catalog.bind([Placement(2, "student", "VICE"), Placement(1, "teacher", "BASE")])
    assert subject.catalog.load_context(json.loads(json.dumps(context.definition()))).definition() == context.definition()
    for key, value in (("catalog_hash", "different"), ("data_hash", "different"), ("schema", "future")):
        bad = {**context.definition(), key: value}
        with pytest.raises(DomainError):
            subject.catalog.load_context(bad)
    bad = context.definition()
    bad["placements"].reverse()
    with pytest.raises(DomainError):
        subject.catalog.load_context(bad)


def test_detached_source_and_context_views_preserve_original_catalog_identity():
    subject = source()
    before = subject.ordinary.hash
    context = subject.catalog.bind([Placement(1, "teacher", "BASE")])
    definition = subject.catalog.definition()
    definition["rules"].clear()
    subject.values["terms"]["authored.a"]["description"] = "changed"
    assert subject.catalog.rules and quote(context).speed == Fraction(7, 5)
    assert subject.ordinary.hash == before
    with pytest.raises(FrozenInstanceError):
        context.placements = ()
    with pytest.raises(TypeError):
        context.counts["authored.a"] = 99


def test_existing_exact_AP_solver_handles_extra_cost_completion_and_threshold_without_new_time_rules():
    context = source().catalog.bind([Placement(1, "teacher", "BASE"), Placement(2, "student", "BASE")])
    result = advance(context, trainee_char_id="student", target_level=3, instructor=instructor(phase=2),
        remaining_work=10800, seconds=10000, base_ap_rate=-1)
    assert result.completed_after == 7200 and result.idle_seconds == 2800
    assert result.remaining_work == 0 and result.instructor_ap == 86400 - 14400
    threshold = advance(context, trainee_char_id="student", target_level=3,
        instructor=instructor(phase=2, ap=20), remaining_work=1000, seconds=10, base_ap_rate=-1)
    assert [row.duration for row in threshold.segments] == [5, 5]
    assert threshold.segments[0].terms.speed == Fraction(3, 2)
    assert threshold.segments[1].terms.speed == 1


def test_metadata_without_group_rules_keeps_the_old_optional_source_absent():
    from types import SimpleNamespace

    inputs = values()
    for ident in ("group_a", "group_b"):
        del inputs["building_data"]["buffs"][ident]
    groups(inputs, [("universal", 0, 1)])
    from training_skills_fixture import data

    ordinary = data(inputs).catalog
    assert catalog(SimpleNamespace(building_training_skill_catalog=ordinary)) is None
    assert catalog(None) is None


def frame_inputs(subject):
    from types import SimpleNamespace

    rules = SimpleNamespace(data_hash=subject.catalog.data_hash, display_factor=UNIT, tired_threshold=10,
        capacities={"TRAINING": [2], "DORMITORY": [5]}, room_limits={"TRAINING": 1, "DORMITORY": 1},
        global_comfort_limit=100, comfort_limits=[100],
        characters={ident: {"maximum_ap": 86400} for ident in subject.ordinary.instructors})
    frame = {"rooms": {"train": {"kind": "TRAINING", "level": 1, "status": "WORKING", "comfort": 0},
        "dorm": {"kind": "DORMITORY", "level": 1, "status": "REST", "comfort": 0}},
        "workers": {"1": {"char_id": "teacher", "slot_id": "train", "index": 0, "ap": 86400},
            "2": {"char_id": "student", "slot_id": "dorm", "index": 0, "ap": 0},
            "3": {"char_id": "lord", "slot_id": "", "index": -1, "ap": 86400}}}
    return rules, frame


def test_shared_frame_counts_resting_or_zero_AP_stationed_people_and_excludes_unassigned():
    subject = source()
    rules, frame = frame_inputs(subject)
    context = subject.catalog.bind_frame(rules, frame)
    assert context.counts["authored.a"] == 2 and quote(context).speed == Fraction(3, 2)
    assert context.definition()["placements"][-1]["kind"] == "UNASSIGNED"


@pytest.mark.parametrize("field,value", [("data_hash", "another"), ("display_factor", 1), ("tired_threshold", 0)])
def test_shared_frame_requires_the_same_morale_source(field, value):
    subject = source()
    rules, frame = frame_inputs(subject)
    setattr(rules, field, value)
    with pytest.raises(DomainError) as error:
        subject.catalog.bind_frame(rules, frame)
    assert error.value.code == "TRAINING_GROUP_CONTEXT_SOURCE"


def test_new_room_kind_is_not_silently_counted_as_a_standard_room():
    subject = source()
    rules, frame = frame_inputs(subject)
    rules.capacities["ACTIVITY"] = [2]
    rules.room_limits["ACTIVITY"] = 1
    frame["rooms"]["dorm"].update(kind="ACTIVITY", status="WORKING")
    with pytest.raises(DomainError) as error:
        subject.catalog.bind_frame(rules, frame)
    assert error.value.code == "TRAINING_GROUP_ROOM_UNVERIFIED"
