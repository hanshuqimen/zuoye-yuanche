"""Exact office-full/fatigue events share the existing manufacturing/trade/AP clock."""
import copy
from fractions import Fraction as F

import pytest
from test_building_skill_effects import QUALIFICATIONS, data, frame, room
from test_building_skill_simulation import edit, station

from terralocal.server.domain import building_hire_math as hire
from terralocal.server.domain import building_manufacture_math as factory
from terralocal.server.domain import building_power_math as power
from terralocal.server.domain import building_skill_simulation as clock
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.building_hire import HireRules
from terralocal.server.gamedata.building_power import PowerRules


def source(assignments=None):
    def inputs(values):
        edit(values)
        table = values['building_data']
        table['humanResourceLimit'] = 100
        table['hireData'] = {'basicSpeedBuff': 0.1, 'phases': [
            {'economizeRate': 0, 'refreshTimes': 2, 'resSpeed': 10} for _ in table['rooms']['HIRE']['phases']]}
        table['powerData'] = {'basicSpeedBuff': 0.05, 'phases': None}
        table['laborRecoverTime'] = 10
    assignments = [[('HIRE', '进驻人力办公室时，人脉资源的联络速度+20%', [])], [], []] if assignments is None else assignments
    value = data(assignments, edit=inputs)
    identity = value.building_morale_rules.data_hash
    value.building_hire_rules = HireRules(value.raw_tables['building_data'], data_hash=identity)
    value.building_power_rules = PowerRules(value.raw_tables['building_data'], data_hash=identity)
    return value


def run(value, state, seconds, *, pool=hire.ContactPool(0, F(0)), enabled=True, queues=None, stations=None, labor=None):
    queues, stations = {} if queues is None else queues, {} if stations is None else stations
    return clock.advance(value, state, queues, stations, seconds, QUALIFICATIONS,
        enabled={slot: True for slot in queues}, trading_enabled={slot: True for slot in stations}, labor=labor,
        hire_pools={'office': pool}, hire_enabled={'office': enabled})


def office_frame(ap=1000):
    return frame({'office': room('HIRE')}, ['office', '', ''], balances=(ap, 1000, 1000))


def test_full_contact_storage_stops_both_work_and_ap_at_the_exact_fraction():
    value, state = source(), office_frame()
    frozen = copy.deepcopy(state)
    result = run(value, state, 1000)
    assert result.hire_pools == {'office': hire.ContactPool(2, F(0))}
    assert result.contacts_completed == {'office': 2}
    assert result.frame['workers']['1']['ap'] == 1000 - F(200, 13)
    assert result.boundaries[0].duration == F(200, 13) and result.boundaries[0].stopped_rooms == ('office',)
    assert result.frame['rooms']['office']['status'] == 'STOPPED' and result.rates['1'] == 0
    assert result.hire_rates == {'office': 0} and result.policy == clock.HIRE_POLICY and state == frozen


def test_fatigue_removes_skill_and_worker_bonus_before_finishing_the_last_contact():
    result = run(source(), office_frame(ap=10), 30)
    assert result.boundaries[0].duration == 10 and result.boundaries[0].became_tired == ('1',)
    assert result.boundaries[1].duration == 7 and result.boundaries[1].stopped_rooms == ('office',)
    assert result.hire_pools['office'] == hire.ContactPool(2, F(0)) and result.frame['workers']['1']['ap'] == 0


def test_initial_full_pool_spends_no_ap_and_never_banks_idle_time():
    value = source()
    result = run(value, office_frame(), 10000, pool=hire.ContactPool(2, F(0)))
    assert result.frame['workers']['1']['ap'] == 1000 and result.contacts_completed == {}
    assert result.hire_pools['office'] == hire.ContactPool(2, F(0)) and result.hire_rates['office'] == 0
    after_use = run(value, result.frame, 1, pool=hire.ContactPool(1, F(0)))
    assert after_use.hire_pools['office'] == hire.ContactPool(1, F(13))
    assert after_use.frame['workers']['1']['ap'] == 999


@pytest.mark.parametrize('case', ['empty', 'disabled', 'uninitialized'])
def test_missing_staff_disabled_or_uninitialized_office_preserves_its_source(case):
    value, state = source(), office_frame()
    pool = None if case == 'uninitialized' else hire.ContactPool(0, F(1, 3))
    if case == 'empty':
        state['workers']['1']['slot_id'], state['workers']['1']['index'] = '', -1
    result = run(value, state, 1000, pool=pool, enabled=case != 'disabled')
    assert result.hire_pools == {'office': pool} and result.contacts_completed == {}
    assert result.hire_rates == {'office': 0} and result.frame['rooms']['office']['status'] == 'STOPPED'
    assert result.frame['workers']['1']['ap'] == 1000


def test_partitioned_forecasts_keep_exact_pool_and_ap_without_mutating_inputs():
    value, state, pool = source(), office_frame(), hire.ContactPool(0, F(1, 3))
    frozen = copy.deepcopy((state, pool))
    whole = run(value, state, 100, pool=pool)
    first = run(value, state, 7, pool=pool)
    second = run(value, first.frame, 93, pool=first.hire_pools['office'])
    assert whole.frame == second.frame and whole.hire_pools == second.hire_pools
    assert whole.contacts_completed['office'] == first.contacts_completed['office'] + second.contacts_completed['office']
    assert (state, pool) == frozen


