"""Trade/factory/AP counterexamples with explicit authored facilities and streams."""
import copy
from dataclasses import replace
from fractions import Fraction as F

import pytest
from test_building_base_simulation import rules as factory_rules
from test_building_manufacture_math import inputs as factory_inputs
from test_building_trading_math import inputs as trade_inputs

from terralocal.server.domain import building_manufacture_math as factory
from terralocal.server.domain import building_trade_simulation as joint
from terralocal.server.domain import building_trading_choices as choices
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.building_manufacture import ManufactureCatalog
from terralocal.server.gamedata.building_trading import TradingCatalog


def rules():
    value = factory_rules()
    value.capacities['TRADING'], value.room_limits['TRADING'] = [1, 2, 3], 3
    value.team_cost['TRADING'] = [0, 0, 0, 0]
    value.characters['char']['maximum_ap'] = 100_000
    return value


@pytest.fixture
def catalogs():
    return (ManufactureCatalog(*factory_inputs(), data_hash='authored-joint-clock'),
            TradingCatalog(*trade_inputs(), data_hash='authored-joint-clock'))


def frame(ap=50_000, *, level=1):
    return {'rooms': {'trade': {'kind': 'TRADING', 'level': level, 'comfort': 0, 'status': 'WORKING'}},
            'workers': {'2': {'char_id': 'char', 'slot_id': 'trade', 'index': 0, 'ap': F(ap)}}}


def station(source, level=1, seed='01', strategy='O_GOLD'):
    return joint.create_station(source, strategy, level, seed * 32)


def run(catalogs, state, current, seconds, *, queues=None, enabled=None, trading_enabled=None, morale_rules=None):
    return joint.advance(morale_rules or rules(), *catalogs, state, queues or {}, current, seconds,
        enabled=enabled or {}, trading_enabled={'trade': True} if trading_enabled is None else trading_enabled)


def test_full_trade_stops_charging_heart_at_exact_boundary_not_observation_end(catalogs):
    state, stations = frame(), {'trade': station(catalogs[1])}
    original = copy.deepcopy((state, stations))
    result = run(catalogs, state, stations, 100_000)
    assert result.frame['workers']['2']['ap'] == 50_000 - F(1_728_000, 101)
    assert result.frame['rooms']['trade']['status'] == 'STOPPED'
    assert len(result.trading['trade'].queue.stock) == 2 and result.trading['trade'].queue.pending is None
    assert result.trading['trade'].choices.draws == 2
    assert [row.duration for row in result.boundaries[:2]] == [F(864_000, 101), F(864_000, 101)]
    assert result.boundaries[1].stopped_rooms == ('trade',)
    assert (state, stations) == original


def test_trade_fatigue_changes_future_speed_before_order_completion(catalogs):
    result = run(catalogs, frame(100), {'trade': station(catalogs[1])}, 20_000)
    assert [row.duration for row in result.boundaries] == [100, 8539, 8640, 2721]
    assert result.boundaries[0].became_tired == ('2',)
    assert result.frame['workers']['2']['ap'] == 0
    assert len(result.trading['trade'].queue.stock) == 2 and result.trading['trade'].choices.draws == 2


def test_control_fatigue_recomputes_trade_heart_cost(catalogs):
    state, model = frame(), rules()
    state['rooms']['control'] = {'kind': 'CONTROL', 'level': 1, 'comfort': 0, 'status': 'WORKING'}
    state['workers']['3'] = {'char_id': 'char', 'slot_id': 'control', 'index': 0, 'ap': F(1)}
    model.control_cost = F(-1, 2)
    result = run(catalogs, state, {'trade': station(catalogs[1])}, 10, morale_rules=model)
    assert result.boundaries[0].duration == 2 and result.boundaries[0].became_tired == ('3',)
    assert result.frame['workers']['2']['ap'] == 49_991
    assert result.trading['trade'].queue.pending.progress == F(101, 10)


