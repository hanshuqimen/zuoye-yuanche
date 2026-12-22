"""Closed-form skill-clock boundaries; every input is explicitly authored."""
import copy
from dataclasses import replace
from fractions import Fraction as F

import pytest
from test_building_skill_effects import QUALIFICATIONS, data, frame, room

from terralocal.server.domain import building_manufacture_math as factory
from terralocal.server.domain import building_skill_simulation as clock
from terralocal.server.domain import building_trade_simulation as base_clock
from terralocal.server.domain import building_trading_choices as choices
from terralocal.server.domain import building_trading_math as trade
from terralocal.server.domain.errors import DomainError


def edit(values):
    table = values['building_data']
    table['rooms']['MEETING'] = copy.deepcopy(table['rooms']['HIRE'])
    table['rooms']['MEETING']['id'] = 'MEETING'
    table['manpowerDisplayFactor'] = 3600
    table['controlData']['basicCostBuff'] = 0
    table['tiredApThreshold'] = 0
    for key in ('manufactManpowerCostByNum', 'tradingManpowerCostByNum'):
        table[key] = [0] * len(table[key])
    table['manufactData']['phases'][0]['outputCapacity'] = 2
    table['tradingData']['phases'][0]['orderLimit'] = 2
    for recipe in table['manufactFormulas'].values():
        recipe['costPoint'], recipe['weight'] = 100, 1
    for phase in table['dormData']['phases']:
        phase['manpowerRecover'] = 1


def source(assignments=None):
    return data([[], [], []] if assignments is None else assignments, edit=edit)


def station(catalog):
    return base_clock.create_station(catalog, 'O_GOLD', 1, '01' * 32)


def run(value, state, seconds, *, queues=None, stations=None, enabled=None, trading_enabled=None):
    queues = {} if queues is None else queues
    stations = {} if stations is None else stations
    return clock.advance(value, state, queues, stations, seconds, QUALIFICATIONS,
        enabled={slot: True for slot in queues} if enabled is None else enabled,
        trading_enabled={slot: True for slot in stations} if trading_enabled is None else trading_enabled)


def factory_case():
    value = source([[('MANUFACTURE', '进驻制造站时，生产力+20%，仓库容量上限+2，心情每小时消耗-0.25', ['F_GOLD'])], [], []])
    state = frame({'factory': room('MANUFACTURE')}, ['factory', '', ''], balances=(1000, 1000, 1000))
    queue = factory.create(value.building_manufacture_catalog, 'made-gold', 10).queue
    return value, state, queue


def test_speed_capacity_and_personal_cost_use_one_exact_interval():
    value, state, queue = factory_case()
    frozen = copy.deepcopy((state, queue))
    result = run(value, state, 100, queues={'factory': queue})
    assert result.queues['factory'].output == 1 and result.queues['factory'].progress == 21
    assert result.frame['workers']['1']['ap'] == 925
    assert result.effects.rooms['factory'].manufacture_capacity == 2 and result.rates['1'] == F(-3, 4)
    assert result.skill_effects_included and (state, queue) == frozen


def test_skill_capacity_full_stops_ap_at_the_actual_fraction_and_never_banks_idle_time():
    value, state, queue = factory_case()
    result = run(value, state, 1000, queues={'factory': queue})
    assert result.queues['factory'].output == 4 and result.queues['factory'].remaining == 6
    assert result.frame['workers']['1']['ap'] == 1000 - F(30000, 121)
    assert result.boundaries[0].duration == F(40000, 121)
    assert result.frame['rooms']['factory']['status'] == 'STOPPED' and result.rates['1'] == 0
    empty = factory.collect(value.building_manufacture_catalog, result.queues['factory']).queue
    later = run(value, result.frame, 1, queues={'factory': empty})
    assert later.queues['factory'].output == 0 and later.queues['factory'].progress == F(121, 100)


def test_tired_worker_loses_both_skill_and_one_percent_from_the_boundary_onward():
    value = source([[('MANUFACTURE', '进驻制造站时，生产力+20%', ['F_GOLD'])], [], []])
    state = frame({'factory': room('MANUFACTURE')}, ['factory', '', ''], balances=(1, 1000, 1000))
    queue = factory.create(value.building_manufacture_catalog, 'made-gold', 10).queue
    result = run(value, state, 100, queues={'factory': queue})
    assert result.boundaries[0].duration == 1 and result.boundaries[0].became_tired == ('1',)
    assert result.queues['factory'].output == 1 and result.queues['factory'].progress == F(21, 100)
    assert result.frame['workers']['1']['ap'] == 0 and result.effects.rooms['factory'].manufacture_speed == 0


