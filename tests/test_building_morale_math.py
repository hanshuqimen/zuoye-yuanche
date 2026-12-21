"""Base-rate physics, exact accumulation and fatigue transitions, without save initialization."""
import copy
from fractions import Fraction
from types import SimpleNamespace

import pytest
from test_building_construction import accepted_authored_snapshot
from test_building_staff import tables as staff_tables
from test_social_shop import rows

from terralocal.server.domain.building_morale_math import advance, base_rates, wire_rate_compat
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.building_morale import MoraleRules, catalog
from terralocal.server.gamedata.building_staff import StaffCatalog
from terralocal.server.services.runtime import Runtime


def tables():
    values = staff_tables()
    table = values['building_data']
    table['manpowerDisplayFactor'] = 36000  # Authored ten AP units/second, not official units.
    table['rooms']['CONTROL']['phases'][0]['maxStationedNum'] = 3
    for phase in table['rooms']['DORMITORY']['phases']:
        phase['maxStationedNum'] = 3
    return values


def rules(values=None, identity='authored-morale'):
    values = values or tables()
    staff = StaffCatalog(values['building_data'], values['character_table'], data_hash=identity)
    return MoraleRules(values['building_data'], staff)


def room(kind, level=1, status='WORKING', comfort=0):
    return {'kind': kind, 'level': level, 'status': status, 'comfort': comfort}


def worker(slot='', index=-1, ap=1000, char='char_synthetic'):
    return {'char_id': char, 'slot_id': slot, 'index': index, 'ap': ap}


def test_unassigned_stopped_instant_and_trainee_have_no_base_drain():
    frame = {'rooms': {'p': room('POWER', status='STOPPED'), 'w': room('WORKSHOP', status='INSTANT'),
                      't': room('TRAINING', status='TRAINEE')},
             'workers': {'1': worker(), '2': worker('p', 0), '3': worker('w', 0), '4': worker('t', 1)}}
    source = rules()
    assert set(base_rates(source, frame).values()) == {0}
    forecast = advance(source, frame, 800000)
    assert all(value['ap'] == 1000 for value in forecast.frame['workers'].values())
    assert not forecast.skill_effects_included


def test_control_reduction_is_applied_once_and_working_team_uses_data_count():
    frame = {'rooms': {'c': room('CONTROL'), 'm': room('MANUFACTURE', 3), 'p': room('POWER')},
             'workers': {str(i + 1): worker('c', i) for i in range(3)}}
    frame['workers'].update({str(i + 4): worker('m', i) for i in range(3)})
    frame['workers']['7'] = worker('p', 0)
    rates = base_rates(rules(), frame)
    assert [rates[str(i)] for i in range(1, 4)] == [-4] * 3
    assert [rates[str(i)] for i in range(4, 7)] == [-1] * 3
    assert rates['7'] == -4


def test_stopped_control_and_tired_control_do_not_reduce_other_work_cost():
    source = rules()
    frame = {'rooms': {'c': room('CONTROL'), 'p': room('POWER')},
             'workers': {'1': worker('c', 0, 7), '2': worker('p', 0)}}
    assert base_rates(source, frame)['2'] == -10
    frame['workers']['1']['ap'] = 8
    assert base_rates(source, frame)['2'] == -8
    frame['rooms']['c']['status'] = 'STOPPED'
    assert base_rates(source, frame) == {'1': 0, '2': -10}


def test_control_fatigue_changes_the_rate_inside_one_offline_interval():
    source = rules()
    frame = {'rooms': {'c': room('CONTROL'), 'p': room('POWER')},
             'workers': {'1': worker('c', 0, 15), '2': worker('p', 0, 100)}}
    result = advance(source, frame, 5)
    assert result.frame['workers']['1']['ap'] == 0
    assert result.frame['workers']['2']['ap'] == 52  # 100 - 8*1 - 10*4.
    assert [s['duration'] for s in result.segments] == [1, 4]
    assert result.segments[0]['became_tired'] == ['1']


def test_team_fatigue_recomputes_the_same_room_bonus_at_fractional_time():
    source = rules()
    frame = {'rooms': {'m': room('MANUFACTURE', 3)}, 'workers': {
        '1': worker('m', 0, 8), '2': worker('m', 1, 100), '3': worker('m', 2, 100)}}
    result = advance(source, frame, 1)
    assert result.segments[0]['duration'] == Fraction(1, 7)
    assert result.frame['workers']['1']['ap'] == 0
    assert result.frame['workers']['2']['ap'] == result.frame['workers']['3']['ap'] == Fraction(639, 7)
    assert result.rates == {'1': -9, '2': -9, '3': -9}


def test_dorm_recovery_preserves_fractional_units_and_applies_each_character_cap():
    source = rules()
    frame = {'rooms': {'d': room('DORMITORY', status='REST', comfort=42)},
             'workers': {'1': worker('d', 0, 0), '2': worker('d', 1, 43199, 'char_other')}}
    result = advance(source, frame, 3)
    assert result.frame['workers']['1']['ap'] == Fraction(423, 11)
    assert result.frame['workers']['2']['ap'] == 43200
    assert result.rates['1'] == Fraction(141, 11)


@pytest.mark.parametrize('parts', [[1, 2, 3, 5], [2, 9], [11]])
def test_different_observation_frequencies_produce_identical_exact_balances(parts):
    source = rules()
    frame = {'rooms': {'c': room('CONTROL'), 'p': room('POWER'),
        'd': room('DORMITORY', status='REST', comfort=42)},
        'workers': {'1': worker('c', 0, 15), '2': worker('p', 0, 100), '3': worker('d', 0, 0)}}
    expected = advance(source, frame, sum(parts))
    observed = copy.deepcopy(frame)
    for elapsed in parts:
        observed = advance(source, observed, elapsed).frame
    assert observed == expected.frame


