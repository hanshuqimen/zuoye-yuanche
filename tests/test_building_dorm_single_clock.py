"""Recipient locks follow stationing history and exact cap boundaries."""
import copy
from fractions import Fraction as F

import pytest
from test_building_skill_effects import CHARS, QUALIFICATIONS, data, room
from test_building_skill_simulation import edit as clock_edit

from terralocal.server.domain import building_base_simulation as base
from terralocal.server.domain import building_dorm_single_clock as dorm
from terralocal.server.domain import building_morale_math as morale
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.building_dorm_single import catalog

PREFIX='进驻宿舍时，使该宿舍内除自身以外心情未满的某个干员每小时恢复'


def description(other,own=None):
    return PREFIX+other+'（同种效果取最高）'+('；同时自身心情每小时恢复'+own if own is not None else '')


def source(*,two=False,unlock=False):
    def edit(values):
        clock_edit(values)
        for row in values['building_data']['chars'].values():
            row['maxManpower']=100
        if unlock:
            from test_building_skill_effects import buff

            table=values['building_data']
            table['buffs']['authored-unlock']=buff('DORMITORY',description('+0.75','+0.25'),ident='authored-unlock')
            table['chars'][CHARS[0]]['buffChar'][0]['buffData'].append(
                {'buffId':'authored-unlock','cond':{'phase':1,'level':1}})
    skills=[[('DORMITORY',description('+0.375','+0.125'),[])],
        [('DORMITORY',description('+0.75','+0.25'),[])] if two else [],[]]
    value=data(skills,edit=edit)
    value.building_dorm_single_catalog=catalog(value)
    return value


def frame(layouts=None,aps=(100,40,10)):
    layouts={} if layouts is None else layouts
    workers={str(i):{'char_id':char,'slot_id':'','index':-1,'ap':F(ap)}
        for i,(char,ap) in enumerate(zip(CHARS,aps,strict=True),1)}
    for slot,positions in layouts.items():
        for index,ident in enumerate(positions):
            if ident is not None:
                workers[str(ident)].update(slot_id=slot,index=index)
    return {'rooms':{slot:room('DORMITORY',status='REST') for slot in layouts},'workers':workers}


def lane(board,slot='d'):
    return dict(board.lanes)[slot]


def move(value,board,positions,aps=(100,40,10)):
    state=frame({'d':positions},aps)
    return state,dorm.rebind(value,state,QUALIFICATIONS,board)


def test_adoption_uses_only_current_explicit_AP_and_does_not_mutate_inputs():
    value=source()
    state=frame({'d':[2,3,1]})
    old=copy.deepcopy(state)
    board=dorm.initial(value,state,QUALIFICATIONS)
    assert lane(board).target=='3' and lane(board).providers==('1',)
    delta,single=dorm.quote(value,state,QUALIFICATIONS,board)
    assert delta=={'1':F(1,8),'3':F(3,8)} and single['d']==('3',F(3,8))
    assert state==old and dorm.normalize(value,state,QUALIFICATIONS,board)==board
    independent=board.definition()
    independent['d']['providers'].clear()
    assert lane(board).providers==('1',)


def test_provider_before_later_lowest_worker_locks_the_first_eligible_arrival():
    value=source()
    state=frame({'d':[]})
    board=dorm.initial(value,state,QUALIFICATIONS)
    state=frame({'d':[1,2,3]},aps=(100,40,0))
    result=dorm.rebind(value,state,QUALIFICATIONS,board)
    assert lane(result).target=='2' and state['workers']['3']['ap']==0
    assert dorm.normalize(value,state,QUALIFICATIONS,result)==result


def test_preexisting_lowest_is_chosen_when_provider_is_placed_last():
    value=source()
    state=frame({'d':[2,3]})
    board=dorm.initial(value,state,QUALIFICATIONS)
    state,result=move(value,board,[2,3,1])
    assert lane(result).target=='3'


def locked_before_new_lowest(value):
    board=dorm.initial(value,frame({'d':[2,1]},aps=(100,40,0)),QUALIFICATIONS)
    state,result=move(value,board,[2,1,3],aps=(100,40,0))
    assert lane(result).target=='2'
    return state,result


def test_later_lower_AP_does_not_steal_a_retained_target():
    value=source()
    state,board=locked_before_new_lowest(value)
    assert lane(dorm.rebind(value,state,QUALIFICATIONS,board)).target=='2'
    assert lane(dorm.normalize(value,state,QUALIFICATIONS,board)).target=='2'


def test_moved_target_releases_its_lock_even_if_it_still_stays_in_the_same_room():
    value=source()
    _,board=locked_before_new_lowest(value)
    state,result=move(value,board,[3,1,2],aps=(100,40,0))
    assert lane(result).target=='3' and state['workers']['2']['index']==2


def test_larger_later_provider_keeps_arrival_priority_and_both_own_components():
    value=source(two=True)
    board=dorm.initial(value,frame({'d':[3,1]},aps=(90,100,10)),QUALIFICATIONS)
    state,board=move(value,board,[3,1,2],aps=(90,100,10))
    assert lane(board).providers==('1','2') and lane(board).target=='3'
    delta,single=dorm.quote(value,state,QUALIFICATIONS,board)
    assert delta=={'1':F(1,8),'2':F(1,4),'3':F(3,8)}
    assert single['d']==('3',F(3,8)) and not dorm.POLICY['native_verified']


