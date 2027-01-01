import copy
import json
from dataclasses import replace
from fractions import Fraction

import pytest
from control_trade_fixture import data, frame, values

from terralocal.server.domain import building_control_group_state as groups
from terralocal.server.domain import building_control_trade_state as control
from terralocal.server.domain import building_production_state as production
from terralocal.server.domain import building_skill_simulation as simulation
from terralocal.server.domain import building_skill_state as skills
from terralocal.server.domain import building_trade_simulation as trade_clock
from terralocal.server.domain import building_trading_state as trading
from terralocal.server.domain.errors import DomainError


def station(subject):
    return trade_clock.create_station(subject.building_trading_catalog,'O_GOLD',3,'31'*32)


def run(subject,current,qualified,seconds,value=None):
    return simulation.advance(subject,current,{}, {'trade':station(subject) if value is None else value},seconds,
        qualified,enabled={},trading_enabled={'trade':True},control_groups_enabled=True,control_trade_enabled=True)


def test_first_pending_order_uses_negative_efficiency_and_positive_capacity_together():
    subject=data()
    current,qualified=frame(count=2)
    result=run(subject,current,qualified,10)
    base=subject.building_trading_catalog.phase(3)[2]+2*subject.building_trading_catalog.worker_speed
    assert result.trading['trade'].queue.pending.progress==10*(base-Fraction(3,10))
    assert result.effects.rooms['trade'].trading_speed==Fraction(-3,10)
    assert result.effects.rooms['trade'].trading_limit==12
    assert result.trading['trade'].choices.draws==1


def test_provider_fatigue_removes_both_terms_at_exact_time_without_redrawing_pending_order():
    subject=data()
    current,qualified=frame(provider_AP=Fraction(19,2))
    whole=run(subject,current,qualified,30)
    first=run(subject,current,qualified,10)
    split=run(subject,first.frame,qualified,20,first.trading['trade'])
    assert whole.frame==split.frame and whole.trading==split.trading
    base=subject.building_trading_catalog.phase(3)[2]+subject.building_trading_catalog.worker_speed
    assert whole.trading['trade'].queue.pending.progress==10*(base-Fraction(3,20))+20*base
    assert [point.duration for point in whole.boundaries]==[10,20]
    assert whole.effects.rooms['trade'].trading_limit==0 and whole.effects.rooms['trade'].trading_speed==0
    assert whole.trading['trade'].choices.draws==1


def test_fatigued_recipient_keeps_external_penalty_capacity_but_loses_own_one_percent():
    subject=data()
    current,qualified=frame(target_AP=0)
    result=run(subject,current,qualified,10)
    assert result.trading['trade'].queue.pending.progress==10*(subject.building_trading_catalog.phase(3)[2]-Fraction(3,20))
    assert result.effects.rooms['trade'].trading_limit==6
    assert result.frame['workers']['2']['ap']==0


def filled_case():
    raw=values()
    raw['building_data']['tradingData']['phases'][2]['orderLimit']=1
    for char in raw['building_data']['chars'].values():
        char['maxManpower']=100_000_000
    subject=data(raw)
    current,qualified=frame(count=3,provider_AP=10_000_000,target_AP=10_000_000)
    source=subject.building_trading_catalog
    rate=source.phase(3)[2]+3*source.worker_speed-Fraction(9,20)
    seconds=19*max(rule.work for rule in source.rules.values())/rate+1000
    assert seconds<9_000_000
    result=run(subject,current,qualified,seconds)
    return subject,qualified,result,seconds


def test_long_forecast_budget_includes_all_eighteen_extra_capacity_slots():
    subject,qualified,result,seconds=filled_case()
    assert len(result.trading['trade'].queue.stock)==19
    assert result.trading['trade'].queue.pending is None and result.trading['trade'].choices.draws==19
    assert result.frame['rooms']['trade']['status']=='STOPPED'
    assert result.frame['workers']['2']['ap']>=10_000_000-seconds+1000
    assert qualified['1']['phase']==2 and subject.building_trading_catalog.phase(3)[0]==1


