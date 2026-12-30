"""Exact carry lifecycle and versioned plain-data recovery; no player writes."""

import copy
import json
from dataclasses import replace
from fractions import Fraction

import pytest
from training_carry_fixture import data, lesson, pair

from terralocal.server.domain import building_training_carry as carry
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.building_training_skills import ratio


@pytest.fixture
def source():
    return data().carry


def running(source, *, work=28800):
    state = carry.rebind(source, carry.State(), pair())
    return carry.begin(source, state, lesson(work=work))


def test_threshold_is_wall_assisting_seconds_not_progress_work_and_is_exact_at_the_fraction_boundary(source):
    state = running(source)
    before = carry.advance(source, state, Fraction(17_999_999, 1000), assisting=True)
    assert not carry.ready(source, before)
    after = carry.advance(source, before, Fraction(1, 1000), assisting=True)
    assert carry.ready(source, after) and after.elapsed == 18000
    assert carry.advance(source, after, 10000, assisting=True).elapsed == 18000


def test_one_charge_gives_next_lesson_initial_progress_and_each_lesson_can_earn_again(source):
    first = running(source)
    first = carry.advance(source, first, Fraction(288000, 13), assisting=True)
    first = carry.finish(source, first, first.lesson.job_id, remaining_work=0)
    assert carry.ready(source, first)
    second = carry.begin(source, first, lesson(2, work=57600))
    assert second.initial_credit == 28800 and second.lesson.standard_work == 57600
    assert second.credit_rule_id == "carry" and second.elapsed == 0 and not carry.ready(source, second)
    second = carry.advance(source, second, Fraction(288000, 13), assisting=True)
    second = carry.finish(source, second, second.lesson.job_id, remaining_work=0)
    third = carry.begin(source, second, lesson(3, work=86400))
    assert third.initial_credit == 43200 and third.starts == 3
    # Removing the provider clears future charge, never the already granted work.
    detached = carry.rebind(source, third, None)
    assert detached.initial_credit == third.initial_credit and detached.credit_rule_id == "carry"
    assert detached.lesson == third.lesson and not carry.ready(source, detached)


def test_short_lessons_do_not_accumulate_into_a_future_charge(source):
    state = running(source, work=9360)
    state = carry.advance(source, state, 7200, assisting=True)
    state = carry.finish(source, state, state.lesson.job_id, remaining_work=0)
    state = carry.begin(source, state, lesson(2, work=9360))
    assert state.initial_credit == 0 and state.elapsed == 0
    state = carry.advance(source, state, 7200, assisting=True)
    state = carry.finish(source, state, state.lesson.job_id, remaining_work=0)
    assert state.elapsed == 7200 and not carry.ready(source, state)
    assert carry.begin(source, state, lesson(3)).initial_credit == 0


def test_idle_finished_unassigned_and_explicitly_inactive_intervals_never_mint_charge(source):
    idle = carry.rebind(source, carry.State(), pair())
    assert carry.advance(source, idle, 100000, assisting=True) == idle
    state = carry.begin(source, idle, lesson())
    assert carry.advance(source, state, 100000, assisting=False) == state
    detached = carry.rebind(source, state, None)
    assert carry.advance(source, detached, 100000, assisting=True) == detached
    state = carry.advance(source, state, 18000, assisting=True)
    state = carry.finish(source, state, state.lesson.job_id, remaining_work=0)
    assert carry.advance(source, state, 100000, assisting=True) == state


def test_identical_assignment_and_level_update_preserve_charge_but_leaving_and_returning_do_not(source):
    state = carry.advance(source, running(source), 18000, assisting=True)
    assert carry.rebind(source, state, pair()) == state
    upgraded = carry.rebind(source, state, pair(level=2))
    assert upgraded.elapsed == state.elapsed and upgraded.generation == state.generation
    departed = carry.rebind(source, upgraded, None)
    returned = carry.rebind(source, departed, pair())
    assert returned.elapsed == 0 and returned.generation == state.generation + 2
    assert not carry.ready(source, returned)


def test_replacing_either_provider_or_finished_learner_clears_the_future_charge(source):
    state = carry.advance(source, running(source), 18000, assisting=True)
    alternative = pair(trainer_id="3", char_id="caster", rule_id="other-carry")
    changed = carry.rebind(source, state, alternative)
    assert changed.elapsed == 0 and changed.lesson == state.lesson
    with pytest.raises(DomainError):
        carry.rebind(source, state, pair(trainee_id="4"))
    state = carry.finish(source, state, state.lesson.job_id, remaining_work=0)
    changed = carry.rebind(source, state, pair(trainee_id="4"))
    assert changed.elapsed == 0 and not carry.ready(source, changed)
    next_lesson = carry.begin(source, changed, lesson(2, trainee="4"))
    assert next_lesson.initial_credit == 0


def test_running_or_reused_job_cannot_spend_the_same_charge_twice_and_finish_requires_zero_work(source):
    state = running(source)
    with pytest.raises(DomainError):
        carry.begin(source, state, lesson(2))
    with pytest.raises(DomainError):
        carry.finish(source, state, state.lesson.job_id, remaining_work=1)
    with pytest.raises(DomainError):
        carry.finish(source, state, lesson(2).job_id, remaining_work=0)
    state = carry.advance(source, state, 18000, assisting=True)
    completed = carry.finish(source, state, state.lesson.job_id, remaining_work=0)
    assert carry.finish(source, completed, completed.lesson.job_id, remaining_work=0) == completed
    with pytest.raises(DomainError):
        carry.begin(source, completed, completed.lesson)