def test_partitioned_forecasts_preserve_exact_ap_queue_and_choices():
    value, state, queue = factory_case()
    a = run(value, state, 17, queues={'factory': queue})
    b = run(value, a.frame, 983, queues=a.queues)
    whole = run(value, state, 1000, queues={'factory': queue})
    assert b.frame == whole.frame and b.queues == whole.queues and b.rates == whole.rates


def test_shrinking_capacity_keeps_existing_outputs_and_charges_no_stopped_time():
    value = source([[('MANUFACTURE', '进驻制造站时，仓库容量上限-1', [])], [], []])
    state = frame({'factory': room('MANUFACTURE')}, ['factory', '', ''], balances=(1000, 1000, 1000))
    queue = replace(factory.create(value.building_manufacture_catalog, 'made-gold', 8).queue, output=2)
    result = run(value, state, 100, queues={'factory': queue})
    assert result.queues['factory'] == queue and result.frame['workers']['1']['ap'] == 1000
    assert result.frame['rooms']['factory']['status'] == 'STOPPED'


def test_empty_enabled_factory_never_charges_ap_from_a_stale_working_status():
    value, state, _ = factory_case()
    result = run(value, state, 100, queues={'factory': None})
    assert result.frame['rooms']['factory']['status'] == 'STOPPED' and result.frame['workers']['1']['ap'] == 1000


def trade_case():
    value = source([[], [('TRADING', '进驻贸易站时，订单获取效率+20%，且订单上限+1', [])], []])
    state = frame({'trade': room('TRADING')}, ['', 'trade', ''], balances=(1000, 40000, 1000))
    return value, state, station(value.building_trading_catalog)


def test_trade_skill_boosts_progress_and_preserves_the_start_choice_on_repeated_reads():
    value, state, current = trade_case()
    frozen = copy.deepcopy((state, current))
    a = run(value, state, 100, stations={'trade': current})
    b = run(value, state, 100, stations={'trade': current})
    assert a.trading == b.trading and a.trading['trade'].queue.pending.progress == 121
    assert a.trading['trade'].choices.draws == 1 and (state, current) == frozen


def test_trade_bonus_limit_stops_after_three_orders_and_retains_only_three_draws():
    value, state, current = trade_case()
    result = run(value, state, 30000, stations={'trade': current})
    assert len(result.trading['trade'].queue.stock) == 3 and result.trading['trade'].choices.draws == 3
    assert result.trading['trade'].queue.pending is None
    assert result.frame['workers']['2']['ap'] == 40000 - F(2592000, 121)
    assert result.rates['2'] == 0


def test_simultaneous_order_completion_and_tired_capacity_loss_never_draws_the_next_order():
    value, state, current = trade_case()
    catalog = value.building_trading_catalog
    prepared = trade.advance(catalog, current.queue, 1, [trade.Interval(F(8640), 1, 0, True, capacity_bonus=1)], draws=[0, 0])
    assert len(prepared.queue.stock) == 1 and prepared.queue.pending.order.inst_id == 2
    queue = replace(prepared.queue, pending=replace(prepared.queue.pending, progress=F(8640) - F(121, 100)))
    current = base_clock.Station(queue, choices.consume(current.choices, 2))
    state['workers']['2']['ap'] = 1
    result = run(value, state, 1, stations={'trade': current})
    assert result.boundaries[0].became_tired == ('2',) and result.boundaries[0].completed_orders == (('trade', 2),)
    assert result.frame['rooms']['trade']['status'] == 'STOPPED'
    assert [order.inst_id for order in result.trading['trade'].queue.stock] == [1, 2]
    assert result.trading['trade'].queue.serial == result.trading['trade'].choices.draws == 2
    assert result.trading['trade'].queue.pending is None


def test_control_skill_changes_the_future_factory_rate_without_rewriting_prior_work():
    value = source([[('CONTROL', '进驻控制中枢时，所有制造站生产力+20%（同种效果取最高）', [])], [], []])
    state = frame({'control': room('CONTROL'), 'factory': room('MANUFACTURE')}, ['control', 'factory', ''], balances=(1, 10000, 1000))
    queue = factory.create(value.building_manufacture_catalog, 'made-gold', 10).queue
    result = run(value, state, 100, queues={'factory': queue})
    assert result.boundaries[0].duration == 1 and result.boundaries[0].became_tired == ('1',)
    assert result.queues['factory'].output == 1 and result.queues['factory'].progress == F(6, 5)
    assert result.frame['workers']['2']['ap'] == 9900


