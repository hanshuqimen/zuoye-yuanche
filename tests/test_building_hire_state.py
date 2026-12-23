"""Canonical office state rejects malformed or undeclared balance authority."""
import copy
from fractions import Fraction as F
from types import SimpleNamespace

import pytest
from hire_save_fixture import make_runtime
from natural_building_fixture import command

from terralocal.server.domain import building_hire_state as hire
from terralocal.server.domain import building_manufacture as manufacture
from terralocal.server.domain import building_production_state as production
from terralocal.server.domain import building_skill_state as skills
from terralocal.server.domain.errors import DomainError


@pytest.fixture(scope='module')
def prepared(tmp_path_factory):
    runtime = make_runtime(tmp_path_factory.mktemp('office-state'))
    try:
        last, point, frame = command(runtime, lambda ctx: manufacture._point(ctx))
        yield SimpleNamespace(data=runtime.data, value=copy.deepcopy(point.production), frame=copy.deepcopy(frame),
            members=copy.deepcopy(last.definition['members']))
    finally:
        runtime.database.close()


def test_v6_descriptor_preserves_existing_trading_power_qualifications_and_zero_initial_balance(prepared):
    data, value = prepared.data, prepared.value
    assert production.is_hire(value) and production.is_power(value) and production.is_trading(value)
    assert production.descriptor(value) == (production.HIRE_TRAJECTORY_SCHEMA, skills.HIRE_POLICY)
    base, binding = skills.unpack(data, value)
    assert skills.pack(data, base, binding, power_context=value['power_context'], hire_context=value['hire_context']) == value
    assert hire.unpack(data, value['hire_context'])['function_b']['pool'].count == 0


@pytest.mark.parametrize('damage', ['catalog', 'count-bool', 'negative', 'noncanonical', 'phase-bool',
    'extra', 'level-bool', 'level-frame', 'missing-power', 'missing-hire', 'old-schema', 'full-progress', 'enabled-int'])
def test_malformed_or_unbound_hire_state_cannot_forecast(prepared, damage):
    value = copy.deepcopy(prepared.value)
    office = value['hire_context']['rooms']['function_b']
    if damage == 'catalog':
        value['hire_context']['catalog_hash'] = 'unmatched-office'
    elif damage == 'count-bool':
        office['pool']['count'] = True
    elif damage == 'negative':
        office['pool']['count'] = -1
    elif damage == 'noncanonical':
        office['pool']['progress']['denominator'] = 2
    elif damage == 'phase-bool':
        office['pool']['progress']['numerator'] = False
    elif damage == 'extra':
        value['hire_context']['unverified'] = 1
    elif damage == 'level-bool':
        office['level'] = True
    elif damage == 'level-frame':
        office['level'] = 2
    elif damage == 'missing-power':
        value.pop('power_context')
    elif damage == 'missing-hire':
        value.pop('hire_context')
    elif damage == 'old-schema':
        value['schema'] = skills.POWER_TRADING_SCHEMA
    elif damage == 'enabled-int':
        office['enabled'] = 1
    else:
        office['pool']['count'] = 2
        office['pool']['progress']['numerator'] = 1
    with pytest.raises(DomainError):
        production.forecast(prepared.data, prepared.frame, value, 0)


def test_elapsed_work_changes_only_dynamic_balances_and_keeps_input_signature_stable(prepared):
    value, frame = copy.deepcopy(prepared.value), copy.deepcopy(prepared.frame)
    frozen = copy.deepcopy((value, frame))
    projected = production.forecast(prepared.data, frame, value, 30)
    assert production.input_signature(projected.production) == production.input_signature(value)
    office = hire.unpack(prepared.data, projected.production['hire_context'])['function_b']
    assert office['pool'].count == 2 and office['pool'].progress == 0
    assert projected.frame['workers']['1']['ap'] == 980 and (value, frame) == frozen


def test_snapshot_partitions_preserve_office_fraction_other_queues_and_shared_charge(prepared):
    whole = production.forecast(prepared.data, prepared.frame, prepared.value, 31)
    first = production.forecast(prepared.data, prepared.frame, prepared.value, 5)
    second = production.forecast(prepared.data, first.frame, first.production, 26)
    assert whole.frame == second.frame and whole.production == second.production
    pool = hire.unpack(prepared.data, first.production['hire_context'])['function_b']['pool']
    assert pool.count == 0 and pool.progress == F(91, 2)


def test_repeated_adoption_and_losing_an_initialized_room_cannot_reset_contacts(prepared):
    with pytest.raises(DomainError):
        skills.hire_action(prepared.data, prepared.frame, prepared.value,
            {'op': 'ADOPT', 'reason': 'Cannot reset', 'catalog_hash': prepared.data.building_hire_rules.hash})
    frame = copy.deepcopy(prepared.frame)
    frame['rooms'].pop('function_b')
    frame['workers']['1']['slot_id'], frame['workers']['1']['index'] = '', -1
    with pytest.raises(DomainError) as error:
        hire.rebind(prepared.data, prepared.value['hire_context'], frame)
    assert error.value.code == 'BUILDING_HIRE_ROOM_IN_USE'


def test_disabling_office_keeps_the_existing_pool_without_spending_more_ap(prepared):
    first = production.forecast(prepared.data, prepared.frame, prepared.value, 5)
    paused = production.activity(prepared.data, first.frame, first.production, {'function_b': 'STOPPED'})
    after = production.forecast(prepared.data, paused.frame, paused.production, 100)
    assert after.production['hire_context'] == paused.production['hire_context']
    assert after.frame['workers']['1']['ap'] == first.frame['workers']['1']['ap']
