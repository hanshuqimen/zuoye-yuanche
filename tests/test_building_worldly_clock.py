import copy
from fractions import Fraction

import pytest
from worldly_clock_fixture import data, frame, inputs

from terralocal.server.domain import building_morale_math as morale
from terralocal.server.domain import building_skill_simulation as clock
from terralocal.server.domain import building_worldly_clock as band
from terralocal.server.domain.building_skill_effects import compose
from terralocal.server.domain.errors import DomainError

U = 3600


def test_reset_removes_both_self_origin_signs_and_preserves_incoming_and_base():
    subject = data()
    state, qualified = frame([('world_dusk', 'cc', 13*U), ('world_ling', 'cc', 13*U),
        ('world_chong', 'cc', 24*U), ('recovery_helper', 'cc', 24*U)])
    frozen = copy.deepcopy(state)
    result = compose(subject, state, qualified, worldly_enabled=True)
    # Dusk loses her own +.05 and +.5 cost, but keeps the helper's .05.
    assert result.ap_rate_delta == {'1': Fraction(1, 20), '2': Fraction(1, 10), '3': Fraction(1, 10), '4': Fraction(1, 10)}
    base = morale.base_rates(subject.building_morale_rules, state)
    assert base['1'] + result.ap_rate_delta['1'] == Fraction(-19, 20)
    assert state == frozen
    state['workers']['2'].update(slot_id='', index=-1)
    without = compose(subject, state, qualified, worldly_enabled=True)
    assert without.ap_rate_delta['1'] == Fraction(-2, 5)
    assert without.ap_rate_delta['3'] == Fraction(-2, 5)


@pytest.mark.parametrize('king_AP,expected', [(0, Fraction(1, 5)), (24*U, Fraction(1, 5)), (None, Fraction(3, 20))])
def test_named_highest_is_per_kind_and_king_condition_is_stationing(king_AP, expected):
    subject = data()
    specs = [('recovery_lonely', 'cc', 24*U), ('recovery_banner', 'cc', 24*U),
        ('recovery_helper', 'cc', 24*U), ('char_staff_third', 'power', 24*U)]
    if king_AP is not None:
        specs.append(('recovery_king', 'cc', king_AP))
    state, qualified = frame(specs)
    quoted = subject.building_worldly_recovery_catalog.quote(subject.building_worldly_catalog.bind(state, qualified))
    assert quoted.recovery_by_kind['POWER'] == expected
    assert quoted.recovery_by_kind['TRADING'] == (Fraction(1, 5) if king_AP is not None else Fraction(1, 10))
    result = compose(subject, state, qualified, worldly_enabled=True)
    assert result.ap_rate_delta['4'] == expected
    assert 'TRAINING' not in quoted.recovery_by_kind and 'WORKSHOP' not in quoted.recovery_by_kind


def test_yu_dorm_counts_resting_sui_caps_four_and_uses_highest_including_at_zero_AP():
    raw, terms = inputs()
    raw['building_data']['buffs']['dorm-flat'] = {'buffId': 'dorm-flat', 'buffName': 'flat', 'roomType': 'DORMITORY',
        'description': '进驻宿舍时，该宿舍内所有干员的心情每小时恢复+0.3（同种效果取最高）', 'targets': [], 'efficiency': 0, 'buffCategory': 'AUTHORED'}
    raw['building_data']['chars']['recovery_helper']['buffChar'].append({'buffData': [{'buffId': 'dorm-flat', 'cond': {'phase': 0, 'level': 1}}]})
    subject = data((raw, terms))
    state, qualified = frame([('world_yu', 'dorm', 0), ('world_nian', 'dorm', 0), ('world_shu', 'dorm', 0),
        ('world_wang', 'power', 0), ('world_dusk', '', 24*U), ('recovery_helper', 'dorm', 0)])
    result = compose(subject, state, qualified, worldly_enabled=True)
    assert result.dorm_all_recovery['dorm'] == Fraction(3, 10)
    state['workers']['6'].update(slot_id='', index=-1)
    result = compose(subject, state, qualified, worldly_enabled=True)
    assert result.dorm_all_recovery['dorm'] == Fraction(6, 25)


@pytest.mark.parametrize('broken', ['missing', 'tail', 'term', 'room', 'king', 'name'])
def test_incomplete_competitor_extension_or_identity_rejects_whole_source(broken):
    raw, terms = inputs()
    if broken == 'missing':
        raw['building_data']['chars']['world_yu']['buffChar'].pop()
        raw['building_data']['buffs'].pop('yu-dorm')
    elif broken == 'tail':
        raw['building_data']['buffs']['named-recovery']['description'] += '；未知后效'
    elif broken == 'term':
        terms['cc.c.skill']['description'] += '、absent'
    elif broken == 'room':
        terms['cc.c.room1']['description'] += '、贸易站'
    elif broken == 'king':
        raw['character_table']['recovery_king']['name'] = 'Else'
    else:
        raw['building_data']['buffs']['banner']['buffName'] = 'Else'
    with pytest.raises(ValueError):
        data((raw, terms))


