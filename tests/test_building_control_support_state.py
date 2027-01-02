import copy
from fractions import Fraction as F

import pytest
from control_support_fixture import AAK, HIGH, data, frame, values

from terralocal.server.domain import building_control_lda_state as lda
from terralocal.server.domain import building_control_support_state as support
from terralocal.server.domain import building_meeting_math as meeting
from terralocal.server.domain import building_morale_math as morale
from terralocal.server.domain import building_production_state as production
from terralocal.server.domain import building_skill_effects as effects
from terralocal.server.domain import building_skill_simulation as clock
from terralocal.server.domain import building_skill_state as skills
from terralocal.server.domain.errors import DomainError


def control_only():
    current, qualified = frame()
    del current['rooms']['function_c']
    current['workers']['6']['slot_id'], current['workers']['6']['index'] = '', -1
    return current, qualified


def adopt(subject, current, qualified, previous=None):
    members = {ident: {'char_id': worker['char_id'], **qualified[ident], 'template': None}
        for ident, worker in current['workers'].items()}
    return support.action(subject, current, previous, members,
        {'op': 'ADOPT', 'reason': 'Authored whole control support', 'context': support.context(subject)})


def run(subject, current, qualified, seconds, *, pool=None):
    declared = {'policy': 'authored-extra-rates-not-a-natural-game-formula', 'room_bonus': F(0),
        'worker_bonuses': {'6': F(0)}, 'allow_tired': False}
    return clock.advance(subject, current, {}, {}, seconds, qualified, enabled={}, trading_enabled={},
        meeting_pools={'function_c': meeting.CollectionPool(F(0)) if pool is None else pool},
        meeting_enabled={'function_c': True}, meeting_sources={'function_c': declared}, control_support_enabled=True)


def test_v19_adoption_preserves_AP_and_all_previous_contexts_when_later_wrapped():
    subject = data()
    current, qualified = control_only()
    frozen = copy.deepcopy(current)
    result = adopt(subject, current, qualified)
    assert result.frame == current == frozen
    assert production.descriptor(result.production)[0] == support.TRAJECTORY_SCHEMA
    assert production.descriptor(result.production)[1]['control_support_consumer'] == support.POLICY
    binding = skills.input_signature(result.production)
    assert binding['control_support_context'] == support.context(subject)
    members = {ident: {'char_id': worker['char_id'], **qualified[ident], 'template': None}
        for ident, worker in current['workers'].items()}
    later = lda.action(subject, result.frame, result.production, members,
        {'op': 'ADOPT', 'reason': 'Later independent LDA adoption', 'context': lda.context(subject)})
    assert later.production['control_support_context'] == result.production['control_support_context']
    assert production.descriptor(later.production)[0] == support.TRAJECTORY_SCHEMA
    assert production.forecast(subject, later.frame, later.production, 0).production == later.production


def test_shared_clock_loses_highest_then_lower_offer_at_exact_provider_fatigue_boundaries():
    subject = data()
    current, qualified = frame()
    current['workers']['1']['ap'], current['workers']['2']['ap'] = F(1), F(3)
    base = morale.base_rates(subject.building_morale_rules, current)
    assert base['1'] == base['2'] == -1
    high_end = F(1) / (1 - F(1, 4))
    low_left = F(3) + high_end * (-1 + F(1, 4) + F(1, 10))
    low_end = high_end + low_left / (1 - F(1, 10))
    result = run(subject, current, qualified, 10)
    assert result.boundaries[0].duration == high_end
    assert result.boundaries[0].became_tired == ('1',)
    assert result.boundaries[1].duration == low_end - high_end
    assert result.boundaries[1].became_tired == ('2',)
    phase = subject.building_meeting_rules.phase(1).gathering_speed
    worker_bonus = subject.building_meeting_rules.worker_speed
    expected = phase * ((1 + worker_bonus + F(1, 4)) * high_end
        + (1 + worker_bonus + F(3, 20)) * (low_end - high_end)
        + (1 + worker_bonus) * (10 - low_end))
    assert result.meeting_pools['function_c'].progress == expected
    assert result.frame['workers']['1']['ap'] == result.frame['workers']['2']['ap'] == 0
    assert result.effects.rooms['function_c'].meeting_speed == 0
    first = run(subject, current, qualified, F(17, 11))
    second = run(subject, first.frame, qualified, 10 - F(17, 11), pool=first.meeting_pools['function_c'])
    assert result.frame == second.frame and result.meeting_pools == second.meeting_pools and result.rates == second.rates


