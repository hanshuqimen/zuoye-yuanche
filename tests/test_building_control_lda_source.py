import copy
from fractions import Fraction as F

import pytest
from control_lda_fixture import OUTSIDER, PEERS, PROVIDER, data, frame, values

from terralocal.server.domain import building_skill_effects as effects
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.building_control_lda import SKILL, ControlLDACatalog, catalog


def test_whole_source_binds_historical_erratum_four_names_and_qualification_immutably():
    subject = data()
    source = subject.building_control_lda_catalog
    assert source.rules == {SKILL: (F(1, 20), F(1, 5))}
    assert source.members == {PROVIDER, *PEERS}
    assert source.active(PROVIDER, phase=1, level=1) == ()
    assert source.active(PROVIDER, phase=2, level=1) == (SKILL,)
    original = source.definition()
    assert original['policy']['basis']['revision'] == 424875
    assert original['policy']['native_verified'] is False
    subject.characters[PEERS[0]]['name'] = 'changed after freezing'
    subject.building_staff_catalog.characters[PROVIDER]['groups'].clear()
    assert source.definition() == original and source.active(PROVIDER, phase=2, level=1) == (SKILL,)
    original['policy']['basis'].clear()
    assert source.definition()['policy']['basis']['revision'] == 424875


@pytest.mark.parametrize('count', [1, 2, 3, 4])
def test_each_stationed_member_scales_both_recipient_classes_without_using_displayed_all_rate(count):
    subject = data()
    current, qualified = frame(count)
    before = copy.deepcopy((current, qualified))
    quote = subject.building_control_lda_catalog.quote(current, qualified)
    assert quote.counts == {'cc': count}
    assert quote.by_worker['1'] == count * F(1, 4)
    assert quote.by_worker[str(count + 1)] == count * F(1, 20)
    assert quote.by_provider == {'1': count * F(1, 4)}
    assert (current, qualified) == before


@pytest.mark.parametrize('case', ['tired-member', 'tired-provider', 'locked-provider', 'stopped', 'outside-member'])
def test_provider_activation_population_and_room_identity_are_independent(case):
    subject = data()
    current, qualified = frame()
    if case == 'tired-member':
        current['workers']['2']['ap'] = 0
    elif case == 'tired-provider':
        current['workers']['1']['ap'] = 0
    elif case == 'locked-provider':
        qualified['1']['phase'] = 1
    elif case == 'stopped':
        current['rooms']['cc']['status'] = 'STOPPED'
    else:
        current['rooms']['dorm'] = {'kind': 'DORMITORY', 'level': 1, 'status': 'REST', 'comfort': 0}
        current['workers']['2']['slot_id'], current['workers']['2']['index'] = 'dorm', 0
    quote = subject.building_control_lda_catalog.quote(current, qualified)
    if case in {'tired-provider', 'locked-provider', 'stopped'}:
        assert not any(quote.by_worker.values()) and not quote.by_provider
    else:
        assert quote.by_worker['1'] == (F(1) if case == 'tired-member' else F(3, 4))
        assert quote.by_worker['2'] == (F(1) if case == 'tired-member' else 0)
        assert quote.by_worker['5'] == (F(1, 5) if case == 'tired-member' else F(3, 20))


@pytest.mark.parametrize('damage', ['missing-extra', 'missing-all', 'tail', 'wrong-term', 'wrong-rate', 'targets',
    'missing-term', 'duplicate-name', 'unknown-member', 'three-members'])
def test_partial_skill_or_ambiguous_identity_never_becomes_a_successful_partial_source(damage):
    raw = values()
    source = raw['building_data']['buffs'][SKILL]
    term = raw['gamedata_const']['termDescriptionDict']['cc.g.lda']
    if damage == 'missing-extra':
        source['description'] = source['description'].replace('干员可使该派系干员额外恢复心情，同时每人', '干员')
    elif damage == 'missing-all':
        source['description'] = source['description'].split('，同时')[0]
    elif damage == 'tail':
        source['description'] += '；并有未知效果'
    elif damage == 'wrong-term':
        source['description'] = source['description'].replace('cc.g.lda', 'cc.g.lgd')
    elif damage == 'wrong-rate':
        source['description'] = source['description'].replace('+0.2', '+0.3')
    elif damage == 'targets':
        source['targets'] = ['WARRIOR']
    elif damage == 'missing-term':
        del raw['gamedata_const']['termDescriptionDict']['cc.g.lda']
    elif damage == 'duplicate-name':
        raw['character_table'][PEERS[0]]['name'] = raw['character_table'][PEERS[1]]['name']
    elif damage == 'unknown-member':
        term['description'] += '、不存在'
    else:
        term['description'] = term['description'].rsplit('、', 1)[0]
    with pytest.raises(ValueError):
        data(raw)


@pytest.mark.parametrize('damage', ['bool-phase', 'missing-qualification', 'duplicate-owned-character', 'unknown-character'])
def test_incomplete_or_forged_worker_inputs_are_rejected_without_balance_changes(damage):
    current, qualified = frame()
    if damage == 'bool-phase':
        qualified['1']['phase'] = True
    elif damage == 'missing-qualification':
        del qualified['2']
    elif damage == 'duplicate-owned-character':
        current['workers']['2']['char_id'] = PROVIDER
    else:
        current['workers']['2']['char_id'] = 'unknown'
    with pytest.raises(DomainError):
        data().building_control_lda_catalog.quote(current, qualified)


def test_whole_effect_requires_explicit_consumer_and_legacy_fixed_catalog_is_unchanged():
    subject = data()
    current, qualified = frame(2)
    original = copy.deepcopy(subject.building_skill_effects_catalog.definition)
    with pytest.raises(DomainError, match='尚未实现'):
        effects.compose(subject, current, qualified)
    quote = effects.compose(subject, current, qualified, control_lda_enabled=True)
    unit = F(subject.building_morale_rules.display_factor, 3600)
    assert quote.ap_rate_delta == {'1': F(1, 2) * unit, '2': F(1, 2) * unit, '3': F(1, 10) * unit}
    assert subject.building_skill_effects_catalog.definition == original


def test_inconsistent_morale_source_and_absent_optional_catalog_are_distinct():
    from terralocal.server.gamedata.building_morale import MoraleRules

    subject = data()
    changed = copy.deepcopy(subject.raw_tables['building_data'])
    altered = MoraleRules(changed, subject.building_staff_catalog)
    object.__setattr__(altered, 'data_hash', 'other-version')
    with pytest.raises(ValueError):
        ControlLDACatalog(subject.building_staff_catalog, altered, subject.constants['termDescriptionDict'], subject.characters)
    assert catalog(None) is None
    assert OUTSIDER not in subject.building_control_lda_catalog.members
