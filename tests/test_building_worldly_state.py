import copy
import json

import pytest
from worldly_clock_fixture import data, frame

from terralocal.server.domain import building_production_state as production
from terralocal.server.domain import building_skill_state as skills
from terralocal.server.domain import building_worldly_state as worldly
from terralocal.server.domain.errors import DomainError


def prepared():
    subject = data()
    current, qualified = frame([('world_dusk', 'cc', 43219), ('world_ling', 'cc', 54000)])
    members = {ident: {'char_id': row['char_id'], **qualified[ident], 'template': None}
        for ident, row in current['workers'].items()}
    old = skills.pack(subject, production.empty(subject, current), skills.context(subject, members))
    value = {**copy.deepcopy(old), 'worldly_context': worldly.context(subject)}
    return subject, current, members, old, value


def test_v12_canonical_roundtrip_keeps_old_definition_and_context_through_transitions():
    subject, current, members, old, value = prepared()
    frozen = copy.deepcopy(old)
    base, bound = skills.unpack(subject, json.loads(json.dumps(value)))
    assert skills.pack(subject, base, bound, worldly_context=worldly.context(subject)) == value
    assert production.descriptor(value)[0] == worldly.TRAJECTORY_SCHEMA
    assert production.is_joint({'schema':worldly.TRAJECTORY_SCHEMA})
    assert production.descriptor(old)[0] == production.SKILL_TRAJECTORY_SCHEMA
    first = skills.forecast(subject, current, value, 20)
    second = skills.forecast(subject, first.frame, json.loads(json.dumps(first.production)), 20)
    whole = skills.forecast(subject, current, value, 40)
    assert second == whole and old == frozen
    assert skills.input_signature(value) == skills.input_signature(second.production)
    assert skills.with_members(subject, value, members) == value
    assert skills.rebind(subject, current, value) == value
    assert skills.activity(subject, current, value, {'power':'STOPPED'}).production['worldly_context'] == value['worldly_context']
    assert skills.deadlines(subject,current,value) == {}


@pytest.mark.parametrize('damage', ['source','recovery','policy','extra','missing'])
def test_global_binding_rejects_changed_or_forged_source_instead_of_legacy_fallback(damage):
    subject, _, _, _, value = prepared()
    context = value['worldly_context']
    if damage == 'source':
        context['catalog_hash'] = 'other'
    elif damage == 'recovery':
        context['recovery_catalog_hash'] = 'other'
    elif damage == 'policy':
        context['policy']['adoption'] = 'refill'
    elif damage == 'extra':
        context['points'] = 999
    else:
        context.pop('schema')
    with pytest.raises(DomainError):
        skills.unpack(subject, value)


def test_explicit_adoption_has_no_elapsed_effect_and_cannot_rebind_an_adopted_source():
    subject, current, members, old, _ = prepared()
    command = {'op':'ADOPT', 'reason':'Explicit source boundary', 'context':worldly.context(subject)}
    projected = worldly.action(subject,current,old,members,command)
    assert projected.frame == current
    assert production.descriptor(projected.production)[0] == worldly.TRAJECTORY_SCHEMA
    with pytest.raises(DomainError):
        worldly.action(subject,current,projected.production,members,command)
    damaged = copy.deepcopy(command)
    damaged['reason'] = '\x00'
    with pytest.raises(DomainError):
        worldly.action(subject,current,old,members,damaged)


def test_descriptor_policy_and_bound_source_are_detached():
    subject, _, _, _, value = prepared()
    before = copy.deepcopy(value)
    _, policy = production.descriptor(value)
    policy['worldly_consumer']['clock']['schema'] = 'changed by caller'
    assert value == before
    assert worldly.context(subject) == before['worldly_context']
