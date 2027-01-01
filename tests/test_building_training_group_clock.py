"""Explicit v11 admission, shared group changes, AP and old carry boundaries."""
import copy
import json
from dataclasses import replace
from fractions import Fraction
from uuid import UUID

import pytest
from training_clock_fixture import run
from training_group_clock_fixture import prepared

from terralocal.server.domain import building_production_state as production
from terralocal.server.domain import building_skill_state as skills
from terralocal.server.domain import building_training_clock as clock
from terralocal.server.domain import building_training_state as state
from terralocal.server.domain.errors import DomainError


def packed(subject, current, members, plan):
    binding = skills.context(subject, members)
    context = state.pack(subject, plan, 3, members)
    return skills.pack(subject, production.empty(subject, current), binding, training_context=context)


def test_group_skill_requires_explicit_v3_and_v11_without_silently_upgrading_old_bindings():
    subject, current, members, plan = prepared()
    with pytest.raises(DomainError):
        state.pack(subject, replace(plan, groups=False), 3, members)
    value = packed(subject, current, members, plan)
    assert production.descriptor(value)[0] == production.TRAINING_GROUP_TRAJECTORY_SCHEMA
    assert production.is_joint({"schema": state.GROUP_TRAJECTORY_SCHEMA})
    assert value["training_context"]["schema"] == state.GROUP_SCHEMA
    assert value["training_context"]["station"]["carry"] is None
    assert state.group_enabled(value) and not state.carry_enabled(value)
    assert "carry_catalog_hash" not in value["training_context"]


def test_other_room_assignment_changes_only_future_speed_even_with_a_tired_member():
    subject, current, _, plan = prepared()
    first = run(subject, current, plan, 50)
    assert first.training.work.remaining_work == Fraction(405, 2)
    moved = copy.deepcopy(first.frame)
    moved["workers"]["3"].update(slot_id="rest", index=0, ap=0)
    after = run(subject, moved, first.training, 162)
    assert after.training_completed_after == 162 and after.training.work.remaining_work == 0
    assert after.frame["workers"]["1"]["ap"] == 86400-212
    assert after.frame["workers"]["2"]["ap"] == 123


def test_other_room_removal_reduces_rate_without_undoing_previous_group_work():
    subject, current, _, plan = prepared()
    current["workers"]["3"].update(slot_id="rest", index=0)
    first = run(subject, current, plan, 40)
    assert first.training.work.remaining_work == 210
    removed = copy.deepcopy(first.frame)
    removed["workers"]["3"].update(slot_id="", index=-1)
    after = run(subject, removed, first.training, Fraction(4200, 23))
    assert after.training_completed_after == Fraction(4200, 23)


def test_unconditional_extra_AP_uses_the_same_exact_fatigue_boundary():
    subject, current, _, plan = prepared(extra_cost=True, first=1000)
    current["workers"]["1"]["ap"] = 110  # Threshold10, two raw AP/second while effective.
    result = run(subject, current, plan, 1100)
    assert result.training_completed_after == Fraction(1985, 2)
    assert result.frame["workers"]["1"]["ap"] == 0
    assert result.frame["workers"]["2"]["ap"] == 123


def test_zero_AP_neither_applies_group_speed_nor_cost_but_work_can_finish():
    subject, current, _, plan = prepared(extra_cost=True)
    current["workers"]["1"]["ap"] = 0
    result = run(subject, current, plan, 400)
    assert result.training_completed_after == 260 and result.frame["workers"]["1"]["ap"] == 0


def test_complete_frame_JSON_split_and_input_signature_preserve_work_sources_and_AP():
    subject, current, members, plan = prepared(extra_cost=True)
    value = packed(subject, current, members, plan)
    first = production.forecast(subject, current, value, Fraction(111, 7))
    resumed = json.loads(json.dumps(first.production))
    second = production.forecast(subject, first.frame, resumed, 300-Fraction(111, 7))
    whole = production.forecast(subject, current, value, 300)
    assert second.production == whole.production and second.frame == whole.frame
    assert skills.input_signature(first.production) == skills.input_signature(value)
    assert state._station(second.production["training_context"]["station"], data=subject).groups


@pytest.mark.parametrize("damage", ["group-source", "outer-version", "station-version", "carry-field", "missing-source", "extra", "source-null"])
def test_group_sources_cannot_be_downgraded_or_dropped(damage):
    subject, _, members, plan = prepared()
    value = state.pack(subject, plan, 3, members)
    if damage == "group-source":
        value["group_catalog_hash"] = "other"
    elif damage == "outer-version":
        value["schema"] = state.SCHEMA
    elif damage == "station-version":
        value["station"]["schema"] = clock.SCHEMA
    elif damage == "carry-field":
        value["station"].pop("carry")
    elif damage == "missing-source":
        value.pop("group_catalog_hash")
    elif damage == "source-null":
        value["group_catalog_hash"] = None
    else:
        value["ignored"] = True
    with pytest.raises(DomainError):
        state.bindings(subject, value, members)


def test_projection_cannot_silently_enable_or_disable_group_semantics():
    subject, _, members, plan = prepared()
    value = state.pack(subject, plan, 3, members)
    with pytest.raises(DomainError):
        state.projected(subject, value, replace(plan, groups=False), members)


def test_group_adoption_preserves_old_carry_then_relocation_clears_future_timer_only():
    subject, current, members, plan = prepared(first=28800, carry=True)
    previous = replace(plan, trainer_id="3", groups=False, work=None)
    previous = clock.enable_carry(subject, previous, members)
    previous = clock.begin(subject, previous, job_id=str(UUID(int=1)), skill_index=0, initial_level=0, standard_work=28800)
    current["workers"]["1"].update(slot_id="", index=-1)
    current["workers"]["3"].update(slot_id=plan.slot_id, index=0)
    advanced = run(subject, current, previous, 100)
    adopted = clock.enable_groups(subject, advanced.training)
    assert adopted.carry == advanced.training.carry and adopted.work == advanced.training.work
    assert adopted.carry.elapsed == 100
    switched = clock.relocate(subject, adopted, "1", "2", members)
    assert switched.carry.pair is None and switched.carry.elapsed == 0
    assert switched.carry.initial_credit == adopted.carry.initial_credit
    assert switched.work == adopted.work
    context = state.pack(subject, switched, 3, members)
    assert state.carry_enabled({"training_context": context}) and state.group_enabled({"training_context": context})
