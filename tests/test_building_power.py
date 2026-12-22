"""Charging phase and shared fatigue boundaries have independent closed forms."""
import copy
from fractions import Fraction as F
from types import SimpleNamespace

import pytest
from natural_building_fixture import tables
from test_building_skill_effects import QUALIFICATIONS, data, frame, room
from test_building_skill_simulation import edit

from terralocal.server.domain import building_manufacture_math as factory
from terralocal.server.domain import building_power_math as charging
from terralocal.server.domain import building_skill_simulation as clock
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.building_power import PowerRules, catalog, validate_table
from terralocal.server.gamedata.repository import validate_tables


def source(assignments=None):
    def power_input(values):
        edit(values)
        values['building_data']['powerData'] = {'basicSpeedBuff': 0.05, 'phases': None}
        values['building_data']['laborRecoverTime'] = 10
        values['building_data']['rooms']['POWER']['maxCount'] = 3  # Explicit three-station authored case.

    value = data([[], [], []] if assignments is None else assignments, edit=power_input)
    value.building_power_rules = PowerRules(value.raw_tables['building_data'], data_hash=value.building_morale_rules.data_hash)
    return value


def run(value, state, seconds, battery, queues=None):
    queues = {} if queues is None else queues
    return clock.advance(value, state, queues, {}, seconds, QUALIFICATIONS,
        enabled={slot: True for slot in queues}, trading_enabled={}, labor=battery)


def power_case(ap=1000):
    value = source([[('POWER', '进驻发电站时，无人机充能速度+20%', [])], [], []])
    state = frame({'power': room('POWER')}, ['power', '', ''], balances=(ap, 1000, 1000))
    return value, state


def test_three_power_stations_add_workers_and_skills_to_one_global_base():
    value = source([[('POWER', '进驻发电站时，无人机充能速度+20%', [])],
                    [('POWER', '进驻发电站时，无人机充能速度+30%', [])], []])
    state = frame({slot: room('POWER') for slot in ('p1', 'p2', 'p3')}, ['p1', 'p2', 'p3'])
    result = run(value, state, 20, charging.Battery(0, F(0), 100))
    assert result.labor.battery == charging.Battery(3, F(3), 100)
    assert result.labor.speed == F(33, 20) and result.policy == clock.POWER_POLICY


def test_fatigue_removes_skill_and_worker_bonus_only_after_the_exact_boundary():
    value, state = power_case(10)
    result = run(value, state, 20, charging.Battery(0, F(0), 10))
    assert result.labor.battery == charging.Battery(2, F(5, 2), 10)
    assert result.labor.speed == 1 and result.frame['workers']['1']['ap'] == 0
    assert result.boundaries[0].duration == 10 and result.boundaries[0].became_tired == ('1',)


def test_full_storage_discards_whole_drones_keeps_fraction_and_does_not_stop_work():
    value, state = power_case()
    result = run(value, state, 1, charging.Battery(1, F(9), 1))
    assert result.labor.battery == charging.Battery(1, F(1, 4), 1)
    assert (result.labor.generated, result.labor.stored, result.labor.overflow) == (1, 0, 1)
    assert result.frame['rooms']['power']['status'] == 'WORKING'
    assert result.frame['workers']['1']['ap'] == 999


def test_charge_after_debit_continues_the_existing_fraction_without_banking_overflow():
    value = source()
    first = charging.advance(value.building_power_rules, charging.Battery(2, F(9), 2), 26, 1)
    assert first.battery == charging.Battery(2, F(5), 2) and first.overflow == 3
    after_debit = charging.Battery(1, first.battery.progress, 2)
    second = charging.advance(value.building_power_rules, after_debit, 5, 1)
    assert second.battery == charging.Battery(2, F(0), 2) and second.generated == 1


def test_partitioned_joint_forecasts_keep_exact_ap_and_charge_phase():
    value, state = power_case(10)
    initial = charging.Battery(0, F(1, 3), 10)
    frozen = copy.deepcopy(state)
    whole = run(value, state, 37, initial)
    first = run(value, state, 7, initial)
    second = run(value, first.frame, 30, first.labor.battery)
    assert whole.frame == second.frame and whole.labor.battery == second.labor.battery
    assert whole.labor.generated == first.labor.generated + second.labor.generated
    assert state == frozen and initial.progress == F(1, 3)


def test_manufacture_progress_and_power_use_the_same_duration():
    value = source([[('POWER', '进驻发电站时，无人机充能速度+20%', [])],
                    [('MANUFACTURE', '进驻制造站时，生产力+20%', ['F_GOLD'])], []])
    state = frame({'power': room('POWER'), 'factory': room('MANUFACTURE')}, ['power', 'factory', ''])
    queue = factory.create(value.building_manufacture_catalog, 'made-gold', 10).queue
    result = run(value, state, 100, charging.Battery(0, F(0), 100), {'factory': queue})
    assert result.queues['factory'].output == 1 and result.queues['factory'].progress == 21
    assert result.labor.battery == charging.Battery(12, F(5), 100)


