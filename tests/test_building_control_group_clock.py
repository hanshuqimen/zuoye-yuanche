import copy
import json
from fractions import Fraction

import pytest
from control_group_fixture import data, frame, values

from terralocal.server.domain import building_control_group_state as groups
from terralocal.server.domain import building_control_training_state as aura
from terralocal.server.domain import building_production_state as production
from terralocal.server.domain import building_skill_simulation as simulation
from terralocal.server.domain import building_skill_state as skills
from terralocal.server.domain.errors import DomainError


def run(subject,current,qualified,seconds):
    return simulation.advance(subject,current,{}, {},seconds,qualified,enabled={},trading_enabled={},control_groups_enabled=True)


def test_provider_fatigue_loses_recovery_at_exact_endpoint_and_future_work_is_split_invariant():
    subject=data()
    current,qualified=frame([('char_control_lgd1',Fraction(17,2)),('char_control_lgd2',100),('char_control_lgd3',100)])
    before=copy.deepcopy(current)
    whole=run(subject,current,qualified,30)
    first=run(subject,current,qualified,10)
    split=run(subject,first.frame,qualified,20)
    assert whole.frame==split.frame and whole.rates==split.rates
    assert [point.duration for point in whole.boundaries]==[10,20]
    assert whole.frame['workers']['1']['ap']==0 and whole.frame['workers']['2']['ap']==Fraction(143,2)
    assert whole.rates=={'1':-1,'2':-1,'3':-1} and current==before


def balanced(*,extra=False):
    raw=values()
    b=raw['building_data']
    b['manpowerDisplayFactor']=360000
    b['controlData']['basicCostBuff']=-5
    for row in b['chars'].values():
        row['maxManpower']*=100
    raw['character_table']['char_control_lgd2']['isSpChar']=True
    if extra:
        b['buffs']['flat-control']={'buffId':'flat-control','buffName':'Authored extra recovery',
            'roomType':'CONTROL','buffCategory':'AUTHORED','targets':[],'efficiency':0,
            'description':'进驻控制中枢时，控制中枢内所有干员心情每小时恢复+0.1'}
        b['chars']['char_group_alter_a']['buffChar'].append({'buffData':[{'buffId':'flat-control','cond':{'phase':0,'level':1}}]})
    subject=data(raw)
    current,qualified=frame([('char_group_alter_a',100000),('char_group_alter_b',100000),
        ('char_group_alter_c',100000),('char_control_alter',100000),('char_control_lgd2',0 if extra else 100000)])
    return subject,current,qualified


def test_three_alter_providers_and_five_members_can_balance_real_scale_control_cost_exactly():
    subject,current,qualified=balanced()
    result=run(subject,current,qualified,10000)
    assert result.frame==current and set(result.rates.values())=={Fraction(0)}
    assert len(result.boundaries)==1


def test_positive_incoming_recovery_activates_a_tired_colleague_without_zero_time_AP_credit():
    subject,current,qualified=balanced(extra=True)
    opening=run(subject,current,qualified,0)
    assert opening.frame==current and set(opening.rates.values())=={Fraction(10)}
    whole=run(subject,current,qualified,100)
    first=run(subject,current,qualified,40)
    split=run(subject,first.frame,qualified,60)
    assert whole.frame==split.frame and whole.rates==split.rates
    assert whole.frame['workers']['5']['ap']==1000
    assert whole.frame['workers']['1']['ap']==101000


def test_v15_roundtrip_rebind_activity_signature_and_later_aura_adoption_keep_both_sources():
    subject=data()
    current,qualified=frame([('char_control_lgd1',10000),('char_control_lgd2',10000)])
    members={ident:{'char_id':worker['char_id'],**qualified[ident],'template':None} for ident,worker in current['workers'].items()}
    fixed=skills.context(subject,members)
    initial=skills.pack(subject,production.empty(subject,current),fixed,control_group_context=groups.context(subject))
    assert production.descriptor(initial)[0]==groups.TRAJECTORY_SCHEMA
    base,bound=skills.unpack(subject,json.loads(json.dumps(initial)))
    assert skills.pack(subject,base,bound,control_group_context=groups.context(subject))==initial
    assert skills.rebind(subject,current,initial)==initial and skills.with_members(subject,initial,members)==initial
    normalized=skills.forecast(subject,current,initial,100)
    assert skills.input_signature(initial)==skills.input_signature(normalized.production)
    assert skills.activity(subject,current,initial,{'cc':'STOPPED'}).production['control_group_context']==initial['control_group_context']
    command={'op':'ADOPT','reason':'Explicit later aura source, preserve group input','context':aura.context(subject)}
    adopted=aura.action(subject,current,initial,members,command)
    assert adopted.production['control_group_context']==initial['control_group_context']
    assert adopted.production['control_training_context']==command['context']
    assert production.descriptor(adopted.production)[0]==groups.TRAJECTORY_SCHEMA


@pytest.mark.parametrize('damage',['foreign-morale','context','dropped-context','unknown-clause'])
def test_missing_or_unbound_group_sources_are_explicit_rejections(damage):
    subject=data()
    current,qualified=frame([('char_control_lgd1',10000)])
    if damage=='foreign-morale':
        from terralocal.server.gamedata.building_morale import MoraleRules

        changed=copy.deepcopy(subject.raw_tables['building_data'])
        changed['rooms']['CONTROL']['maxCount']+=1
        subject.building_morale_rules=MoraleRules(changed,subject.building_staff_catalog)
        with pytest.raises(DomainError):
            groups.context(subject)
    elif damage=='context':
        value=groups.context(subject)
        value['policy']['population']='only-active-guessed-population'
        with pytest.raises(DomainError):
            groups.bindings(subject,value)
    elif damage=='dropped-context':
        with pytest.raises(DomainError):
            simulation.advance(subject,current,{}, {},1,qualified,enabled={},trading_enabled={})
    else:
        raw=values()
        raw['building_data']['buffs']['group-lgd']['description']+='；另有未知完整条件'
        with pytest.raises(DomainError):
            run(data(raw),current,qualified,1)
