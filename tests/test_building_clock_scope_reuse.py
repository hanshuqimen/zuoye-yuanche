"""Pure clock outcomes and invalidation at room/AP changes, not a saved-state cache."""
import copy
from fractions import Fraction

import pytest
from control_trade_fixture import data, frame, values

from terralocal.server.domain import building_skill_effects as effects
from terralocal.server.domain import building_skill_simulation as simulation
from terralocal.server.domain import building_trade_simulation as trading
from terralocal.server.domain.errors import DomainError


def run(subject,current,qualified,seconds=0,station=None):
    station=trading.create_station(subject.building_trading_catalog,'O_GOLD',3,'41'*32) if station is None else station
    return simulation.advance(subject,current,{}, {'trade':station},seconds,qualified,
        enabled={},trading_enabled={'trade':True},control_groups_enabled=True,control_trade_enabled=True)


@pytest.mark.parametrize('activity',['WORKING','STOPPED'])
@pytest.mark.parametrize('provider_AP',[0,10000])
def test_zero_time_pending_order_preserves_AP_and_complete_terms_for_stable_or_stale_room(monkeypatch,activity,provider_AP):
    subject=data()
    current,qualified=frame(provider_AP=provider_AP)
    current['rooms']['trade']['status']=activity
    original=copy.deepcopy(current)
    compose=effects.compose
    seen=[]
    def measured(data,frame,*args,**kwargs):
        seen.append(frame['rooms']['trade']['status'])
        return compose(data,frame,*args,**kwargs)
    monkeypatch.setattr(effects,'compose',measured)
    result=run(subject,current,qualified)
    assert current==original and result.frame['workers']==original['workers']
    assert result.frame['rooms']['trade']['status']=='WORKING'
    assert result.trading['trade'].queue.pending.order.inst_id==1
    assert result.trading['trade'].queue.pending.progress==0 and result.trading['trade'].choices.draws==1
    assert result.effects.rooms['trade'].trading_speed==(Fraction(-3,20) if provider_AP else 0)
    assert result.effects.rooms['trade'].trading_limit==(6 if provider_AP else 0)
    assert seen==(['WORKING'] if activity=='WORKING' else ['STOPPED','WORKING'])


def test_provider_fatigue_and_next_invocation_recompute_future_terms_without_free_AP():
    subject=data()
    current,qualified=frame(provider_AP=Fraction(19,2))
    first=run(subject,current,qualified,10)
    assert first.frame['workers']['1']['ap']==0
    base=subject.building_trading_catalog.phase(3)[2]+subject.building_trading_catalog.worker_speed
    assert first.trading['trade'].queue.pending.progress==10*(base-Fraction(3,20))
    qualified['1']['phase']=0
    second=run(subject,first.frame,qualified,20,first.trading['trade'])
    assert second.trading['trade'].queue.pending.progress==10*(base-Fraction(3,20))+20*base
    assert second.trading['trade'].choices==first.trading['trade'].choices
    assert second.effects.rooms['trade'].trading_speed==0 and second.effects.rooms['trade'].trading_limit==0
    assert second.frame['workers']['1']['ap']==0


@pytest.mark.parametrize('damage',['bool-phase','missing-target'])
def test_each_invocation_still_validates_complete_qualification_inputs(damage):
    subject=data()
    current,qualified=frame()
    good=run(subject,current,qualified)
    if damage=='bool-phase':
        qualified['1']['phase']=True
    else:
        qualified.pop('2')
    with pytest.raises(DomainError):
        run(subject,good.frame,qualified,0,good.trading['trade'])


def test_complete_negative_trade_speed_is_rejected_without_mutating_input_or_choices():
    raw=values()
    raw['building_data']['tradingData']['phases'][2]['orderSpeed']=.1
    subject=data(raw)
    current,qualified=frame(count=3)
    station=trading.create_station(subject.building_trading_catalog,'O_GOLD',3,'51'*32)
    before=copy.deepcopy(current)
    with pytest.raises(DomainError):
        run(subject,current,qualified,0,station)
    assert current==before and station.choices.draws==0 and station.queue.pending is None
