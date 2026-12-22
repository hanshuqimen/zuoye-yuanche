"""Authored fixed-skill semantics and exact composition; no official fixtures."""
import copy
from fractions import Fraction
from types import SimpleNamespace

import pytest
from natural_building_fixture import tables

from terralocal.server.domain.building_skill_effects import compose
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.building_manufacture import ManufactureCatalog
from terralocal.server.gamedata.building_morale import MoraleRules
from terralocal.server.gamedata.building_skill_effects import SkillEffectCatalog, compile_buff
from terralocal.server.gamedata.building_staff import StaffCatalog
from terralocal.server.gamedata.building_trading import TradingCatalog

CHARS = ('char_synthetic', 'char_other', 'char_staff_third')


def buff(kind, description, targets=(), *, ident='authored-skill'):
    return {'buffId': ident, 'buffName': 'Authored fixed skill', 'roomType': kind, 'buffCategory': 'OUTPUT',
        'description': description, 'efficiency': 0, 'targets': list(targets)}


def data(assignments, *, edit=None):
    values = tables()
    building = values['building_data']
    building['rooms']['CONTROL']['phases'][2]['maxStationedNum'] = 3  # Explicit multi-provider authored room.
    building['buffs'] = {'authored-unused': buff('POWER', 'Explicit authored unsupported rule', ident='authored-unused')}
    for character in building['chars'].values():
        character['buffChar'] = []
    for ident, (char, skills) in enumerate(zip(CHARS, assignments, strict=True)):
        for number, (kind, description, targets) in enumerate(skills):
            key = f'authored-{ident}-{number}'
            building['buffs'][key] = buff(kind, description, targets, ident=key)
            building['chars'][char]['buffChar'].append({'buffData': [
                {'buffId': key, 'cond': {'phase': 0, 'level': 1}}]})
    if edit is not None:
        edit(values)
    staff = StaffCatalog(building, values['character_table'], data_hash='authored-fixed-effects')
    return SimpleNamespace(raw_tables=values, building_staff_catalog=staff, building_morale_rules=MoraleRules(building, staff),
        building_skill_effects_catalog=SkillEffectCatalog(staff),
        building_manufacture_catalog=ManufactureCatalog(building, values['item_table']['items'],
            values['stage_table']['stages'], data_hash='authored-fixed-effects'),
        building_trading_catalog=TradingCatalog(building, values['item_table']['items'], data_hash='authored-fixed-effects'))


def room(kind, *, level=1, status='WORKING'):
    return {'kind': kind, 'level': level, 'status': status, 'comfort': 0}


def frame(rooms, slots, *, balances=(10000, 10000, 10000)):
    counts = {}
    workers = {}
    for number, (char, slot, ap) in enumerate(zip(CHARS, slots, balances, strict=True), 1):
        index = counts.get(slot, 0) if slot else -1
        counts[slot] = index + 1
        workers[str(number)] = {'char_id': char, 'slot_id': slot, 'index': index, 'ap': ap}
    return {'rooms': rooms, 'workers': workers}


QUALIFICATIONS = {str(i): {'phase': 0, 'level': 1} for i in range(1, 4)}


@pytest.mark.parametrize(('kind', 'description', 'targets', 'expected'), [
    ('MANUFACTURE', '进驻制造站时，生产力+20%', ['F_GOLD'], [('manufacture_speed', Fraction(1, 5))]),
    ('MANUFACTURE', '进驻制造站时，贵金属类配方的生产力+30%', ['F_GOLD'], [('manufacture_speed', Fraction(3, 10))]),
    ('MANUFACTURE', '进驻制造站时，生产力-5%，仓库容量上限+16，心情每小时消耗-0.15', ['F_GOLD'],
        [('manufacture_speed', Fraction(-1, 20)), ('manufacture_capacity', 16), ('self_ap_cost', Fraction(-3, 20))]),
    ('MANUFACTURE', '进驻制造站时，生产力+25%，仓库容量上限-12，心情每小时消耗+0.25', ['F_EXP'],
        [('manufacture_speed', Fraction(1, 4)), ('manufacture_capacity', -12), ('self_ap_cost', Fraction(1, 4))]),
    ('TRADING', '进驻贸易站时，订单获取效率+10%，且订单上限+2', [], [('trading_speed', Fraction(1, 10)), ('trading_limit', 2)]),
    ('POWER', '进驻发电站时，无人机充能速度+20%', [], [('drone_speed', Fraction(1, 5))]),
    ('HIRE', '进驻人力办公室时，人脉资源的联络速度+30%，心情每小时消耗-0.25', [],
        [('hire_speed', Fraction(3, 10)), ('self_ap_cost', Fraction(-1, 4))]),
    ('MEETING', '进驻会客室时，线索搜集速度提升10%', [], [('meeting_speed', Fraction(1, 10))]),
    ('DORMITORY', '进驻宿舍时，自身心情每小时恢复-0.1，该宿舍内所有干员的心情每小时恢复+0.2（同种效果取最高）', [],
        [('self_ap_recovery', Fraction(-1, 10)), ('dorm_all_recovery', Fraction(1, 5))]),
    ('CONTROL', '进驻控制中枢时，所有贸易站订单效率+7%（同种效果取最高）', [], [('global_trading_speed', Fraction(7, 100))]),
    ('CONTROL', '进驻控制中枢时，控制中枢内所有干员的心情每小时恢复+0.05', [], [('control_room_recovery', Fraction(1, 20))]),
])
def test_complete_fixed_statements_compile_all_signed_effects(kind, description, targets, expected):
    effects = compile_buff(buff(kind, description, targets))
    assert effects is not None and [(effect.metric, effect.amount) for effect in effects] == expected