def test_simultaneous_factory_and_trade_completion_share_one_ap_boundary(catalogs):
    manufacturing, trading = catalogs
    state = frame()
    state['rooms']['factory'] = {'kind': 'MANUFACTURE', 'level': 1, 'comfort': 0, 'status': 'WORKING'}
    state['workers']['1'] = {'char_id': 'char', 'slot_id': 'factory', 'index': 0, 'ap': F(50_000)}
    selected = run(catalogs, state, {'trade': station(trading)}, 0,
        queues={'factory': None}, enabled={'factory': False}).trading['trade']
    selected = replace(selected, queue=replace(selected.queue,
        pending=replace(selected.queue.pending, progress=F(8630))))
    result = run(catalogs, state, {'trade': selected}, 10,
        queues={'factory': factory.create(manufacturing, 'free', 1).queue}, enabled={'factory': True})
    assert result.boundaries[0].duration == F(1000, 101)
    assert result.boundaries[0].stopped_rooms == ('factory',)
    assert result.boundaries[0].completed_orders == (('trade', 1),)
    assert result.frame['workers']['1']['ap'] == 50_000 - F(1000, 101)
    assert result.frame['workers']['2']['ap'] == 49_990
    assert result.trading['trade'].queue.pending.progress == F(1, 10)
    assert result.trading['trade'].choices.draws == 2


def test_partitioned_observations_keep_the_same_orders_choices_ap_and_factory_outputs(catalogs):
    manufacturing, trading = catalogs
    state = frame(level=3)
    state['rooms']['factory'] = {'kind': 'MANUFACTURE', 'level': 1, 'comfort': 0, 'status': 'WORKING'}
    state['workers']['1'] = {'char_id': 'char', 'slot_id': 'factory', 'index': 0, 'ap': F(50_000)}
    queues = {'factory': factory.create(manufacturing, 'free', 99).queue}
    stations = {'trade': station(trading, level=3)}
    whole = run(catalogs, state, stations, 30_000, queues=queues, enabled={'factory': True})
    first = run(catalogs, state, stations, 4000, queues=queues, enabled={'factory': True})
    second = run(catalogs, first.frame, first.trading, 26_000, queues=first.queues, enabled={'factory': True})
    assert (second.frame, second.queues, second.trading) == (whole.frame, whole.queues, whole.trading)
    assert first.orders_completed.get('trade', ()) + second.orders_completed.get('trade', ()) == whole.orders_completed['trade']


def test_zero_time_observation_only_starts_once_and_station_codec_retains_choices(catalogs):
    initial = {'trade': station(catalogs[1])}
    first = run(catalogs, frame(), initial, 0)
    again = run(catalogs, first.frame, first.trading, 0)
    assert first.trading == again.trading and first.trading['trade'].choices.draws == 1
    raw = joint.pack_station(catalogs[1], first.trading['trade'])
    assert joint.unpack_station(catalogs[1], raw) == first.trading['trade']


@pytest.mark.parametrize('mode', ['unprepared', 'paused', 'unstaffed'])
def test_nonrunning_trade_does_not_draw_produce_or_consume_ap(catalogs, mode):
    state = frame()
    stations = {'trade': None if mode == 'unprepared' else station(catalogs[1])}
    if mode == 'unstaffed':
        state['workers']['2']['slot_id'], state['workers']['2']['index'] = '', -1
    result = run(catalogs, state, stations, 100_000, trading_enabled={'trade': mode != 'paused'})
    assert result.trading == stations and result.frame['workers']['2']['ap'] == 50_000
    assert result.frame['rooms']['trade']['status'] == 'STOPPED'


