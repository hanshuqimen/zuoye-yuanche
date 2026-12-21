"""Joint-clock counterexamples: a full/finished factory must stop charging morale."""
import copy
from fractions import Fraction as F
from types import SimpleNamespace

import pytest
from test_building_manufacture_math import inputs

from terralocal.server.domain import building_base_simulation as joint
from terralocal.server.domain import building_manufacture_math as factory
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.building_manufacture import ManufactureCatalog


@pytest.fixture
def source():
    return ManufactureCatalog(*inputs(), data_hash='authored-joint-clock')


def rules():
    return SimpleNamespace(data_hash='authored-joint-clock', display_factor=3600, tired_threshold=0,
        capacities={'MANUFACTURE': [1, 2, 3], 'CONTROL': [1], 'DORMITORY': [2]},
        room_limits={'MANUFACTURE': 3, 'CONTROL': 1, 'DORMITORY': 1},
        global_comfort_limit=100, comfort_limits=[100], comfort_factor=25,
        characters={'char': {'maximum_ap': 100}}, control_cost=0,
        team_cost={'MANUFACTURE': [0, 0, 0, 0]}, dorm_recovery=[2])


def frame(ap=100):
    return {'rooms': {'factory': {'kind': 'MANUFACTURE', 'level': 1, 'comfort': 0, 'status': 'WORKING'}},
            'workers': {'1': {'char_id': 'char', 'slot_id': 'factory', 'index': 0, 'ap': F(ap)}}}


def call(source, state, queue, seconds, **kwargs):
    return joint.advance(rules(), source, state, {'factory': queue}, seconds, enabled={'factory': True}, **kwargs)


def test_full_capacity_stops_heart_consumption_at_exact_fraction_not_observation_end(source):
    queue = factory.create(source, 'free', 9).queue
    result = call(source, frame(), queue, 100)
    assert result.queues['factory'].output == 2 and result.queues['factory'].remaining == 7
    assert result.frame['workers']['1']['ap'] == F(8100, 101)
    assert result.frame['rooms']['factory']['status'] == 'STOPPED'
    assert [b.duration for b in result.boundaries] == [F(2000, 101), F(8100, 101)]
    assert result.boundaries[0].stopped_rooms == ('factory',)


def test_finished_queue_stops_heart_before_capacity_and_respects_paid_reservations(source):
    result = call(source, frame(), factory.create(source, 'costed', 1).queue, 100)
    assert result.frame['workers']['1']['ap'] == F(9100, 101)
    assert result.completed == {'factory': 1} and result.consumed_reservations == {'input': 2, 'currency': 7}
    assert result.queues['factory'].progress == 0 and result.queues['factory'].remaining == 0


def test_fatigue_boundary_removes_only_worker_bonus_and_base_work_continues(source):
    result = call(source, frame(1), factory.create(source, 'free', 1).queue, 12)
    assert result.frame['workers']['1']['ap'] == 0 and result.completed == {'factory': 1}
    assert result.boundaries[0].duration == 1 and result.boundaries[0].became_tired == ('1',)
    assert result.boundaries[1].duration == F(899, 100)
    assert result.boundaries[1].stopped_rooms == ('factory',)


def test_large_observation_equals_partitioned_observations_without_idle_time_credit(source):
    q, initial = factory.create(source, 'free', 9).queue, frame()
    a = call(source, initial, q, 5)
    b = call(source, a.frame, a.queues['factory'], 95)
    whole = call(source, initial, q, 100)
    assert b.frame == whole.frame and b.queues == whole.queues
    claimed = factory.collect(source, b.queues['factory'])
    later = call(source, b.frame, claimed.queue, 1)
    assert later.completed == {} and later.queues['factory'].progress == F(101, 100)
    assert later.frame['workers']['1']['ap'] == F(7999, 101)


@pytest.mark.parametrize('reason', ['explicit-pause', 'empty-plan', 'zero-quantity', 'unmanned'])
def test_nonrunning_factory_does_not_charge_heart_or_produce(source, reason):
    state = frame()
    q, enabled = factory.create(source, 'free', 9).queue, True
    if reason == 'explicit-pause':
        enabled = False
    elif reason == 'empty-plan':
        q = None
    elif reason == 'zero-quantity':
        q = factory.create(source, 'free', 0).queue
    else:
        state['workers']['1']['slot_id'], state['workers']['1']['index'] = '', -1
    result = joint.advance(rules(), source, state, {'factory': q}, 100, enabled={'factory': enabled})
    assert result.frame['workers']['1']['ap'] == 100 and result.completed == {}
    assert result.queues['factory'] == q and result.frame['rooms']['factory']['status'] == 'STOPPED'


