"""Canonical training progress round trips and v9 admission; no player save claim."""

import copy
import json
from dataclasses import replace
from fractions import Fraction

import pytest
from training_clock_fixture import SLOT, data, frame, station

from terralocal.server.domain import building_production_state as production
from terralocal.server.domain import building_skill_state as skills
from terralocal.server.domain import building_training_state as training
from terralocal.server.domain.errors import DomainError


def members(subject, current):
    return {ident: {"char_id": worker["char_id"], **subject.qualifications[ident], "template": None,
        "buff_ids": [buff["buffId"] for buff in subject.building_staff_catalog.active_buffs(
            worker["char_id"], **subject.qualifications[ident])]} for ident, worker in current["workers"].items()}


def prepared(*, remaining=260, level=3):
    subject, current, plan = data(), frame(level=level), station(remaining=remaining)
    binding = skills.context(subject, members(subject, current))
    context = training.pack(subject, plan, level, binding["qualifications"])
    value = skills.pack(subject, production.empty(subject, current), binding, training_context=context)
    return subject, current, value, plan


def test_v9_context_is_canonical_without_changing_legacy_catalog_or_underlying_shape():
    subject, current, value, plan = prepared(remaining=Fraction(333, 7))
    decoded = json.loads(json.dumps(value))
    base, binding = skills.unpack(subject, decoded)
    assert training.clock_inputs(subject, current, value["training_context"], binding["qualifications"]) == plan
    assert production.descriptor(value)[0] == production.TRAINING_TRAJECTORY_SCHEMA
    assert production.is_joint({"schema": production.TRAINING_TRAJECTORY_SCHEMA})
    legacy = skills.pack(subject, base, binding)
    assert "training_context" not in legacy and production.descriptor(legacy)[0] == production.SKILL_TRAJECTORY_SCHEMA
    assert skills.unpack(subject, legacy)[0] == base


def test_serialized_remaining_work_and_complete_frame_continue_exactly_across_observations():
    subject, current, value, _ = prepared()
    whole = production.forecast(subject, current, value, 200)
    first = production.forecast(subject, current, value, Fraction(333, 7))
    intermediate = json.loads(json.dumps(first.production))
    second = production.forecast(subject, first.frame, intermediate, 200 - Fraction(333, 7))
    assert second.production == whole.production and second.frame == whole.frame and second.rates == whole.rates
    assert second.production["training_context"]["station"]["work"]["remaining_work"] == {"numerator": 0, "denominator": 1}
    assert skills.input_signature(value) == skills.input_signature(first.production) == skills.input_signature(second.production)


def test_details_and_projection_use_one_completion_boundary_and_no_idle_AP():
    subject, current, value, _ = prepared()
    result = skills.details(subject, current, value, 500)
    projected = skills.forecast(subject, current, value, 500)
    assert result.training_completed_after == 200 and projected.frame == result.frame
    assert projected.frame["workers"]["1"]["ap"] == 9800 and projected.frame["workers"]["2"]["ap"] == 123
    assert projected.production["training_context"]["station"] == result.training.definition()


def test_qualification_rebind_preserves_paid_work_and_changes_only_explicit_skill_members():
    subject, current, value, _ = prepared(remaining=130)
    updated_members = members(subject, current)
    updated_members["1"]["phase"] = 1
    changed = skills.with_members(subject, value, updated_members)
    assert changed["training_context"] == value["training_context"]
    assert changed["skill_context"]["qualifications"]["1"]["phase"] == 1
    assert value["skill_context"]["qualifications"]["1"]["phase"] == 0


def test_running_plan_cannot_rebind_to_an_upgraded_room_mid_interval():
    subject, current, value, _ = prepared(level=1)
    current["rooms"][SLOT]["level"] = 2
    with pytest.raises(DomainError):
        skills.rebind(subject, current, value)


def test_idle_training_room_can_rebind_to_its_actual_new_level_without_work_or_AP():
    subject, current, value, _ = prepared(remaining=None, level=1)
    current["rooms"][SLOT]["level"] = 2
    changed = skills.rebind(subject, current, value)
    assert changed["training_context"]["room_level"] == 2
    normalized = skills.normalize(subject, current, changed)
    assert normalized.frame["workers"]["1"]["ap"] == 10000 and normalized.rates["1"] == 0