def test_facility_streams_are_independent_of_dictionary_iteration_order(catalogs):
    state = frame(level=3)
    state['rooms']['trade_b'] = copy.deepcopy(state['rooms']['trade'])
    state['workers']['3'] = {**state['workers']['2'], 'slot_id': 'trade_b'}
    values = {'trade': station(catalogs[1], level=3, seed='01'), 'trade_b': station(catalogs[1], level=3, seed='02')}
    enabled = {'trade': True, 'trade_b': True}
    first = run(catalogs, state, values, 20_000, trading_enabled=enabled)
    other = {**state, 'rooms': dict(reversed(list(state['rooms'].items())))}
    second = run(catalogs, other, dict(reversed(list(values.items()))), 20_000, trading_enabled=enabled)
    assert first.frame == second.frame and first.trading == second.trading
    assert first.boundaries == second.boundaries


def test_long_offline_horizon_has_bounded_events_instead_of_per_second_ticks(catalogs):
    result = run(catalogs, frame(level=3), {'trade': station(catalogs[1], level=3)}, 253_402_300_799)
    assert len(result.trading['trade'].queue.stock) == 4 and result.trading['trade'].choices.draws == 4
    assert len(result.boundaries) <= 6


@pytest.mark.parametrize('damage', ['source', 'capacity', 'missing-slot', 'bad-flag', 'draw-counter'])
def test_wrong_version_capacity_map_or_choice_source_is_rejected(catalogs, damage):
    values, model, enabled = {'trade': station(catalogs[1])}, rules(), {'trade': True}
    if damage == 'source':
        changed = TradingCatalog(*trade_inputs(), data_hash='other-version')
        catalogs = (catalogs[0], changed)
    elif damage == 'capacity':
        model.capacities['TRADING'][0] = 2
    elif damage == 'missing-slot':
        values = {}
    elif damage == 'bad-flag':
        enabled['trade'] = 1
    else:
        values['trade'] = replace(values['trade'], choices=choices.consume(values['trade'].choices, 1))
    with pytest.raises(DomainError):
        run(catalogs, frame(), values, 1, trading_enabled=enabled, morale_rules=model)


def test_pausing_partway_preserves_pending_identity_progress_stream_and_ap(catalogs):
    started = run(catalogs, frame(), {'trade': station(catalogs[1])}, 10)
    paused = run(catalogs, started.frame, started.trading, 100_000, trading_enabled={'trade': False})
    assert paused.trading == started.trading
    assert paused.frame['workers']['2']['ap'] == started.frame['workers']['2']['ap']
    resumed = run(catalogs, paused.frame, paused.trading, 0)
    assert resumed.trading == started.trading


def test_other_station_completion_boundaries_do_not_change_this_stations_choices(catalogs):
    state = frame(level=3)
    state['rooms']['trade_b'] = copy.deepcopy(state['rooms']['trade'])
    state['workers']['3'] = {**state['workers']['2'], 'slot_id': 'trade_b'}
    own = station(catalogs[1], level=3, seed='01')
    first = run(catalogs, state, {'trade': own, 'trade_b': None}, 30_000,
        trading_enabled={'trade': True, 'trade_b': False})
    second = run(catalogs, state, {'trade': own, 'trade_b': station(catalogs[1], level=3, seed='02')}, 30_000,
        trading_enabled={'trade': True, 'trade_b': True})
    assert first.trading['trade'] == second.trading['trade']
    assert first.frame['workers']['2']['ap'] == second.frame['workers']['2']['ap']


def test_full_trade_can_rest_other_operators_without_new_orders_or_draws(catalogs):
    filled = run(catalogs, frame(), {'trade': station(catalogs[1])}, 30_000)
    state = copy.deepcopy(filled.frame)
    state['rooms']['dorm'] = {'kind': 'DORMITORY', 'level': 1, 'comfort': 50, 'status': 'REST'}
    state['workers']['3'] = {'char_id': 'char', 'slot_id': 'dorm', 'index': 0, 'ap': F(0)}
    rested = run(catalogs, state, filled.trading, 100)
    assert rested.trading == filled.trading
    assert rested.frame['workers']['2']['ap'] == filled.frame['workers']['2']['ap']
    assert rested.frame['workers']['3']['ap'] == 400