def test_moved_first_provider_reenters_after_the_retained_provider():
    value=source(two=True)
    board=dorm.initial(value,frame({'d':[3,1,2]},aps=(100,100,10)),QUALIFICATIONS)
    state,result=move(value,board,[3,2,1],aps=(100,100,10))
    assert lane(result).providers==('2','1') and lane(result).target=='3'
    assert dorm.quote(value,state,QUALIFICATIONS,result)[1]['d']==('3',F(3,4))


def test_first_provider_departure_keeps_AP_and_uses_retained_next_provider():
    value=source(two=True)
    original=frame({'d':[3,1,2]},aps=(100,100,10))
    board=dorm.initial(value,original,QUALIFICATIONS)
    state,result=move(value,board,[3,None,2],aps=(100,100,10))
    assert lane(result).providers==('2',) and lane(result).target=='3'
    assert {i:w['ap'] for i,w in state['workers'].items()}=={i:w['ap'] for i,w in original['workers'].items()}


def advance(value,state,board,seconds):
    state=copy.deepcopy(state)
    remaining=F(seconds)
    points=[]
    board=dorm.normalize(value,state,QUALIFICATIONS,board)
    while remaining:
        delta,_=dorm.quote(value,state,QUALIFICATIONS,board)
        rates=morale.base_rates(value.building_morale_rules,state)
        rates={ident:rate+delta.get(ident,0) for ident,rate in rates.items()}
        duration=dorm.cut(value,state,board,rates,remaining)
        assert duration>0 and len(points)<20
        base.advance_morale(value.building_morale_rules,state,duration,rates)
        board=dorm.normalize(value,state,QUALIFICATIONS,board)
        points.append(duration)
        remaining-=duration
    return state,board,points


def test_exact_full_AP_boundary_retargets_and_split_time_matches_whole_time():
    value=source()
    initial=frame({'d':[3,1]},aps=(100,20,90))
    board=dorm.initial(value,initial,QUALIFICATIONS)
    state,board=move(value,board,[3,1,2],aps=(100,20,90))
    assert lane(board).target=='3'
    whole,final,points=advance(value,state,board,20)
    assert points[0]==F(80,11) and lane(final).target=='2'
    assert whole['workers']['3']['ap']==100
    split,part,_=advance(value,state,board,F(1,7))
    split,part,_=advance(value,split,part,F(20)-F(1,7))
    assert split==whole and part==final


def test_full_AP_does_not_disable_provider_and_all_full_has_no_target_or_banked_time():
    value=source()
    state=frame({'d':[1,2,3]},aps=(100,100,100))
    board=dorm.initial(value,state,QUALIFICATIONS)
    assert lane(board).providers==('1',) and lane(board).target is None
    whole,board,points=advance(value,state,board,10000)
    assert whole==state and points==[10000] and lane(board).target is None
    state,board=move(value,board,[1,2,3],aps=(100,40,100))
    assert lane(board).target=='2'


def test_qualification_replacement_changes_future_amount_without_resetting_retained_target():
    value=source(unlock=True)
    state,board=locked_before_new_lowest(value)
    qualified=copy.deepcopy(QUALIFICATIONS)
    qualified['1']['phase']=1
    changed=dorm.rebind(value,state,qualified,board)
    assert lane(changed).target=='2' and lane(changed).providers==lane(board).providers
    assert dorm.quote(value,state,qualified,changed)[1]['d']==('2',F(3,4))


@pytest.mark.parametrize('damage',[
    lambda raw:raw['d'].update(level=True),
    lambda raw:raw['d'].update(target=True),
    lambda raw:raw['d'].update(target='1'),
    lambda raw:raw['d'].update(target='003'),
    lambda raw:raw['d'].update(providers=[{}]),
    lambda raw:raw['d'].update(providers=['1','1']),
    lambda raw:raw['d'].update(positions=['1','1',None]),
])
def test_stored_state_types_membership_and_duplicates_are_strict(damage):
    value=source()
    state=frame({'d':[1,2,3]})
    board=dorm.initial(value,state,QUALIFICATIONS)
    raw=board.definition()
    damage(raw)
    known=dorm.members(value,state,QUALIFICATIONS)
    with pytest.raises(DomainError):
        dorm.unpack(value,raw,known)


def test_multiple_changed_destinations_require_and_replay_ordered_staff_sources():
    value=source(two=True)
    old=frame({'a':[3,1],'b':[2]},aps=(100,90,10))
    board=dorm.initial(value,old,QUALIFICATIONS)
    state=frame({'a':[2,1],'b':[3]},aps=(100,90,10))
    with pytest.raises(DomainError,match='多个宿舍'):
        dorm.rebind(value,state,QUALIFICATIONS,board)
    known=dorm.members(value,state,QUALIFICATIONS)
    steps=[{'source_slot':'a','layout':{'a':[2,1],'b':[]},'members':known},
        {'source_slot':'b','layout':{'a':[2,1],'b':[3]},'members':known}]
    result=dorm.rebind(value,state,QUALIFICATIONS,board,steps=steps)
    assert dict(result.lanes)['a'].providers==('1','2')
    assert dict(result.lanes)['a'].target=='2' and dict(result.lanes)['b'].target is None
    assert old==frame({'a':[3,1],'b':[2]},aps=(100,90,10))


def test_removed_dorm_room_does_not_leave_ghost_provider_or_target():
    value=source()
    board=dorm.initial(value,frame({'d':[2,1,3]}),QUALIFICATIONS)
    state=frame({})
    result=dorm.rebind(value,state,QUALIFICATIONS,board)
    assert result.lanes==() and dorm.quote(value,state,QUALIFICATIONS,result)==({}, {})