def test_capacity_shrink_keeps_excess_stock_and_never_charges_stopped_target_time():
    subject,qualified,filled,_=filled_case()
    current=copy.deepcopy(filled.frame)
    current['workers']['1']['ap']=Fraction(19,2)
    before=copy.deepcopy(current)
    result=run(subject,current,qualified,30,filled.trading['trade'])
    assert result.trading==filled.trading and len(result.trading['trade'].queue.stock)==19
    assert result.frame['rooms']['trade']['status']=='STOPPED'
    assert result.frame['workers']['2']['ap']==before['workers']['2']['ap']
    assert result.effects.rooms['trade'].trading_limit==0


def test_capacity_shrink_keeps_existing_partial_order_and_choice_after_prior_collections():
    subject,qualified,filled,_=filled_case()
    # Authored valid input after prior collections; serial floor/choices remain.
    old=filled.trading['trade']
    reduced=replace(old,queue=replace(old.queue,stock=old.queue.stock[:2]))
    opened=run(subject,filled.frame,qualified,3,reduced)
    current=copy.deepcopy(opened.frame)
    current['workers']['1']['ap']=Fraction(19,2)
    result=run(subject,current,qualified,30,opened.trading['trade'])
    before=opened.trading['trade']
    after=result.trading['trade']
    base=subject.building_trading_catalog.phase(3)[2]+3*subject.building_trading_catalog.worker_speed
    assert after.queue.pending.order==before.queue.pending.order and after.queue.stock==before.queue.stock
    assert after.choices==before.choices
    assert after.queue.pending.progress==before.queue.pending.progress+10*(base-Fraction(9,20))
    assert result.frame['rooms']['trade']['status']=='STOPPED'


def test_neutral_adoption_binds_group_dependency_and_disabled_stations_without_creating_orders():
    subject=data()
    current,qualified=frame()
    before=copy.deepcopy(current)
    members={ident:{'char_id':row['char_id'],**qualified[ident],'template':None} for ident,row in current['workers'].items()}
    command={'op':'ADOPT','reason':'Explicit full dependency and neutral trade scaffold','context':control.context(subject)}
    result=control.action(subject,current,None,members,command)
    assert result.production['stations']=={'trade':None} and result.production['enabled']=={'trade':False}
    assert result.production['control_group_context']==groups.context(subject)
    assert result.production['control_trade_context']==command['context']
    assert production.descriptor(result.production)[0]==control.TRAJECTORY_SCHEMA
    assert all(result.frame['workers'][ident]['ap']==row['ap'] for ident,row in before['workers'].items())
    base,bound=skills.unpack(subject,json.loads(json.dumps(result.production)))
    assert base['schema']==trading.SCHEMA and skills.with_members(subject,result.production,members)==result.production
    assert skills.rebind(subject,result.frame,result.production)==result.production
    assert bound['qualifications']['1']['phase']==2


@pytest.mark.parametrize('damage',['no-group','no-trade-base','foreign-context','whole-unknown'])
def test_partial_dependencies_or_unknown_full_effects_cannot_run(damage):
    subject=data()
    current,qualified=frame()
    members={ident:{'char_id':row['char_id'],**qualified[ident],'template':None} for ident,row in current['workers'].items()}
    if damage=='no-group':
        with pytest.raises(DomainError):
            simulation.advance(subject,current,{}, {'trade':station(subject)},1,qualified,
                enabled={},trading_enabled={'trade':True},control_trade_enabled=True)
    elif damage=='no-trade-base':
        with pytest.raises(DomainError):
            skills.pack(subject,production.empty(subject,current),skills.context(subject,members),
                control_group_context=groups.context(subject),control_trade_context=control.context(subject))
    elif damage=='foreign-context':
        changed=control.context(subject)
        changed['group_context']['catalog_hash']='explicit-different-group'
        with pytest.raises(DomainError):
            control.bindings(subject,changed,groups.context(subject))
    else:
        raw=values()
        raw['building_data']['buffs']['extra']={'buffId':'extra','buffName':'Unknown full rule','roomType':'CONTROL',
            'buffCategory':'AUTHORED','efficiency':0,'targets':[],'description':'未知控制室完整后效'}
        raw['building_data']['chars']['char_group_gnosis']['buffChar'].append({'buffData':[{'buffId':'extra','cond':{'phase':0,'level':1}}]})
        with pytest.raises(DomainError):
            run(data(raw),current,qualified,1)