def test_long_time_jump_saturates_balances_and_has_a_finite_number_of_fatigue_boundaries():
    source = rules()
    frame = {'rooms': {'c': room('CONTROL'), 'p': room('POWER'), 'd': room('DORMITORY', status='REST', comfort=42)},
        'workers': {'1': worker('c', 0), '2': worker('p', 0), '3': worker('d', 0, 0)}}
    result = advance(source, frame, 2000000000)
    assert [result.frame['workers'][key]['ap'] for key in ('1', '2', '3')] == [0, 0, 86400]
    assert len(result.segments) <= len(frame['workers']) + 1


def test_zero_time_and_returned_mutation_do_not_change_inputs_or_rule_definitions():
    source = rules()
    frame = {'rooms': {'d': room('DORMITORY', status='REST', comfort=42)}, 'workers': {'1': worker('d', 0, 10)}}
    saved = copy.deepcopy(frame)
    result = advance(source, frame, 0)
    assert result.frame == frame and result.segments == () and frame == saved
    result.frame['workers']['1']['ap'] = 0
    result.frame['rooms']['d']['comfort'] = 0
    assert frame == saved and source.comfort_limits == [50, 100]


@pytest.mark.parametrize(('rate', 'expected'), [(Fraction(1, 2), 1), (Fraction(3, 2), 2),
    (Fraction(-1, 2), 0), (Fraction(-3, 2), -1), (Fraction(-99, 5), -20)])
def test_public_reference_integer_rate_presentation_has_explicit_tie_semantics(rate, expected):
    assert wire_rate_compat(rate) == expected


@pytest.mark.parametrize('case', ['missing_ap', 'float_ap', 'bool_ap', 'over_cap', 'unknown_char', 'missing_status',
    'unknown_status', 'bad_comfort', 'duplicate_position', 'bad_level', 'leading_zero_id', 'overflow_id',
    'missing_room', 'idle_index', 'instructor', 'unknown_room', 'too_many_rooms'])
def test_unknown_state_and_missing_balances_are_rejected_instead_of_invented(case):
    frame = {'rooms': {'d': room('DORMITORY', status='REST', comfort=42)}, 'workers': {'1': worker('d', 0, 10)}}
    expected = 409
    if case == 'missing_ap':
        del frame['workers']['1']['ap']
    elif case == 'float_ap':
        frame['workers']['1']['ap'] = 10.0
    elif case == 'bool_ap':
        frame['workers']['1']['ap'] = True
    elif case == 'over_cap':
        frame['workers']['1']['ap'] = 100000
    elif case == 'unknown_char':
        frame['workers']['1']['char_id'] = 'absent'
        expected = 501
    elif case == 'missing_status':
        del frame['rooms']['d']['status']
    elif case == 'unknown_status':
        frame['rooms']['d']['status'] = 'unknown'
    elif case == 'bad_comfort':
        frame['rooms']['d']['comfort'] = 51
    elif case == 'duplicate_position':
        frame['workers']['2'] = worker('d', 0, 10)
    elif case == 'bad_level':
        frame['rooms']['d']['level'] = True
    elif case == 'leading_zero_id':
        frame['workers']['01'] = frame['workers'].pop('1')
    elif case == 'overflow_id':
        frame['workers'][str(2 ** 80)] = frame['workers'].pop('1')
    elif case == 'missing_room':
        frame['workers']['1']['slot_id'] = 'absent'
    elif case == 'idle_index':
        frame['workers']['1']['slot_id'] = ''
    elif case == 'instructor':
        frame['rooms']['d'] = room('TRAINING', status='TRAINEE')
        expected = 501
    elif case == 'unknown_room':
        frame['rooms']['d']['kind'] = 'PRIVATE'
        expected = 501
    else:
        frame['rooms']['d2'] = frame['rooms']['d3'] = copy.deepcopy(frame['rooms']['d'])
    with pytest.raises(DomainError) as error:
        advance(rules(), frame, 1)
    assert error.value.status == expected


@pytest.mark.parametrize('duration', [True, -1, 1.5])
def test_invalid_time_does_not_enter_the_forecast(duration):
    with pytest.raises(DomainError):
        advance(rules(), {'rooms': {}, 'workers': {}}, duration)


def test_unmatched_custom_positive_work_regime_is_explicitly_unverified():
    values = tables()
    values['building_data']['controlData']['basicCostBuff'] = -100
    frame = {'rooms': {'c': room('CONTROL')}, 'workers': {'1': worker('c', 0)}}
    with pytest.raises(DomainError) as error:
        advance(rules(values), frame, 1)
    assert error.value.status == 501


def test_catalog_identity_binds_parameters_but_does_not_initialize_any_balances():
    values = tables()
    first = rules(values)
    values['building_data']['dormData']['phases'][0]['manpowerRecover'] += 1
    second = rules(values)
    assert first.hash != second.hash and first.dorm_recovery == [9, 17]
    assert catalog(None) is None and catalog(SimpleNamespace(building_staff_catalog=None)) is None


def test_gamedata_exposes_rules_without_creating_morale_rows_or_changing_saves(tmp_path):
    settings, accepted = accepted_authored_snapshot(tmp_path, tables())
    runtime = Runtime(settings, accepted_snapshot=accepted)
    try:
        before = rows(runtime)
        assert runtime.data.building_morale_rules.data_hash == runtime.data.manifest['hash']
        assert runtime.data.building_morale_rules is runtime.data.building_morale_rules
        assert rows(runtime) == before
    finally:
        runtime.database.close()
