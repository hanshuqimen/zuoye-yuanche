import copy
from fractions import Fraction

import pytest
from control_trade_fixture import data, frame, values

from terralocal.server.gamedata.building_control_trade import ControlTradeCatalog


def test_complete_penalty_capacity_and_parent_membership_are_one_immutable_source():
    subject=data()
    source=subject.building_control_trade_catalog
    assert source.rules=={'control-Karlan-trade':(Fraction(-3,20),6)}
    assert source.members==subject.building_control_group_catalog.members['KARLAN']
    frozen=source.definition()
    subject.raw_tables['building_data']['buffs']['control-Karlan-trade']['description']='new unknown rule'
    subject.building_staff_catalog.characters['char_group_gnosis']['groups'].clear()
    assert source.active('char_group_gnosis',phase=2,level=1)==('group-karlan','control-Karlan-trade')
    assert source.definition()==frozen
    frozen['Karlan_members'].clear()
    assert source.definition()['Karlan_members']


@pytest.mark.parametrize('count',[0,1,2,3])
def test_every_eligible_target_contributes_both_terms_in_its_own_station(count):
    current,qualified=frame(count=count)
    quoted=data().building_control_trade_catalog.quote(current,qualified)
    assert quoted.speed['trade']==-count*Fraction(3,20)
    assert quoted.capacity['trade']==count*6 and quoted.target_counts['trade']==count
    assert quoted.providers==( ('1','control-Karlan-trade'), )


@pytest.mark.parametrize('case',['provider-tired','provider-stopped','provider-locked','target-tired','target-unassigned','other-character'])
def test_provider_activation_and_stationed_target_identity_are_distinct(case):
    subject=data()
    current,qualified=frame()
    if case=='provider-tired':
        current['workers']['1']['ap']=0
    elif case=='provider-stopped':
        current['rooms']['cc']['status']='STOPPED'
    elif case=='provider-locked':
        qualified['1']['phase']=0
    elif case=='target-tired':
        current['workers']['2']['ap']=0
    elif case=='target-unassigned':
        current['workers']['2']['slot_id'],current['workers']['2']['index']='',-1
    else:
        current['workers']['2']['char_id']='char_control_lgd2'
    quoted=subject.building_control_trade_catalog.quote(current,qualified)
    expected=case=='target-tired'
    assert quoted.speed['trade']==(Fraction(-3,20) if expected else 0)
    assert quoted.capacity['trade']==(6 if expected else 0)
    if case=='provider-tired':
        assert subject.building_control_trade_catalog.capacity_bounds(current,qualified)['trade']==6


def test_two_stations_count_their_own_targets_without_using_control_group_population():
    subject=data()
    current,qualified=frame(count=3)
    current['rooms']['trade_b']=copy.deepcopy(current['rooms']['trade'])
    current['workers']['4']['slot_id'],current['workers']['4']['index']='trade_b',0
    quoted=subject.building_control_trade_catalog.quote(current,qualified)
    assert quoted.capacity=={'trade':12,'trade_b':6}
    assert quoted.speed=={'trade':Fraction(-3,10),'trade_b':Fraction(-3,20)}


@pytest.mark.parametrize('damage',['missing-speed','missing-capacity','tail','reference','target','fractional-capacity','negative-capture'])
def test_partial_or_changed_clauses_never_compile_as_a_benefit_only(damage):
    raw=values()
    changed=raw['building_data']['buffs']['control-Karlan-trade']
    if damage=='missing-speed':
        changed['description']=changed['description'].replace('订单获取效率-15%，','')
    elif damage=='missing-capacity':
        changed['description']=changed['description'].replace('，订单上限+6','')
    elif damage=='tail':
        changed['description']+='；另有未知奖励'
    elif damage=='reference':
        changed['description']=changed['description'].replace('cc.g.karlan','cc.g.lgd')
    elif damage=='target':
        changed['targets']=['WARRIOR']
    else:
        changed['description']=changed['description'].replace('+6','+1.5') if damage=='fractional-capacity' else changed['description'].replace('-15','--15')
        with pytest.raises(ValueError):
            data(raw)
        return
    with pytest.raises(ValueError):
        data(raw)


def test_mismatched_group_or_morale_snapshot_cannot_supply_trade_members():
    from terralocal.server.gamedata.building_morale import MoraleRules

    subject=data()
    raw=copy.deepcopy(subject.raw_tables['building_data'])
    raw['rooms']['CONTROL']['maxCount']+=1
    changed=MoraleRules(raw,subject.building_staff_catalog)
    with pytest.raises(ValueError):
        ControlTradeCatalog(subject.building_staff_catalog,changed,subject.building_control_group_catalog)