def test_serialization_restarts_mid_interval_and_after_charge_without_losing_exact_progress(source):
    state = carry.advance(source, running(source), Fraction(179999, 10), assisting=True)
    restored = carry.unpack(source, json.loads(json.dumps(carry.pack(source, state))))
    assert restored == state and not carry.ready(source, restored)
    restored = carry.advance(source, restored, Fraction(1, 10), assisting=True)
    assert carry.ready(source, restored)
    completed = carry.finish(source, restored, restored.lesson.job_id, remaining_work=0)
    completed = carry.unpack(source, json.loads(json.dumps(carry.pack(source, completed))))
    next_lesson = carry.begin(source, completed, lesson(2, work=57600))
    assert next_lesson.initial_credit == 28800
    assert carry.unpack(source, json.loads(json.dumps(carry.pack(source, next_lesson)))) == next_lesson


@pytest.mark.parametrize(
    "damage",
    [
        "schema",
        "data",
        "ordinary",
        "source",
        "extra",
        "elapsed-type",
        "noncanonical",
        "elapsed-overflow",
        "credit",
        "credit-rule",
        "phase",
        "job",
        "role",
        "provider-phase",
        "provider-rule",
        "generation-type",
        "starts-type",
        "missing-lesson",
        "missing-pair",
    ],
)
def test_invalid_versions_types_roles_and_credit_are_rejected_on_load(source, damage):
    raw = carry.pack(source, carry.advance(source, running(source), 18000, assisting=True))
    if damage == "schema":
        raw["schema"] = "future"
    elif damage == "data":
        raw["data_hash"] = "other"
    elif damage == "ordinary":
        raw["ordinary_catalog_hash"] = "other"
    elif damage == "source":
        raw["carry_catalog_hash"] = "other"
    elif damage == "extra":
        raw["ready"] = True
    elif damage == "elapsed-type":
        raw["elapsed"]["numerator"] = True
    elif damage == "noncanonical":
        raw["elapsed"] = {"numerator": 2, "denominator": 2}
    elif damage == "elapsed-overflow":
        raw["elapsed"] = ratio(18001)
    elif damage == "credit":
        raw["initial_credit"] = ratio(1)
    elif damage == "credit-rule":
        raw["credit_rule_id"] = "other-carry"
    elif damage == "phase":
        raw["phase"] = True
    elif damage == "job":
        raw["lesson"]["job_id"] = "not-a-job"
    elif damage == "role":
        raw["pair"]["trainee_id"] = raw["pair"]["trainer_id"]
    elif damage == "provider-phase":
        raw["pair"]["phase"] = True
    elif damage == "provider-rule":
        raw["pair"]["rule_id"] = "other-carry"
    elif damage == "generation-type":
        raw["generation"] = True
    elif damage == "starts-type":
        raw["starts"] = True
    elif damage == "missing-lesson":
        raw["lesson"] = None
    else:
        raw["pair"] = None
    with pytest.raises(DomainError):
        carry.unpack(source, raw)


@pytest.mark.parametrize("duration,assisting", [(-1, True), (True, True), (0.5, True), (1, 1), (1, None)])
def test_time_and_active_evidence_are_explicit_and_exact(source, duration, assisting):
    with pytest.raises(DomainError):
        carry.advance(source, running(source), duration, assisting=assisting)


def test_journal_replay_checks_results_beyond_merely_parsing_a_valid_shape(source):
    state = running(source)
    command = {"op": "ADVANCE", "duration": ratio(9000), "assisting": True}
    expected = carry.apply(source, state, command)
    raw = carry.pack(source, expected)
    assert carry.verify(source, state, command, raw) == expected
    raw["elapsed"] = ratio(18000)
    assert carry.unpack(source, raw).elapsed == 18000  # Shape is possible, but this event did not earn it.
    with pytest.raises(DomainError):
        carry.verify(source, state, command, raw)
    assert carry.pack(source, state)["elapsed"] == ratio(0)


def test_complete_plain_data_command_sequence_replays_after_every_checkpoint(source):
    commands = [
        {"op": "ASSIGN", "pair": pair().definition()},
        {"op": "START", "lesson": lesson().definition()},
        {"op": "ADVANCE", "duration": ratio(18000), "assisting": True},
        {"op": "FINISH", "job_id": lesson().job_id, "remaining_work": ratio(0)},
        {"op": "START", "lesson": lesson(2, work=57600).definition()},
        {"op": "ASSIGN", "pair": None},
    ]
    state = carry.State()
    for command in commands:
        previous = copy.deepcopy(state)
        state = carry.apply(source, state, json.loads(json.dumps(command)))
        assert carry.verify(source, previous, command, carry.pack(source, state)) == state
        state = carry.unpack(source, json.loads(json.dumps(carry.pack(source, state))))
    assert state.initial_credit == 28800 and state.pair is None and state.starts == 2


@pytest.mark.parametrize(
    "command",
    [
        {"op": "UNKNOWN"},
        {"op": "START"},
        {"op": "ADVANCE", "duration": ratio(18000), "assisting": True, "ready": True},
        {"op": "ASSIGN", "pair": {"trainer_id": "1"}},
        {"op": "FINISH", "job_id": "wrong"},
    ],
)
def test_unknown_or_partial_events_do_not_change_the_state(source, command):
    state = running(source)
    before = carry.pack(source, state)
    with pytest.raises(DomainError):
        carry.apply(source, state, command)
    assert carry.pack(source, state) == before


def test_direct_entrypoints_reject_wrong_objects_without_attribute_errors(source):
    with pytest.raises(DomainError):
        carry.begin(source, carry.State(), None)
    with pytest.raises(DomainError):
        carry.rebind(source, carry.State(), {})
    with pytest.raises(DomainError):
        carry.validate(source, replace(running(source), credit_rule_id={}))