def test_dorm_recovery_uses_highest_all_and_personal_deltas_in_the_same_clock():
    value = source([[('DORMITORY', '进驻宿舍时，该宿舍内所有干员的心情每小时恢复+0.2（同种效果取最高）', [])],
        [('DORMITORY', '进驻宿舍时，自身心情每小时恢复-0.1，该宿舍内所有干员的心情每小时恢复+0.3（同种效果取最高）', [])], []])
    state = frame({'dorm': room('DORMITORY', status='REST')}, ['dorm', 'dorm', 'dorm'], balances=(0, 0, 0))
    result = run(value, state, 10)
    assert [result.frame['workers'][str(i)]['ap'] for i in range(1, 4)] == [13, 12, 13]


def test_zero_speed_does_not_divide_by_zero_and_starts_only_after_tired_bonus_disappears():
    value = source([[('TRADING', '进驻贸易站时，订单获取效率-101%', [])], [], []])
    state = frame({'trade': room('TRADING')}, ['trade', '', ''], balances=(1, 1000, 1000))
    result = run(value, state, 10, stations={'trade': station(value.building_trading_catalog)})
    assert result.trading['trade'].queue.pending.progress == 9 and result.trading['trade'].choices.draws == 1
    assert result.frame['workers']['1']['ap'] == 0


def test_no_active_skill_matches_the_existing_joint_clock():
    value = source()
    state = frame({'factory': room('MANUFACTURE'), 'trade': room('TRADING')}, ['factory', 'trade', ''], balances=(1000, 40000, 1000))
    queue = factory.create(value.building_manufacture_catalog, 'made-gold', 9).queue
    stations = {'trade': station(value.building_trading_catalog)}
    result = run(value, state, 20000, queues={'factory': queue}, stations=stations)
    previous = base_clock.advance(value.building_morale_rules, value.building_manufacture_catalog, value.building_trading_catalog,
        state, {'factory': queue}, stations, 20000, enabled={'factory': True}, trading_enabled={'trade': True})
    assert result.frame == previous.frame and result.queues == previous.queues and result.trading == previous.trading


@pytest.mark.parametrize(('kind', 'description'), [('POWER', '进驻发电站时，无人机充能速度+20%'),
    ('HIRE', '进驻人力办公室时，人脉资源的联络速度+20%'), ('MEETING', '进驻会客室时，线索搜集速度提升20%')])
def test_effects_without_a_progress_consumer_are_explicit_rejections(kind, description):
    value = source([[(kind, description, [])], [], []])
    state = frame({'job': room(kind)}, ['job', '', ''], balances=(1000, 1000, 1000))
    frozen = copy.deepcopy(state)
    with pytest.raises(DomainError) as error:
        run(value, state, 10)
    assert error.value.code == 'BUILDING_SKILL_CONSUMER_UNAVAILABLE' and state == frozen


def test_positive_work_ap_is_not_clamped_or_silently_settled_as_an_unbound_regime():
    value = source([[('MANUFACTURE', '进驻制造站时，心情每小时消耗-2', [])], [], []])
    state = frame({'factory': room('MANUFACTURE')}, ['factory', '', ''], balances=(1000, 1000, 1000))
    queue = factory.create(value.building_manufacture_catalog, 'made-gold', 10).queue
    with pytest.raises(DomainError) as error:
        run(value, state, 10, queues={'factory': queue})
    assert error.value.code == 'BUILDING_SKILL_POSITIVE_WORK_AP_UNVERIFIED'


def test_multiple_capacity_skills_per_provider_bound_all_orders_without_a_false_no_progress_error():
    value = source([[('TRADING', '进驻贸易站时，订单上限+10，心情每小时消耗-1', []),
        ('TRADING', '进驻贸易站时，订单上限+10', [])], [], []])
    state = frame({'trade': room('TRADING')}, ['trade', '', ''], balances=(80000, 1000, 1000))
    result = run(value, state, 300000, stations={'trade': station(value.building_trading_catalog)})
    assert len(result.trading['trade'].queue.stock) == 22
    assert result.trading['trade'].choices.draws == 22 and result.frame['workers']['1']['ap'] == 80000