@pytest.mark.parametrize('description', [
    '进驻制造站时，生产力+20%，每小时额外+1%',
    '进驻制造站时，生产力+20%，但其他干员生产力归零',
    '进驻制造站时，如果满足未知条件，生产力+20%',
    '进驻制造站时，生产力+20%（未来条件）',
    '进驻制造站时，生产力+20%，仓库容量上限+1.5',
    '进驻制造站时，生产力+20% trailing text',
    '进驻制造站时，生产力+20%<broken',
])
def test_unknown_tail_or_condition_never_becomes_a_partial_success(description):
    assert compile_buff(buff('MANUFACTURE', description, ['F_GOLD'])) is None


def test_formula_label_must_match_declared_targets_and_markup_does_not_supply_values():
    assert compile_buff(buff('MANUFACTURE', '进驻制造站时，贵金属类配方的生产力+30%', ['F_EXP'])) is None
    assert compile_buff(buff('MANUFACTURE', '进驻制造站时，生产力+20%', [])) is None
    marked = buff('MANUFACTURE', '进驻制造站时，生产力<@cc.vup>+25%</>', ['F_GOLD'])
    assert compile_buff(marked)[0].amount == Fraction(1, 4)


def test_production_speed_sums_but_recipe_filter_capacity_and_personal_cost_are_independent():
    source = data([[('MANUFACTURE', '进驻制造站时，生产力+20%，仓库容量上限+8，心情每小时消耗-0.25', ['F_GOLD'])],
        [('MANUFACTURE', '进驻制造站时，作战记录类配方的生产力+30%', ['F_EXP'])], []])
    state = frame({'factory': room('MANUFACTURE', level=2)}, ['factory', 'factory', ''])
    frozen = copy.deepcopy(state)
    result = compose(source, state, QUALIFICATIONS, {'factory': 'made-gold'})
    assert result.rooms['factory'].manufacture_speed == Fraction(1, 5)
    assert result.rooms['factory'].manufacture_capacity == 8
    assert result.ap_rate_delta == {'1': Fraction(5, 2), '2': 0, '3': 0}
    assert state == frozen


def test_two_ordinary_output_bonuses_are_added_not_multiplied():
    source = data([[('MANUFACTURE', '进驻制造站时，生产力+20%', ['F_GOLD'])],
        [('MANUFACTURE', '进驻制造站时，生产力+30%', ['F_GOLD'])], []])
    state = frame({'factory': room('MANUFACTURE', level=2)}, ['factory', 'factory', ''])
    result = compose(source, state, QUALIFICATIONS, {'factory': 'made-gold'})
    assert result.rooms['factory'].manufacture_speed == Fraction(1, 2)


def test_dorm_all_uses_highest_and_personal_recovery_remains_separate_at_zero_ap():
    source = data([[('DORMITORY', '进驻宿舍时，该宿舍内所有干员的心情每小时恢复+0.15（同种效果取最高）', [])],
        [('DORMITORY', '进驻宿舍时，自身心情每小时恢复-0.1，该宿舍内所有干员的心情每小时恢复+0.2（同种效果取最高）', [])], []])
    state = frame({'dorm': room('DORMITORY', status='REST')}, ['dorm', 'dorm', 'dorm'], balances=(0, 1000, 1000))
    result = compose(source, state, QUALIFICATIONS)
    assert result.dorm_all_recovery == {'dorm': Fraction(1, 5)}
    assert result.ap_rate_delta == {'1': 2, '2': 1, '3': 2}