@pytest.mark.parametrize("damage", ["version", "data", "skills", "standard", "missing", "extra", "room-bool", "room-zero",
    "station-extra", "station-version", "slot", "helper-int", "helper-leading-zero", "same-role", "work-extra", "work-missing",
    "boolean-numerator", "float-numerator", "negative-numerator", "zero-denominator", "noncanonical-fraction", "over-duration"])
def test_invalid_or_downgraded_sources_are_rejected_as_whole_contexts(damage):
    subject, _, value, _ = prepared()
    binding = value["skill_context"]["qualifications"]
    context = copy.deepcopy(value["training_context"])
    if damage == "version":
        context["schema"] = "older"
    elif damage in {"data", "skills", "standard"}:
        context[{"data": "data_hash", "skills": "skill_catalog_hash", "standard": "training_catalog_hash"}[damage]] = "other"
    elif damage == "missing":
        context.pop("training_catalog_hash")
    elif damage == "extra":
        context["ignored"] = True
    elif damage in {"room-bool", "room-zero"}:
        context["room_level"] = True if damage == "room-bool" else 0
    elif damage == "station-extra":
        context["station"]["ignored"] = True
    elif damage == "station-version":
        context["station"]["schema"] = "older"
    elif damage == "slot":
        context["station"]["slot_id"] = "unknown"
    elif damage in {"helper-int", "helper-leading-zero", "same-role"}:
        context["station"]["trainer_id"] = {"helper-int": 1, "helper-leading-zero": "01", "same-role": "2"}[damage]
    elif damage == "work-extra":
        context["station"]["work"]["ignored"] = True
    elif damage == "work-missing":
        context["station"]["work"].pop("skill_index")
    else:
        remaining = context["station"]["work"]["remaining_work"]
        if damage == "boolean-numerator":
            remaining["numerator"] = True
        elif damage == "float-numerator":
            remaining["numerator"] = 1.5
        elif damage == "negative-numerator":
            remaining["numerator"] = -1
        elif damage == "zero-denominator":
            remaining["denominator"] = 0
        elif damage == "noncanonical-fraction":
            remaining.update(numerator=520, denominator=2)
        else:
            remaining["numerator"] = 261
    with pytest.raises(DomainError) as failure:
        training.bindings(subject, context, binding)
    assert failure.value.code == "BUILDING_TRAINING_STATE_INVALID"


@pytest.mark.parametrize("damage", ["more-work", "different-skill", "different-helper", "missing", "new-job"])
def test_projection_cannot_reset_work_change_roles_or_create_a_new_job(damage):
    subject, _, value, plan = prepared(remaining=130)
    context = value["training_context"]
    if damage == "more-work":
        plan = replace(plan, work=replace(plan.work, remaining_work=131))
    elif damage == "different-skill":
        plan = replace(plan, work=replace(plan.work, initial_level=1))
    elif damage == "different-helper":
        plan = replace(plan, trainer_id="3")
    elif damage == "missing":
        plan = None
    else:
        context = training.pack(subject, replace(plan, work=None), 3, value["skill_context"]["qualifications"])
    with pytest.raises(DomainError):
        training.projected(subject, context, plan, value["skill_context"]["qualifications"])


def test_role_removal_requires_an_explicit_source_transition_instead_of_silent_rebind():
    subject, current, value, _ = prepared()
    current["workers"]["1"].update(slot_id="", index=-1)
    with pytest.raises(DomainError):
        skills.rebind(subject, current, value)


def test_null_training_context_cannot_masquerade_as_legacy_inputs():
    subject, _, value, _ = prepared()
    value["training_context"] = None
    with pytest.raises(DomainError):
        skills.unpack(subject, value)


def test_idle_binding_stores_source_and_roles_without_inventing_balances():
    subject, _, value, _ = prepared(remaining=None)
    context = value["training_context"]
    assert "ap" not in json.dumps(context) and context["station"]["work"] is None
    assert training.inputs(context) == context