def test_old_binding_does_not_implicitly_enable_new_rules_and_unknown_tail_still_fails():
    subject = data()
    state, qualified = frame([('world_dusk', 'cc', 13*U)])
    with pytest.raises(DomainError, match='尚未实现'):
        compose(subject, state, qualified)
    with pytest.raises(DomainError):
        compose(subject, state, qualified, worldly_enabled=1)
    state['rooms']['cc']['status'] = 'STOPPED'
    with pytest.raises(DomainError) as caught:
        compose(subject, state, qualified, worldly_enabled=True)
    assert caught.value.code == 'BUILDING_WORLDLY_CONTROL_STATUS_UNVERIFIED'


def test_downward_exact_twelve_boundary_and_split_clock_preserve_physical_AP():
    subject = data()
    state, qualified = frame([('world_dusk', 'cc', 12*U+19), ('world_ling', 'cc', 15*U),
        ('world_nian', 'dorm', 0)])
    frozen = copy.deepcopy(state)
    def run(current, seconds):
        return clock.advance(subject, current, {}, {'trade': None}, seconds, qualified,
            enabled={}, trading_enabled={'trade': False}, worldly_enabled=True)
    whole = run(state, 40)
    first = run(state, 20)
    split = run(first.frame, 20)
    assert whole.frame == split.frame and whole.rates == split.rates
    assert [row.duration for row in whole.boundaries] == [Fraction(19), Fraction(21)]
    assert whole.frame['workers']['1']['ap'] == 12*U-21
    assert state == frozen


def test_directional_view_handles_increasing_exact_twelve_without_balance_credit():
    subject = data()
    state, qualified = frame([('world_ling', 'cc', 12*U), ('world_nian', 'dorm', 0)])
    frozen = copy.deepcopy(state)
    # Authored complete incoming recovery makes the control AP direction positive.
    def terms(current):
        result = compose(subject, current, qualified, worldly_enabled=True)
        result.ap_rate_delta['1'] += 2
        return result
    calculation, _ = band.view(subject, state, terms)
    quoted = subject.building_worldly_catalog.bind(calculation, qualified).quote()
    assert quoted.fireworks == 15 and quoted.information_delta == 0
    assert calculation['workers']['1']['ap'] > 12*U
    assert state == frozen and band.cut(subject, state, {'1': Fraction(1), '2': Fraction(0)}, 100) == 100


def test_source_definition_and_competitor_quotes_are_detached():
    subject = data()
    source = subject.building_worldly_recovery_catalog
    before = source.definition()
    before['rules'].clear()
    assert len(source.rules) == 3
    state, qualified = frame([('recovery_banner', 'cc', 24*U)])
    quoted = source.quote(subject.building_worldly_catalog.bind(state, qualified))
    with pytest.raises(TypeError):
        quoted.recovery_by_kind['POWER'] = 10


@pytest.mark.parametrize('cost', ['+0.25','-0.25'])
def test_reset_also_removes_signed_ordinary_own_cost_but_keeps_another_provider(cost):
    raw, terms = inputs()
    raw['building_data']['buffs']['own-cost'] = {'buffId':'own-cost','buffName':'own','roomType':'CONTROL',
        'description':'进驻控制中枢时，自身心情每小时消耗'+cost,'targets':[],'efficiency':0,'buffCategory':'AUTHORED'}
    raw['building_data']['chars']['world_dusk']['buffChar'].append({'buffData':[{'buffId':'own-cost','cond':{'phase':0,'level':1}}]})
    subject = data((raw,terms))
    current, qualified = frame([('world_dusk','cc',13*U),('world_ling','cc',13*U),('recovery_helper','cc',24*U)])
    assert compose(subject,current,qualified,worldly_enabled=True).ap_rate_delta['1'] == Fraction(1,20)


def test_positive_shared_clock_crosses_upward_caps_and_reactivates_at_fatigue_without_free_AP():
    raw, terms = inputs()
    building, chars = raw['building_data'], raw['character_table']
    building['buffs']['named-recovery']['description'] = building['buffs']['named-recovery']['description'].replace('+0.05','+0.6')
    chars['recovery_helper2'] = {**copy.deepcopy(chars['recovery_helper']),'name':'Second authored helper'}
    building['chars']['recovery_helper2'] = {**copy.deepcopy(building['chars']['recovery_helper']),'charId':'recovery_helper2'}
    subject = data((raw,terms))
    current, qualified = frame([('world_ling','cc',12*U-5),('world_dusk','cc',11*U),
        ('recovery_helper','cc',24*U),('recovery_helper2','cc',24*U)])
    def run(state,seconds):
        return clock.advance(subject,state,{}, {'trade':None},seconds,qualified,
            enabled={},trading_enabled={'trade':False},worldly_enabled=True)
    whole = run(current,40)
    first = run(current,20)
    split = run(first.frame,20)
    assert whole.frame == split.frame and whole.rates == split.rates
    assert first.frame['workers']['1']['ap'] == 12*U
    assert whole.frame['workers']['1']['ap'] == 12*U+5
    assert [row.duration for row in whole.boundaries] == [20,20]
    current['workers']['1']['ap'] = 24*U-1
    assert run(current,20).frame['workers']['1']['ap'] == 24*U
    current['workers']['1']['ap'] = subject.building_morale_rules.tired_threshold
    assert run(current,20).frame['workers']['1']['ap'] == subject.building_morale_rules.tired_threshold+5