def test_old_clock_still_rejects_the_unbound_hire_skill():
    with pytest.raises(DomainError) as error:
        clock.advance(source(), office_frame(), {}, {}, 1, QUALIFICATIONS, enabled={}, trading_enabled={})
    assert error.value.code == 'BUILDING_SKILL_CONSUMER_UNAVAILABLE'


@pytest.mark.parametrize('case', ['missing-source', 'wrong-version', 'missing-pool', 'extra-pool', 'non-bool', 'missing-flags'])
def test_hire_consumer_cannot_enter_with_unbound_inputs(case):
    value, pools, flags = source(), {'office': hire.ContactPool(0, F(0))}, {'office': True}
    if case == 'missing-source':
        value.building_hire_rules = None
    elif case == 'wrong-version':
        value.building_hire_rules = HireRules(value.raw_tables['building_data'], data_hash='another-source')
    elif case == 'missing-pool':
        pools.clear()
    elif case == 'extra-pool':
        pools['phantom'] = hire.ContactPool(0, F(0))
    elif case == 'non-bool':
        flags['office'] = 1
    else:
        flags = None
    with pytest.raises(DomainError):
        clock.advance(value, office_frame(), {}, {}, 1, QUALIFICATIONS, enabled={}, trading_enabled={},
                      hire_pools=pools, hire_enabled=flags)


def test_zero_hire_speed_resumes_only_after_the_tired_boundary_removes_the_signed_skill():
    value = source([[('HIRE', '进驻人力办公室时，人脉资源的联络速度-110%', [])], [], []])
    result = run(value, office_frame(ap=10), 11)
    assert result.hire_pools['office'] == hire.ContactPool(0, F(10))
    assert result.boundaries[0].duration == 10 and result.hire_rates['office'] == 10


def test_negative_hire_speed_and_other_missing_consumers_still_reject_the_whole_forecast():
    value = source([[('HIRE', '进驻人力办公室时，人脉资源的联络速度-200%', [])], [], []])
    state = office_frame()
    frozen = copy.deepcopy(state)
    with pytest.raises(DomainError) as error:
        run(value, state, 10)
    assert error.value.code == 'BUILDING_HIRE_RATE_UNVERIFIED' and state == frozen
    value = source([[('HIRE', '进驻人力办公室时，人脉资源的联络速度+20%', [])],
                    [('MEETING', '进驻会客室时，线索搜集速度提升20%', [])], []])
    state = frame({'office': room('HIRE'), 'meeting': room('MEETING')}, ['office', 'meeting', ''])
    with pytest.raises(DomainError) as error:
        run(value, state, 10)
    assert error.value.code == 'BUILDING_SKILL_CONSUMER_UNAVAILABLE'


def test_office_full_event_shares_time_with_manufacturing_and_always_running_power():
    value = source()
    state = frame({'office': room('HIRE'), 'factory': room('MANUFACTURE'), 'power': room('POWER')},
                  ['office', 'factory', 'power'], balances=(1000, 1000, 1000))
    queue = factory.create(value.building_manufacture_catalog, 'made-gold', 10).queue
    result = run(value, state, 20, queues={'factory': queue}, labor=power.Battery(0, F(0), 100))
    assert result.queues['factory'].progress == F(101, 5) and result.queues['factory'].output == 0
    assert result.labor.battery == power.Battery(2, F(1), 100)
    assert result.frame['workers']['1']['ap'] == 1000 - F(200, 13)
    assert result.frame['workers']['2']['ap'] == 980 and result.frame['workers']['3']['ap'] == 980
    assert result.policy == clock.HIRE_POWER_POLICY


def test_office_contact_boundaries_do_not_change_the_independent_trade_choice_stream():
    value = source()
    state = frame({'office': room('HIRE'), 'trade': room('TRADING')}, ['office', 'trade', ''])
    trading = station(value.building_trading_catalog)
    combined = run(value, state, 500, stations={'trade': trading})
    reference = copy.deepcopy(state)
    reference['workers']['1']['slot_id'], reference['workers']['1']['index'] = '', -1
    reference['rooms']['office']['status'] = 'STOPPED'
    independent = clock.advance(value, reference, {}, {'trade': trading}, 500, QUALIFICATIONS,
                                enabled={}, trading_enabled={'trade': True})
    assert combined.trading == independent.trading and combined.orders_completed == independent.orders_completed


def test_flags_without_a_contact_pool_and_positive_work_ap_are_still_explicit_rejections():
    with pytest.raises(DomainError) as error:
        clock.advance(source(), office_frame(), {}, {}, 0, QUALIFICATIONS, enabled={}, trading_enabled={},
                      hire_enabled={'office': True})
    assert error.value.code == 'BUILDING_HIRE_INPUT'
    value = source([[('HIRE', '进驻人力办公室时，人脉资源的联络速度+20%，心情每小时消耗-2', [])], [], []])
    with pytest.raises(DomainError) as error:
        run(value, office_frame(), 1)
    assert error.value.code == 'BUILDING_SKILL_POSITIVE_WORK_AP_UNVERIFIED'


def test_first_contact_deadline_is_distinct_from_the_full_pool_stop():
    result = run(source(), office_frame(), 100)
    assert result.contact_deadlines == {'office': F(100, 13)}
    assert result.boundaries[0].duration == F(200, 13)


def test_first_contact_deadline_accounts_for_a_prior_fatigue_speed_change():
    result = run(source(), office_frame(ap=1), 100)
    assert result.contact_deadlines == {'office': F(97, 10)}
    assert result.boundaries[0].duration == 1