def test_control_fatigue_recomputes_global_heart_rate_before_factory_finishes(source):
    config = rules()
    config.display_factor, config.control_cost = 36_000, -1
    state = frame()
    state['rooms']['control'] = {'kind': 'CONTROL', 'level': 1, 'comfort': 0, 'status': 'WORKING'}
    state['workers']['2'] = {'char_id': 'char', 'slot_id': 'control', 'index': 0, 'ap': F(9)}
    result = joint.advance(config, source, state, {'factory': factory.create(source, 'free', 1).queue},
        20, enabled={'factory': True})
    assert result.boundaries[0].duration == 1 and result.boundaries[0].became_tired == ('2',)
    assert result.frame['workers']['1']['ap'] == F(201, 101)
    assert result.frame['workers']['2']['ap'] == 0 and result.completed == {'factory': 1}


def test_two_factories_stop_independently_while_dorm_recovers(source):
    state = frame()
    state['rooms']['factory_b'] = copy.deepcopy(state['rooms']['factory'])
    state['workers']['2'] = {'char_id': 'char', 'slot_id': 'factory_b', 'index': 0, 'ap': F(0)}
    state['rooms']['dorm'] = {'kind': 'DORMITORY', 'level': 1, 'comfort': 0, 'status': 'REST'}
    state['workers']['3'] = {'char_id': 'char', 'slot_id': 'dorm', 'index': 0, 'ap': F(0)}
    result = joint.advance(rules(), source, state,
        {'factory': factory.create(source, 'free', 1).queue, 'factory_b': factory.create(source, 'free', 2).queue},
        100, enabled={'factory': True, 'factory_b': True})
    assert result.completed == {'factory': 1, 'factory_b': 2}
    assert result.boundaries[0].stopped_rooms == ('factory',)
    assert result.boundaries[1].stopped_rooms == ('factory_b',)
    assert result.frame['workers']['1']['ap'] == F(9100, 101)
    assert result.frame['workers']['2']['ap'] == 0 and result.frame['workers']['3']['ap'] == 100


def test_inputs_remain_unchanged_and_zero_time_only_derives_explicit_idle_status(source):
    state = frame()
    original = copy.deepcopy(state)
    empty = call(source, state, None, 0)
    assert state == original and empty.frame['workers'] == original['workers']
    assert empty.frame['rooms']['factory']['status'] == 'STOPPED' and empty.boundaries == ()
    assert not empty.skill_effects_included and empty.policy == 'base-only-manufacture-morale-v1'


def test_fatigue_and_full_storage_at_same_fraction_share_one_boundary(source):
    result = call(source, frame(F(2000, 101)), factory.create(source, 'free', 9).queue, 100)
    assert result.boundaries[0] == joint.Boundary(F(2000, 101), ('1',), ('factory',))
    assert result.frame['workers']['1']['ap'] == 0 and result.completed == {'factory': 2}


def test_simultaneous_factory_completion_is_deterministic_and_does_not_double_consume(source):
    state = frame()
    state['rooms']['factory_b'] = copy.deepcopy(state['rooms']['factory'])
    state['workers']['2'] = {'char_id': 'char', 'slot_id': 'factory_b', 'index': 0, 'ap': F(100)}
    queue = factory.create(source, 'costed', 1).queue
    result = joint.advance(rules(), source, state, {'factory_b': queue, 'factory': queue}, 20,
        enabled={'factory': True, 'factory_b': True})
    assert result.boundaries[0].stopped_rooms == ('factory', 'factory_b')
    assert result.completed == {'factory': 1, 'factory_b': 1}
    assert result.consumed_reservations == {'input': 4, 'currency': 14}


@pytest.mark.parametrize('damage', ['source', 'capacity', 'missing-queue', 'missing-enable', 'bool-time', 'float-time', 'bad-queue'])
def test_unmatched_or_ambiguous_joint_inputs_are_rejected(source, damage):
    config, state = rules(), frame()
    queues, enable, seconds = {'factory': None}, {'factory': True}, 10
    if damage == 'source':
        config.data_hash = 'different-version'
    elif damage == 'capacity':
        config.capacities['MANUFACTURE'][0] = 2
    elif damage == 'missing-queue':
        queues = {}
    elif damage == 'missing-enable':
        enable = {}
    elif damage == 'bool-time':
        seconds = True
    elif damage == 'bad-queue':
        queues['factory'] = 'unbound-state'
    else:
        seconds = 1.5
    with pytest.raises(DomainError):
        joint.advance(config, source, state, queues, seconds, enabled=enable)
