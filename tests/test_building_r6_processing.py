"""R6 processing plans bind complete same-instant conditions and preserve legacy sources."""

import copy
from fractions import Fraction as F

import pytest
from building_r6_fixture import CHARACTERS, IDS, data, frame, tables
from workshop_processing_fixture import add_buff

from terralocal.server.domain import building_workshop_processing as processing
from terralocal.server.domain import building_workshop_state as source
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.building_r6_conditions import FROST


@pytest.mark.parametrize('control,intelligence,drinks,bonus', [
    ((), 0, 0, F(1, 2)),
    (('ash',), 1, 0, F(11, 20)),
    (('ash', 'tachanka', 'ela', 'doc', 'fuze'), 5, 0, F(3, 4)),
    (('tachanka', 'zima', 'istina', 'gummy'), 0, 3, F(1, 2)),
    (('tachanka', 'zima', 'istina', 'gummy', 'leto'), 0, 4, F(13, 20)),
    (('ash', 'tachanka', 'zima', 'istina', 'gummy'), 2, 3, F(3, 5)),
])
def test_success_boundary_uses_complete_control_quote_and_is_saved_for_replay(control, intelligence, drinks, bonus):
    subject = data()
    current, qualified = frame(control)
    original = copy.deepcopy((current, qualified))
    recipe = subject.building_workshop_catalog.recipe('skill')
    probability = recipe.secondary_rate * (1 + bonus)
    trace = [{'success': probability.numerator - 1, 'outcome': 0}, {'success': probability.numerator, 'outcome': None}]
    result = processing.plan(subject, current, qualified, 'w', recipe.id, 2, r6=True, trace=trace).definition()
    assert result['schema'] == processing.R6_SCHEMA
    assert result['probability'] == processing._fraction(probability)
    assert result['unit_ap_cost'] == processing._fraction(recipe.ap_cost)
    assert len(result['secondary']) == 1 and result['trace'] == trace
    quote = result['r6_quotes'][FROST]
    assert quote['state']['intelligence'] == intelligence and quote['state']['drinks'] == drinks
    assert F(**quote['probability_bonus']) == bonus
    assert result['r6_catalog_hash'] == subject.building_r6_conditions_catalog.hash
    assert result['frame_after']['workers'][IDS['frost']]['ap'] == processing._fraction(current['workers'][IDS['frost']]['ap'] - 2 * recipe.ap_cost)
    assert processing.replay(subject, result).definition() == result
    assert (current, qualified) == original


@pytest.mark.parametrize('formula', ['build', 'skill', 'chip', 'high', 'self'])
def test_r6_changes_probability_only_for_all_declared_recipe_categories(formula):
    subject = data()
    current, qualified = frame(('tachanka', 'zima', 'istina', 'gummy', 'leto'))
    recipe = subject.building_workshop_catalog.recipe(formula)
    result = processing.plan(subject, current, qualified, 'w', formula, 1, r6=True, randbelow=lambda upper: upper - 1).definition()
    assert F(**result['probability']) == recipe.secondary_rate * F(33, 20)
    assert F(**result['ap_debit']) == recipe.ap_cost
    assert result['primary'] == {'id': recipe.output.item_id, 'type': recipe.output.item_type, 'count': recipe.output.count}
    assert result['r6_quotes'][FROST]['formula_id'] == formula


@pytest.mark.parametrize('mode', ['locked', 'tired', 'stopped'])
def test_provider_ineligibility_removes_only_the_conditional_part(mode):
    current, qualified = frame(('ash', 'tachanka', 'zima', 'istina', 'gummy'),
        phases={'ash': 1, 'tachanka': 1} if mode == 'locked' else None,
        ap={'ash': 0, 'tachanka': 0} if mode == 'tired' else None, operating=mode != 'stopped')
    result = processing.plan(data(), current, qualified, 'w', 'skill', 1, r6=True, randbelow=lambda upper: upper - 1).definition()
    assert F(**result['probability']) == F(3, 20)
    assert result['r6_quotes'][FROST]['state']['intelligence'] == 0
    assert result['r6_quotes'][FROST]['state']['drinks'] == 0


