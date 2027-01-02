import copy
from dataclasses import FrozenInstanceError
from fractions import Fraction as F

import pytest
from control_support_fixture import AAK, ALL, AMIYA, HIGH, LEE, LOW, PAIR, PAIR0, PAIR2, data, frame, values

from terralocal.server.domain.errors import DomainError


def test_full_five_rules_have_independent_immutable_bindings_and_group_replacement():
    subject = data()
    source = subject.building_control_support_catalog
    assert set(source.rules) == {ALL, HIGH, LOW, PAIR0, PAIR2}
    assert source.active(LEE, phase=0, level=1) == (ALL,)
    assert source.active(PAIR, phase=0, level=1) == (PAIR0,)
    assert source.active(PAIR, phase=2, level=1) == (PAIR2, LOW)
    saved = source.definition()
    with pytest.raises((TypeError, FrozenInstanceError)):
        source.rules[HIGH] = source.rules[LOW]
    saved['policy']['provider'] = 'always'
    subject.characters[AAK]['name'] = 'changed after source capture'
    assert source.definition()['policy']['provider'] != 'always'
    assert source.rules[ALL].companion == AAK and source.rules[PAIR0].companion == AMIYA


def test_complete_target_classes_highest_speed_and_all_inputs_are_preserved():
    source = data().building_control_support_catalog
    current, qualified = frame()
    original = copy.deepcopy((current, qualified))
    quoted = source.quote(current, qualified)
    assert quoted.meeting_offer == F(1, 4)
    assert quoted.by_worker == {'1': F(1, 4), '2': F(7, 20), '3': F(1, 4),
        '4': F(7, 20), '5': F(1, 4), '6': 0}
    assert quoted.by_provider == {'1': F(1, 4), '2': F(1, 10)}
    assert (current, qualified) == original


@pytest.mark.parametrize('case', ['absent', 'other-room', 'tired-companion', 'tired-provider', 'stopped', 'locked'])
def test_presence_fatigue_room_and_qualification_have_explicit_separate_meanings(case):
    source = data().building_control_support_catalog
    current, qualified = frame()
    if case in {'absent', 'other-room'}:
        current['workers']['3']['slot_id'] = '' if case == 'absent' else 'function_c'
        current['workers']['3']['index'] = -1 if case == 'absent' else 1
    elif case == 'tired-companion':
        current['workers']['3']['ap'] = F(0)
    elif case == 'tired-provider':
        current['workers']['1']['ap'] = F(0)
    elif case == 'stopped':
        current['rooms']['cc']['status'] = 'STOPPED'
    else:
        qualified['1']['phase'] = 1
    quote = source.quote(current, qualified)
    assert quote.meeting_offer == (0 if case == 'stopped' else F(3, 20) if case in {'tired-provider', 'locked'} else F(1, 4))
    assert quote.by_worker['5'] == (0 if case in {'absent', 'other-room', 'tired-provider', 'stopped'} else F(1, 4))
    assert quote.by_worker['4'] == (0 if case == 'stopped' else F(1, 10) + quote.by_worker['5'])


@pytest.mark.parametrize('damage', ['tail', 'targets', 'efficiency', 'room', 'negative'])
def test_unknown_or_partial_statements_never_enter_the_supported_source(damage):
    raw = values()
    row = raw['building_data']['buffs'][HIGH]
    if damage == 'tail':
        row['description'] += '；还有尚未实现的条件'
    elif damage == 'negative':
        row['description'] = row['description'].replace('+25%', '-25%')
    elif damage == 'room':
        row['roomType'] = 'DORMITORY'
    else:
        row[damage] = ['UNKNOWN'] if damage == 'targets' else 25
    assert HIGH not in data(raw).building_control_support_catalog.rules


@pytest.mark.parametrize('damage', ['missing', 'ambiguous'])
def test_named_companion_is_a_unique_frozen_staff_identity_not_a_prefix_or_default(damage):
    raw = values()
    if damage == 'missing':
        raw['character_table'][AAK]['name'] = 'different'
    else:
        raw['character_table']['char_other']['name'] = '同伴甲'
    with pytest.raises(ValueError):
        data(raw)


@pytest.mark.parametrize('damage', ['bool-phase', 'missing', 'extra', 'duplicate', 'unknown'])
def test_quote_rejects_bad_qualifications_and_instance_identity(damage):
    current, qualified = frame()
    if damage == 'bool-phase':
        qualified['1']['phase'] = True
    elif damage == 'missing':
        del qualified['1']
    elif damage == 'extra':
        qualified['1']['trusted'] = True
    else:
        current['workers']['1']['char_id'] = PAIR if damage == 'duplicate' else 'char_no_such_staff'
    with pytest.raises(DomainError):
        data().building_control_support_catalog.quote(current, qualified)


def test_an_unknown_semantic_macro_is_not_consumed_by_its_matching_visible_text():
    raw = values()
    raw['building_data']['buffs'][HIGH]['description'] = raw['building_data']['buffs'][HIGH]['description'].replace(
        '会客室', '<$unknown.source>会客室</>')
    assert HIGH not in data(raw).building_control_support_catalog.rules