def test_stopped_power_room_has_no_worker_or_skill_charging_bonus():
    value, state = power_case()
    state['rooms']['power']['status'] = 'STOPPED'
    result = run(value, state, 20, charging.Battery(0, F(0), 10))
    assert result.labor.battery == charging.Battery(2, F(0), 10) and result.labor.speed == 1
    assert result.frame['workers']['1']['ap'] == 1000


def test_empty_power_stations_do_not_multiply_the_base_charge_rate():
    value = source()
    state = frame({slot: room('POWER') for slot in ('p1', 'p2', 'p3')}, ['', '', ''])
    result = run(value, state, 20, charging.Battery(0, F(0), 10))
    assert result.labor.battery == charging.Battery(2, F(0), 10)


def test_zero_duration_forecast_reports_rate_without_mutation_or_generated_units():
    value, state = power_case()
    result = run(value, state, 0, charging.Battery(1, F(3, 7), 10))
    assert result.labor.battery == charging.Battery(1, F(3, 7), 10)
    assert result.labor.speed == F(5, 4) and result.labor.generated == 0


@pytest.mark.parametrize('kind,description', [
    ('HIRE', '进驻人力办公室时，人脉资源的联络速度+20%'),
    ('MEETING', '进驻会客室时，线索搜集速度+20%'),
])
def test_a_power_consumer_does_not_silently_enable_other_room_jobs(kind, description):
    value = source([[(kind, description, [])], [], []])
    state = frame({'job': room(kind)}, ['job', '', ''])
    with pytest.raises(DomainError) as rejected:
        run(value, state, 20, charging.Battery(0, F(0), 10))
    assert rejected.value.code == 'BUILDING_SKILL_CONSUMER_UNAVAILABLE'


def test_zero_charging_still_consumes_ap_then_uses_the_post_fatigue_rate():
    value = source([[('POWER', '进驻发电站时，无人机充能速度-105%', [])], [], []])
    state = frame({'power': room('POWER')}, ['power', '', ''], balances=(10, 1000, 1000))
    result = run(value, state, 20, charging.Battery(0, F(0), 10))
    assert result.labor.battery == charging.Battery(1, F(0), 10)
    assert result.labor.speed == 1 and result.frame['workers']['1']['ap'] == 0


def test_negative_charging_is_rejected_without_consuming_a_phase():
    value = source([[('POWER', '进驻发电站时，无人机充能速度-200%', [])], [], []])
    state = frame({'power': room('POWER')}, ['power', '', ''])
    before = copy.deepcopy(state)
    with pytest.raises(DomainError) as rejected:
        run(value, state, 20, charging.Battery(0, F(3, 7), 10))
    assert rejected.value.code == 'BUILDING_POWER_RATE_UNVERIFIED' and state == before


def test_legacy_clock_still_rejects_power_without_a_bound_consumer():
    value, state = power_case()
    with pytest.raises(DomainError, match='尚缺对应结算来源'):
        clock.advance(value, state, {}, {}, 20, QUALIFICATIONS, enabled={}, trading_enabled={})


@pytest.mark.parametrize('case', ['missing', 'mismatch', 'capacity'])
def test_power_consumer_requires_matched_rules_and_stationing_capacity(case):
    value, state = power_case()
    if case == 'missing':
        value.building_power_rules = None
    elif case == 'mismatch':
        value.building_power_rules.data_hash = 'other-source'
    else:
        value.building_power_rules.capacities = (2,) * len(value.building_power_rules.capacities)
    with pytest.raises(DomainError) as rejected:
        run(value, state, 20, charging.Battery(0, F(0), 10))
    assert rejected.value.code == 'BUILDING_POWER_SOURCE'


@pytest.mark.parametrize('case', ['boolean-speed', 'missing-cycle', 'zero-cycle', 'unknown-phase', 'boolean-capacity'])
def test_declared_power_inputs_never_default_invalid_data(case):
    value = source()
    table = copy.deepcopy(value.raw_tables['building_data'])
    if case == 'boolean-speed':
        table['powerData']['basicSpeedBuff'] = True
    elif case == 'missing-cycle':
        del table['laborRecoverTime']
    elif case == 'zero-cycle':
        table['laborRecoverTime'] = 0
    elif case == 'unknown-phase':
        table['powerData']['phases'] = []
    else:
        table['rooms']['POWER']['phases'][0]['maxStationedNum'] = True
    with pytest.raises(ValueError):
        validate_table(table)


def test_unrelated_minimal_data_does_not_imply_the_power_capability():
    assert validate_table({}) is None
    assert catalog(SimpleNamespace(construction_catalog=None)) is None


def test_gamedata_admission_rejects_a_declared_unknown_power_phase():
    values = tables()  # Full admission fixture retains its matching room unlock ladders.
    values['building_data']['powerData'] = {'basicSpeedBuff': 0.05, 'phases': None}
    validate_tables(values)
    values['building_data']['powerData']['phases'] = []
    with pytest.raises(ValueError):
        validate_tables(values)


def test_fractional_phase_is_retained_at_zero_capacity():
    value = source()
    result = charging.advance(value.building_power_rules, charging.Battery(0, F(0), 0), 25, 1)
    assert result.battery == charging.Battery(0, F(5), 0)
    assert result.generated == result.overflow == 2 and result.stored == 0
