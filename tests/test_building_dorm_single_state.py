"""v17 wraps complete dorm targets without changing v4-v16 meanings."""
import copy
from fractions import Fraction as F

import pytest
from test_building_dorm_single_clock import frame, source
from test_building_skill_effects import QUALIFICATIONS

from terralocal.server.domain import building_dorm_single_clock as targets
from terralocal.server.domain import building_dorm_single_state as dorm
from terralocal.server.domain import building_production_state as production
from terralocal.server.domain import building_skill_simulation as clock
from terralocal.server.domain import building_skill_state as skills
from terralocal.server.domain.errors import DomainError


def members(state,qualifications=None):
    qualifications=QUALIFICATIONS if qualifications is None else qualifications
    return {ident:{'char_id':worker['char_id'],**qualifications[ident],'template':None}
        for ident,worker in state['workers'].items()}


def adopt(value,state):
    return dorm.action(value,state,None,members(state),{'op':'ADOPT','reason':'Explicit authored dormant targets',
        'catalog_hash':value.building_dorm_single_catalog.hash})


def test_v17_explicit_adoption_preserves_AP_and_legacy_has_no_silent_partial_effect():
    value=source()
    state=frame({'d':[2,1,3]})
    old=copy.deepcopy(state)
    with pytest.raises(DomainError,match='尚未实现'):
        clock.advance(value,state,{}, {},0,QUALIFICATIONS,enabled={},trading_enabled={})
    result=adopt(value,state)
    assert result.frame==state==old and dorm.enabled(result.production)
    schema,policy=production.descriptor(result.production)
    assert schema==dorm.TRAJECTORY_SCHEMA and policy['dorm_single_consumer']==dorm.POLICY
    assert result.production['dorm_single_context']['rooms']['d']['target']=='3'
    assert not production.is_trading(result.production)


def test_joint_clock_splits_exactly_at_target_full_and_roundtrips_canonical_state():
    value=source()
    state=frame({'d':[3,1]},aps=(100,20,90))
    result=adopt(value,state)
    state=frame({'d':[3,1,2]},aps=(100,20,90))
    result=skills.normalize(value,state,result.production)
    before=copy.deepcopy(result.production)
    detailed=skills.details(value,state,before,20)
    future=production.forecast(value,state,before,20)
    assert detailed.boundaries[0].duration==F(80,11)
    assert future.frame==detailed.frame and future.rates==detailed.rates
    assert future.production['dorm_single_context']['rooms']['d']['target']=='2'
    assert production.input_signature(future.production)==production.input_signature(before)
    assert production.forecast(value,future.frame,future.production,0).production==future.production
    first=production.forecast(value,state,before,F(1,7))
    split=production.forecast(value,first.frame,first.production,F(20)-F(1,7))
    assert split.frame==future.frame and split.production==future.production and split.rates==future.rates


def test_unbounded_observation_caps_all_workers_without_free_AP_or_target_leftover():
    value=source(two=True)
    state=frame({'d':[3,1,2]},aps=(40,50,0))
    result=adopt(value,state)
    future=production.forecast(value,result.frame,result.production,100000)
    assert {worker['ap'] for worker in future.frame['workers'].values()}=={F(100)}
    assert future.production['dorm_single_context']['rooms']['d']['target'] is None
    assert future.production['dorm_single_context']['rooms']['d']['providers']==['1','2']


@pytest.mark.parametrize('damage',[
    lambda value:value.update(catalog_hash='wrong-source'),
    lambda value:value['policy'].update(native_verified=True),
    lambda value:value['rooms']['d'].update(providers=[]),
    lambda value:value['rooms']['d'].update(target='1'),
])
def test_changed_source_policy_or_missing_active_provider_is_not_a_successful_forecast(damage):
    value=source()
    state=frame({'d':[2,1,3]})
    result=adopt(value,state)
    damaged=copy.deepcopy(result.production)
    damage(damaged['dorm_single_context'])
    with pytest.raises(DomainError):
        production.forecast(value,state,damaged,0)


def test_full_staff_journal_flows_through_joint_normalization_for_multiple_dorms():
    value=source(two=True)
    state=frame({'a':[3,1],'b':[2]},aps=(100,90,10))
    result=adopt(value,state)
    after=frame({'a':[2,1],'b':[3]},aps=(100,90,10))
    known=targets.members(value,after,QUALIFICATIONS)
    steps=[{'source_slot':'a','layout':{'a':[2,1],'b':[]},'members':known},
        {'source_slot':'b','layout':{'a':[2,1],'b':[3]},'members':known}]
    with pytest.raises(DomainError,match='多个宿舍'):
        production.normalize(value,after,result.production)
    future=production.normalize(value,after,result.production,staff_steps=steps)
    rooms=future.production['dorm_single_context']['rooms']
    assert rooms['a']['providers']==['1','2'] and rooms['a']['target']=='2' and rooms['b']['target'] is None
    assert production.forecast(value,future.frame,future.production,0).production==future.production


def test_new_qualification_changes_both_terms_in_future_without_retroactive_AP():
    value=source(unlock=True)
    state=frame({'d':[2,1,3]},aps=(100,40,0))
    result=adopt(value,state)
    qualified=copy.deepcopy(QUALIFICATIONS)
    qualified['1']['phase']=1
    rebound=skills.with_members(value,result.production,members(state,qualified))
    future=skills.normalize(value,state,rebound)
    assert future.frame==state and future.production['dorm_single_context']['rooms']['d']['target']=='3'
    assert future.rates['1']==F(5,4) and future.rates['3']==F(7,4)