def test_tired_working_provider_stops_bonus_at_the_exact_data_threshold():
    source = data([[('TRADING', '进驻贸易站时，订单获取效率+20%，且订单上限+2', [])], [], []])
    threshold = source.building_morale_rules.tired_threshold
    state = frame({'trade': room('TRADING')}, ['trade', '', ''], balances=(threshold, 1000, 1000))
    result = compose(source, state, QUALIFICATIONS)
    assert result.rooms['trade'].trading_speed == 0 and result.rooms['trade'].trading_limit == 0
    state['workers']['1']['ap'] = threshold + 1
    assert compose(source, state, QUALIFICATIONS).rooms['trade'].trading_speed == Fraction(1, 5)


def test_global_control_uses_highest_and_adds_to_the_local_room_bonus():
    source = data([[('CONTROL', '进驻控制中枢时，所有贸易站订单效率+7%（同种效果取最高）', [])],
        [('CONTROL', '进驻控制中枢时，所有贸易站订单效率+5%（同种效果取最高）', [])],
        [('TRADING', '进驻贸易站时，订单获取效率+20%', [])]])
    state = frame({'control': room('CONTROL', level=3), 'trade': room('TRADING')}, ['control', 'control', 'trade'])
    assert compose(source, state, QUALIFICATIONS).rooms['trade'].trading_speed == Fraction(27, 100)
    state['rooms']['control']['status'] = 'STOPPED'
    assert compose(source, state, QUALIFICATIONS).rooms['trade'].trading_speed == Fraction(1, 5)


def test_highest_signed_global_effect_does_not_disappear_by_comparing_with_an_absent_zero_provider():
    source = data([[('CONTROL', '进驻控制中枢时，所有制造站生产力-5%（同种效果取最高）', [])],
        [('CONTROL', '进驻控制中枢时，所有制造站生产力-10%（同种效果取最高）', [])], []])
    state = frame({'control': room('CONTROL', level=3), 'factory': room('MANUFACTURE')}, ['control', 'control', 'factory'])
    assert compose(source, state, QUALIFICATIONS).rooms['factory'].manufacture_speed == Fraction(-1, 20)


def test_stopped_room_keeps_nominal_capacity_but_never_charges_a_personal_work_cost():
    source = data([[('MANUFACTURE', '进驻制造站时，生产力+25%，仓库容量上限-12，心情每小时消耗+0.25', ['F_GOLD'])], [], []])
    state = frame({'factory': room('MANUFACTURE', status='STOPPED')}, ['factory', '', ''])
    result = compose(source, state, QUALIFICATIONS, {'factory': 'made-gold'})
    assert result.rooms['factory'].manufacture_capacity == -12
    assert result.ap_rate_delta['1'] == 0


def test_unknown_active_skill_is_explicit_and_never_authorizes_partial_settlement():
    source = data([[('MANUFACTURE', '进驻制造站时，生产力+20%，未知替换条件', ['F_GOLD'])], [], []])
    state = frame({'factory': room('MANUFACTURE')}, ['factory', '', ''])
    with pytest.raises(DomainError) as error:
        compose(source, state, QUALIFICATIONS, {'factory': 'made-gold'})
    assert error.value.status == 501
    inspection = compose(source, state, QUALIFICATIONS, {'factory': 'made-gold'}, require_complete=False)
    assert inspection.unsupported == (('1', 'authored-0-0'),)
    assert inspection.rooms['factory'].manufacture_speed == 0


def test_trainee_never_contributes_an_instructors_unimplemented_training_skill():
    source = data([[('TRAINING', '进驻训练室协助位时，先锋干员的专精技能训练速度+30%', [])], [], []])
    state = frame({'training': room('TRAINING', status='TRAINEE')}, ['training', '', ''])
    state['workers']['1']['index'] = 1
    result = compose(source, state, QUALIFICATIONS)
    assert result.unsupported == () and result.ap_rate_delta == {'1': 0, '2': 0, '3': 0}


@pytest.mark.parametrize('damage', ['missing-member', 'invalid-level', 'formula-slot', 'wrong-room', 'boolean-complete'])
def test_bad_composition_inputs_do_not_mutate_the_source_or_frame(damage):
    source = data([[], [], []])
    state = frame({'factory': room('MANUFACTURE')}, ['factory', '', ''])
    qualifications, formulas, complete = copy.deepcopy(QUALIFICATIONS), {}, True
    if damage == 'missing-member':
        qualifications.pop('1')
    elif damage == 'invalid-level':
        qualifications['1']['level'] = True
    elif damage == 'formula-slot':
        formulas = {'missing': 'made-gold'}
    elif damage == 'wrong-room':
        state['rooms']['factory']['kind'] = 'POWER'
        formulas = {'factory': 'made-gold'}
    else:
        complete = 1
    frozen = copy.deepcopy(state)
    with pytest.raises(DomainError):
        compose(source, state, qualifications, formulas, require_complete=complete)
    assert state == frozen
