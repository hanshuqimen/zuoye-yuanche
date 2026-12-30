"""Carry work belongs to the same exact fatigue/completion clock as production."""
import copy
import json
from dataclasses import replace
from fractions import Fraction
from uuid import UUID

import pytest
from training_carry_fixture import TEXT
from training_clock_fixture import attach, data, frame, run, station

from terralocal.server.domain import building_production_state as production
from terralocal.server.domain import building_skill_state as skills
from terralocal.server.domain import building_training_carry as carry
from terralocal.server.domain import building_training_clock as training
from terralocal.server.domain import building_training_state as state
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.building_training_carry import CarryCatalog


def prepared(*, first=28800, full_consumers=False):
    subject = data(text=TEXT, efficiency=0, full_consumers=full_consumers)
    for char in subject.raw_tables['character_table'].values():
        for skill in char['skills']:
            for condition, duration in zip(skill['levelUpCostCond'], (first, 57600, 86400), strict=True):
                condition['lvlUpTime'] = duration
    attach(subject, subject.raw_tables)
    subject.building_training_carry_catalog = CarryCatalog(subject.building_training_skill_catalog)
    current = frame(ap=(86400, 123, 86400))
    members = {ident: {'char_id': worker['char_id'], **subject.qualifications[ident]}
        for ident, worker in current['workers'].items()}
    empty = training.enable_carry(subject, station(remaining=None), members)
    plan = training.begin(subject, empty, job_id=str(UUID(int=1)), skill_index=0,
        initial_level=0, standard_work=first)
    return subject, current, members, plan


def test_threshold_counts_wall_seconds_and_stops_at_one_lesson_not_idle():
    subject, current, _, plan = prepared()
    early = run(subject, current, plan, 17999)
    assert early.training.carry.elapsed == 17999 and not carry.ready(subject.building_training_carry_catalog, early.training.carry)
    threshold = run(subject, early.frame, early.training, 1)
    assert carry.ready(subject.building_training_carry_catalog, threshold.training.carry)
    assert threshold.training.work.remaining_work == 28800 - 18000 * Fraction(21, 20)
    end = run(subject, current, plan, 40000)
    assert end.training_completed_after == Fraction(192000, 7)
    assert end.training.carry.phase == 'FINISHED' and end.training.carry.elapsed == 18000
    assert end.frame['workers']['1']['ap'] == 86400-Fraction(192000, 7)
    assert end.frame['workers']['2']['ap'] == 123
    later = run(subject, end.frame, end.training, 86400)
    assert later.training == end.training and later.frame == end.frame


def test_next_start_grants_one_credit_without_multiplying_speed_and_departure_keeps_it():
    subject, current, members, plan = prepared()
    end = run(subject, current, plan, 40000)
    closed = replace(end.training, work=None)
    following = training.begin(subject, closed, job_id=str(UUID(int=2)), skill_index=0,
        initial_level=1, standard_work=57600)
    assert following.work.remaining_work == following.carry.initial_credit == 28800
    assert following.carry.elapsed == 0 and following.carry.starts == 2
    left = training.relocate(subject, following, None, '2', members)
    moved = copy.deepcopy(end.frame)
    moved['workers']['1'].update(slot_id='', index=-1)
    advanced = run(subject, moved, left, 100)
    assert advanced.training.work.remaining_work == 28700
    assert advanced.training.carry.initial_credit == 28800 and advanced.training.carry.elapsed == 0


def test_fatigue_uses_shared_exact_cut_and_does_not_mint_more_qualified_seconds():
    subject, current, _, plan = prepared()
    current['workers']['1']['ap'] = 1010
    end = run(subject, current, plan, 30000)
    assert end.training.carry.elapsed == 1000
    assert not carry.ready(subject.building_training_carry_catalog, end.training.carry)
    assert end.training.carry.phase == 'FINISHED'
    assert end.frame['workers']['1']['ap'] == 0


def test_two_short_lessons_do_not_accumulate_and_return_does_not_restore_old_meter():
    subject, current, members, plan = prepared(first=1000)
    end = run(subject, current, plan, 1500)
    assert end.training.carry.elapsed == Fraction(20000, 21)
    closed = replace(end.training, work=None)
    following = training.begin(subject, closed, job_id=str(UUID(int=2)), skill_index=0,
        initial_level=0, standard_work=1000)
    assert following.work.remaining_work == 1000 and following.carry.elapsed == 0
    removed = training.relocate(subject, closed, None, '2', members)
    returned = training.relocate(subject, removed, '1', '2', members)
    assert returned.carry.elapsed == 0 and returned.carry.generation == closed.carry.generation + 2


def test_context_json_resume_and_split_observation_preserve_all_sources_work_and_AP():
    subject, current, members, plan = prepared()
    binding = skills.context(subject, {ident: {**member, 'account_id': 1} for ident, member in members.items()})
    # skill_context expects the existing authored member shape; extra account
    # identity is irrelevant to this pure calculation and never a paid proof.
    context = state.pack(subject, plan, 3, members)
    value = skills.pack(subject, production.empty(subject, current), binding, training_context=context)
    assert production.descriptor(value)[0] == production.TRAINING_CARRY_TRAJECTORY_SCHEMA
    first = production.forecast(subject, current, value, Fraction(333, 7))
    restored = json.loads(json.dumps(first.production))
    second = production.forecast(subject, first.frame, restored, 30000-Fraction(333, 7))
    whole = production.forecast(subject, current, value, 30000)
    assert second.production == whole.production and second.frame == whole.frame
    assert skills.input_signature(value) == skills.input_signature(first.production) == skills.input_signature(second.production)
    assert state._station(second.production['training_context']['station'], data=subject).carry.phase == 'FINISHED'


@pytest.mark.parametrize('damage', ['source', 'schema', 'drop', 'role', 'lesson', 'credit', 'remaining'])
def test_bad_or_downgraded_carry_bindings_are_rejected(damage):
    subject, _, members, plan = prepared()
    context = state.pack(subject, plan, 3, members)
    if damage == 'source':
        context['carry_catalog_hash'] = 'other'
    elif damage == 'schema':
        context['schema'] = state.SCHEMA
    elif damage == 'drop':
        context['station'].pop('carry')
    elif damage == 'role':
        context['station']['carry']['pair']['trainer_id'] = '3'
    elif damage == 'lesson':
        context['station']['carry']['lesson']['standard_work']['numerator'] += 1
    elif damage == 'credit':
        context['station']['carry']['initial_credit']['numerator'] = 1
    else:
        context['station']['work']['remaining_work']['numerator'] += 1
    with pytest.raises(DomainError):
        state.bindings(subject, context, members)


def test_legacy_training_cannot_silently_use_carry_without_explicit_adoption():
    subject, _, members, _ = prepared()
    with pytest.raises(DomainError):
        state.pack(subject, station(remaining=28800), 3, members)