def test_one_pending_clue_stops_collection_without_banking_overflow_or_refilling_any_AP():
    subject = data()
    current, qualified = frame()
    required = subject.building_meeting_rules.required_points
    result = run(subject, current, qualified, 10, pool=meeting.CollectionPool(F(required - 1)))
    assert result.meeting_pools['function_c'] == meeting.CollectionPool(F(required), True)
    assert result.clues_completed == {'function_c': 1}
    assert result.meeting_rates['function_c'] == 0
    assert result.frame['workers']['6']['ap'] < current['workers']['6']['ap']
    assert all(row['ap'] <= current['workers'][ident]['ap'] for ident, row in result.frame['workers'].items())


@pytest.mark.parametrize('damage', ['source', 'policy', 'drop', 'bool-flag'])
def test_invalid_complete_bindings_and_non_boolean_flags_remain_rejected(damage):
    subject = data()
    current, qualified = control_only()
    result = adopt(subject, current, qualified)
    changed = copy.deepcopy(result.production)
    if damage == 'source':
        changed['control_support_context']['catalog_hash'] = 'different'
    elif damage == 'policy':
        changed['control_support_context']['policy']['native_verified'] = True
    elif damage == 'drop':
        del changed['control_support_context']
    else:
        with pytest.raises(DomainError):
            effects.compose(subject, current, qualified, control_support_enabled=1)
        return
    with pytest.raises(DomainError):
        production.forecast(subject, current, changed, 0)


def test_global_meeting_effect_cannot_be_enabled_without_the_actual_collection_consumer():
    current, qualified = frame()
    with pytest.raises(DomainError) as raised:
        clock.advance(data(), current, {}, {}, 0, qualified, enabled={}, trading_enabled={}, control_support_enabled=True)
    assert raised.value.code == 'BUILDING_SKILL_CONSUMER_UNAVAILABLE'


def test_an_unknown_companions_whole_clue_effect_is_not_silently_truncated_to_AP_or_speed():
    raw = values()
    raw['building_data']['buffs']['unknown-clue'] = {'buffId': 'unknown-clue', 'buffName': 'Authored unknown clue',
        'roomType': 'CONTROL', 'targets': [], 'efficiency': 0, 'buffCategory': 'AUTHORED',
        'description': '进驻控制中枢时，未知线索倾向，同时心情每小时消耗+1.5'}
    raw['building_data']['chars'][AAK]['buffChar'] = [{'buffData': [
        {'buffId': 'unknown-clue', 'cond': {'phase': 0, 'level': 1}}]}]
    current, qualified = frame()
    with pytest.raises(DomainError) as raised:
        run(data(raw), current, qualified, 0)
    assert raised.value.code == 'BUILDING_SKILL_RULE_UNAVAILABLE'


def test_legacy_fixed_catalog_is_unchanged_and_old_unbound_rules_are_not_enabled():
    subject = data()
    current, qualified = control_only()
    fixed = subject.building_skill_effects_catalog
    before = copy.deepcopy(fixed.definition)
    with pytest.raises(DomainError):
        effects.compose(subject, current, qualified)
    assert HIGH not in fixed.supported
    adopt(subject, current, qualified)
    assert fixed.definition == before


def test_later_training_pack_wrapper_preserves_the_new_complete_context_and_AP():
    from terralocal.server.domain import building_control_training_state as training

    subject = data()
    current, qualified = control_only()
    initial = adopt(subject, current, qualified)
    members = {ident: {'char_id': worker['char_id'], **qualified[ident], 'template': None}
        for ident, worker in current['workers'].items()}
    later = training.action(subject, initial.frame, initial.production, members,
        {'op': 'ADOPT', 'reason': 'Later separate control training source', 'context': training.context(subject)})
    assert later.production['control_support_context'] == initial.production['control_support_context']
    assert later.frame == initial.frame and production.descriptor(later.production)[0] == support.TRAJECTORY_SCHEMA