def test_term_caller_cannot_use_another_qualification_or_unassigned_role():
    subject = data()
    current, qualified = frame(('ash',))
    recipe = subject.building_workshop_catalog.recipe('skill')
    for damage in ('qualification', 'stationing'):
        altered = copy.deepcopy(current)
        if damage == 'stationing':
            altered['workers'][IDS['frost']].update(slot_id='', index=-1)
        with pytest.raises(DomainError) as error:
            subject.building_workshop_skill_catalog.terms(CHARACTERS['frost'], phase=1 if damage == 'qualification' else 2,
                level=1, recipe=recipe, frame=altered, qualifications=qualified, r6=subject.building_r6_conditions_catalog)
        assert error.value.code == 'BUILDING_WORKSHOP_SKILL_SOURCE_INVALID'


@pytest.mark.parametrize('damage', ['source', 'quote-counter', 'quote-role', 'quote-missing', 'quote-bool', 'qualification'])
def test_changed_r6_plan_cannot_replay_even_when_output_would_match(damage):
    current, qualified = frame(('ash', 'tachanka', 'zima', 'istina', 'gummy'))
    subject = data()
    result = processing.plan(subject, current, qualified, 'w', 'skill', 1, r6=True, randbelow=lambda upper: upper - 1).definition()
    if damage == 'source':
        result['r6_catalog_hash'] = 'other-source'
    elif damage == 'quote-counter':
        result['r6_quotes'][FROST]['state']['intelligence'] += 1
    elif damage == 'quote-role':
        result['r6_quotes'][FROST]['state']['intelligence_provider_ids'] = []
    elif damage == 'quote-missing':
        result['r6_quotes'] = {}
    elif damage == 'quote-bool':
        result['r6_quotes'][FROST]['state']['control_working'] = 1
    else:
        result['qualifications'][IDS['ash']]['phase'] = 1
    with pytest.raises(DomainError):
        processing.replay(subject, result)


def test_unknown_workshop_skill_is_not_hidden_by_r6_and_draws_nothing():
    values = tables()
    add_buff(values, 'authored-r6-other-unknown', '另一个尚未声明的累计条件')
    values['building_data']['chars'][CHARACTERS['frost']]['buffChar'].append({'buffData': [
        {'buffId': 'authored-r6-other-unknown', 'cond': {'phase': 0, 'level': 1}}]})
    current, qualified = frame()
    with pytest.raises(DomainError) as error:
        processing.plan(data(values), current, qualified, 'w', 'skill', 1, r6=True,
            randbelow=lambda upper: pytest.fail('Unsupported source drew a ticket'))
    assert error.value.code == 'BUILDING_WORKSHOP_SKILL_UNIMPLEMENTED'


def test_v7_source_keeps_all_optional_prior_sources_and_v6_identity():
    subject = data()
    current, qualified = frame(phases={'frost': 0})
    binding = {ident: {'char_id': worker['char_id'], **qualified[ident]} for ident, worker in current['workers'].items()}
    old = source.context(subject, binding, original_cost=True)
    assert old['schema'] == source.ORIGINAL_COST_SCHEMA and 'r6_catalog_hash' not in old
    extended = source.context(subject, binding, selection=True, family=True, environment=True, outcome=True, original_cost=True, r6=True)
    wrapped = {'workshop_context': extended}
    assert all(check(wrapped) for check in (source.selection_enabled, source.family_enabled,
        source.environment_enabled, source.outcome_enabled, source.original_cost_enabled, source.r6_enabled))
    assert source.bindings(subject, extended, binding) == source.rebind(subject, extended, binding) == extended
    damaged = copy.deepcopy(extended)
    del damaged['r6_catalog_hash']
    with pytest.raises(DomainError):
        source.bindings(subject, damaged, binding)
    older = processing.plan(subject, current, qualified, 'w', 'skill', 1, original_cost=True, randbelow=lambda upper: 0).definition()
    newer = processing.plan(subject, current, qualified, 'w', 'skill', 1, original_cost=True, r6=True, trace=older['trace']).definition()
    assert older['schema'] == processing.ORIGINAL_COST_SCHEMA and newer['schema'] == processing.R6_SCHEMA
    assert older['inventory_delta'] == newer['inventory_delta'] and older['frame_after'] == newer['frame_after']
    assert processing.replay(subject, older).definition() == older
    assert processing.replay(subject, newer).definition() == newer
