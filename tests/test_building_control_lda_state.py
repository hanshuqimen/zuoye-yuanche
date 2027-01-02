import copy
from fractions import Fraction as F

import pytest
from control_lda_fixture import data, frame, values

from terralocal.server.domain import building_control_lda_state as lda
from terralocal.server.domain import building_morale_math as maths
from terralocal.server.domain import building_production_state as production
from terralocal.server.domain import building_skill_state as skills
from terralocal.server.domain.errors import DomainError


def members(current, qualified):
    return {ident: {'char_id': worker['char_id'], **qualified[ident], 'template': None}
        for ident, worker in current['workers'].items()}


def adopt(subject, current, qualified, previous=None):
    return lda.action(subject, current, previous, members(current, qualified),
        {'op': 'ADOPT', 'reason': 'Explicit authored complete LDA recovery', 'context': lda.context(subject)})


def test_v18_explicit_adoption_is_future_only_and_preserves_existing_AP_and_input_identity():
    subject = data()
    current, qualified = frame(2)
    original = copy.deepcopy(current)
    result = adopt(subject, current, qualified)
    assert result.frame == current == original
    schema, policy = production.descriptor(result.production)
    assert schema == lda.TRAJECTORY_SCHEMA and policy['control_lda_consumer'] == lda.POLICY
    assert lda.enabled(result.production)
    future = production.forecast(subject, current, result.production, 20)
    base = maths.base_rates(subject.building_morale_rules, current)
    unit = F(subject.building_morale_rules.display_factor, 3600)
    assert future.frame['workers']['1']['ap'] == current['workers']['1']['ap'] + 20 * (base['1'] + F(1, 2) * unit)
    assert future.frame['workers']['3']['ap'] == current['workers']['3']['ap'] + 20 * (base['3'] + F(1, 10) * unit)
    assert production.input_signature(future.production) == production.input_signature(result.production)


def test_four_members_can_recover_in_control_with_exact_caps_and_split_observations():
    raw = values()
    # Authored integral AP units model the -0.05/h per active control member.
    # The inherited neutral fixture has no such baseline and reaches zero net.
    raw['building_data']['manpowerDisplayFactor'] = 72000
    raw['building_data']['controlData']['basicCostBuff'] = -1
    subject = data(raw)
    current, qualified = frame(4, AP=100)
    result = adopt(subject, current, qualified)
    whole = production.forecast(subject, current, result.production, 400000)
    first = production.forecast(subject, current, result.production, F(100003, 7))
    split = production.forecast(subject, first.frame, first.production, F(400000) - F(100003, 7))
    assert whole.frame == split.frame and whole.production == split.production and whole.rates == split.rates
    assert all(whole.frame['workers'][ident]['ap'] == 86400 for ident in ('1', '2', '3', '4'))
    assert whole.frame['workers']['5']['ap'] == 0
    assert production.forecast(subject, whole.frame, whole.production, 0).production == whole.production


def test_provider_exhaustion_removes_both_terms_at_exact_boundary_without_retroactive_AP():
    subject = data()
    current, qualified = frame(1, AP=10)
    current['workers']['2']['ap'] = 100
    result = adopt(subject, current, qualified)
    details = skills.details(subject, current, result.production, 30)
    unit = F(subject.building_morale_rules.display_factor, 3600)
    base = maths.base_rates(subject.building_morale_rules, current)
    until_zero = F(10) / -(base['1'] + F(1, 4) * unit)
    assert details.boundaries[0].duration == until_zero
    assert details.frame['workers']['1']['ap'] == 0
    assert details.rates['2'] == maths.base_rates(subject.building_morale_rules, details.frame)['2']


@pytest.mark.parametrize('damage', ['source', 'policy', 'drop', 'bool-flag'])
def test_missing_or_changed_complete_context_is_not_a_successful_forecast(damage):
    subject = data()
    current, qualified = frame()
    result = adopt(subject, current, qualified)
    changed = copy.deepcopy(result.production)
    if damage == 'source':
        changed['control_lda_context']['catalog_hash'] = 'wrong'
    elif damage == 'policy':
        changed['control_lda_context']['policy']['native_verified'] = True
    elif damage == 'drop':
        del changed['control_lda_context']
    else:
        from terralocal.server.domain import building_skill_effects

        with pytest.raises(DomainError):
            building_skill_effects.compose(subject, current, qualified, control_lda_enabled=1)
        return
    with pytest.raises(DomainError):
        production.forecast(subject, current, changed, 0)


def test_unlocking_in_place_changes_only_future_rates_and_keeps_the_same_whole_binding():
    subject = data()
    current, qualified = frame(2)
    qualified['1']['phase'] = 1
    result = adopt(subject, current, qualified)
    old = copy.deepcopy(result.production['control_lda_context'])
    qualified['1']['phase'] = 2
    rebound = skills.with_members(subject, result.production, members(current, qualified))
    future = production.normalize(subject, current, rebound)
    assert future.frame == current and future.production['control_lda_context'] == old
    assert future.rates['1'] > result.rates['1']


def test_later_independent_control_training_and_group_adoptions_keep_the_whole_lda_consumer():
    from terralocal.server.domain import building_control_group_state as groups
    from terralocal.server.domain import building_control_training_state as training

    subject = data()
    current, qualified = frame(2)
    result = adopt(subject, current, qualified)
    frozen = copy.deepcopy(result.production['control_lda_context'])
    for additional in (training, groups):
        result = additional.action(subject, current, result.production, members(current, qualified),
            {'op': 'ADOPT', 'reason': 'Explicit later independent control consumer', 'context': additional.context(subject)})
        assert result.frame == current and result.production['control_lda_context'] == frozen
        assert production.descriptor(result.production)[0] == lda.TRAJECTORY_SCHEMA
        assert production.forecast(subject, current, result.production, 0).production == result.production
