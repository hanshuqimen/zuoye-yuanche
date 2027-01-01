"""Authored whole Gnosis consumer through normal player transaction boundaries."""
import copy
from concurrent.futures import ThreadPoolExecutor

import pytest
from control_trade_fixture import values
from natural_building_fixture import command
from training_assist_player_fixture import assign, begin, clock, inspect, make_runtime, post, sql_rows

from terralocal.server.domain import building_control_group_state as groups
from terralocal.server.domain import building_control_trade_adoption as adoption
from terralocal.server.domain import building_control_trade_state as trade_source
from terralocal.server.domain import building_manufacture as manufacture
from terralocal.server.domain import building_morale as morale
from terralocal.server.domain import building_trading as trading
from terralocal.server.domain.errors import DomainError
from terralocal.server.persistence import models as m
from terralocal.server.protocol.delta import apply
from terralocal.server.services.runtime import Runtime


@pytest.fixture
def world(tmp_path):
    for current in make_runtime(tmp_path,values=values()):
        current.at=0
        def acquire(ctx):
            ids={}
            ctx.change_item('gold',1000)  # Explicit authored delivery material, no AP credit.
            for char in ('char_group_gnosis','char_group_karlan_peer'):
                op,_=ctx.acquire_operator(char)
                op.evolve_phase=2 if char=='char_group_gnosis' else 0
                ids[char]=op.id
            morale.refresh(ctx)
            return ids
        current.ids=command(current.runtime,acquire)
        yield current


def user(world):
    return world.runtime.sync(world.token)['user']


def advance(world,seconds):
    world.at+=seconds
    clock(world,world.at)


def rest(world):
    response=post(world,'assignChar',{'roomSlotId':'dorm_a','charInstIdList':list(world.ids.values())},'trade-source-rest')
    assert response.status_code==200,response.text
    advance(world,20000)
    user(world)


def central(world,key='trade-source-control'):
    return post(world,'assignChar',{'roomSlotId':'central','charInstIdList':[world.ids['char_group_gnosis']]},key)


def build_trade(world):
    before=user(world)
    response=post(world,'buildRoom',{'roomSlotId':'output_c','roomId':'TRADING'},'trade-source-build')
    assert response.status_code==200,response.text
    assert apply(before,response.json()['playerDataDelta'])==user(world)


def open_trade(world):
    command(world.runtime,lambda ctx:trading.initialize(ctx,'output_c','O_GOLD',enabled=True,
        reason='Authored explicit ordinary order declaration, not implicit natural source'))
    response=post(world,'assignChar',{'roomSlotId':'output_c','charInstIdList':[world.ids['char_group_karlan_peer']]},'trade-source-trader')
    assert response.status_code==200,response.text


def old_trade(world):
    build_trade(world)
    command(world.runtime,lambda ctx:manufacture.adopt(ctx,
        reason='Authored existing joint manufacturing source before old trading declaration'))
    command(world.runtime,lambda ctx:trading.adopt(ctx,{'output_c':{'strategy':'O_GOLD','enabled':True}},
        reason='Authored initialized old trade queue before whole control skill'))
    response=post(world,'assignChar',{'roomSlotId':'output_c','charInstIdList':[world.ids['char_group_karlan_peer']]},'trade-source-old-trader')
    assert response.status_code==200,response.text


def node(value):
    return value['building']['rooms']['TRADING']['output_c']


def test_control_before_trade_room_keeps_neutral_source_then_build_init_and_paid_training(world):
    rest(world)
    before=user(world)
    response=central(world)
    assert response.status_code==200,response.text
    assert apply(before,response.json()['playerDataDelta'])==user(world)
    current=inspect(world)
    assert current.production['control_trade_context']==trade_source.context(world.runtime.data)
    assert current.production['control_group_context']==groups.context(world.runtime.data)
    assert current.production['stations']=={} and current.production['enabled']=={}
    build_trade(world)
    neutral=inspect(world)
    assert neutral.production['stations']=={'output_c':None} and neutral.production['enabled']=={'output_c':False}
    open_trade(world)
    assert node(user(world))['buff']=={'speed':-.14,'limit':6}
    assert node(user(world))['stockLimit']==8
    assert assign(world).status_code==200 and begin(world).status_code==200
    advance(world,300)
    response=post(world,'completeUpgradeSpecialization',{},'trade-source-complete-M1')
    assert response.status_code==200,response.text
    done=inspect(world)
    assert done.masteries[(1,'skill')]==1 and done.completions==1
    assert done.production['control_trade_context']==current.production['control_trade_context']


def test_existing_order_progress_and_choices_survive_adoption_then_normal_delivery_and_cold(world):
    rest(world)
    old_trade(world)
    advance(world,100)
    user(world)
    old=inspect(world)
    before=user(world)
    response=central(world)
    assert response.status_code==200,response.text
    assert apply(before,response.json()['playerDataDelta'])==user(world)
    adopted=inspect(world)
    assert adopted.production['stations']==old.production['stations']
    assert {key:row['ap'] for key,row in adopted.frame['workers'].items()}=={
        key:row['ap'] for key,row in old.frame['workers'].items()}
    assert adopted.frame['workers'][str(world.ids['char_group_gnosis'])]['slot_id']=='central'
    assert node(user(world))['buff']=={'speed':-.14,'limit':6}
    advance(world,11000)
    before=user(world)
    stock=node(before)['stock']
    assert len(stock)>=1
    response=post(world,'deliveryOrder',{'slotId':'output_c','orderId':stock[0]['instId']},'trade-source-delivery')
    assert response.status_code==200,response.text
    expected=user(world)
    assert apply(before,response.json()['playerDataDelta'])==expected
    frozen=sql_rows(world.runtime)
    assert post(world,'deliveryOrder',{'slotId':'output_c','orderId':stock[0]['instId']},'trade-source-delivery').json()==response.json()
    assert sql_rows(world.runtime)==frozen
    cold=Runtime(world.runtime.settings,accepted_snapshot=world.runtime._natural_reference)
    try:
        assert cold.sync(world.token)['user']==expected and sql_rows(cold)==frozen
    finally:
        cold.database.close()


def test_in_place_phase_unlock_uses_old_inputs_and_preserves_initialized_orders(world):
    world.runtime.mutate(world.token,None,'trade-source-start-at-phase0','explicit-QA-qualification',{'phase':0},
        lambda ctx:setattr(ctx.operator(world.ids['char_group_gnosis']),'evolve_phase',0) or {})
    rest(world)
    old_trade(world)
    assert central(world).status_code==200
    advance(world,50)
    user(world)
    old=inspect(world)
    assert 'control_group_context' in old.production and 'control_trade_context' not in old.production
    response=world.runtime.mutate(world.token,None,'trade-source-phase-unlock','explicit-QA-qualification',{'phase':2},
        lambda ctx:setattr(ctx.operator(world.ids['char_group_gnosis']),'evolve_phase',2) or {})
    assert isinstance(response,dict)
    new=inspect(world)
    assert new.production['control_group_context']==old.production['control_group_context']
    assert new.production['stations']==old.production['stations'] and new.frame['workers']==old.frame['workers']
    assert node(user(world))['buff']=={'speed':-.14,'limit':6}
    assert command(world.runtime,lambda ctx:sum('control_trade' in row.definition['command'] for row in ctx.rows(m.BuildingMoraleVersion)))==1


def test_legacy_no_joint_qualification_unlock_binds_both_complete_sources(tmp_path):
    raw=values()
    raw['building_data']['chars']['char_group_gnosis']['buffChar'][0]['buffData'][0]['cond']['phase']=2
    for world in make_runtime(tmp_path,values=raw):
        world.at=0
        def acquire(ctx):
            op,_=ctx.acquire_operator('char_group_gnosis')
            morale.refresh(ctx)
            return {'char_group_gnosis':op.id}
        world.ids=command(world.runtime,acquire)
        rest(world)
        assert central(world).status_code==200
        old=inspect(world)
        assert old.production is None
        world.runtime.mutate(world.token,None,'trade-source-legacy-unlock','explicit-QA-qualification',{'phase':2},
            lambda ctx:setattr(ctx.operator(world.ids['char_group_gnosis']),'evolve_phase',2) or {})
        new=inspect(world)
        assert new.frame['workers']==old.frame['workers']
        assert new.production['control_group_context']==groups.context(world.runtime.data)
        assert new.production['control_trade_context']==trade_source.context(world.runtime.data)
        assert new.production['stations']=={} and new.production['enabled']=={}
        assert command(world.runtime,lambda ctx:morale.history(ctx)[0].definition['schema'])==trade_source.TRAJECTORY_SCHEMA


def test_late_whole_consumer_failure_rolls_back_all_SQL_and_original_key_retries(world,monkeypatch):
    rest(world)
    original=adoption._append
    def fault(*args,**kwargs):
        original(*args,**kwargs)
        raise DomainError('CONTROL_TRADE_QA_LATE','Authored whole trade source transaction fault',409)
    frozen=sql_rows(world.runtime)
    monkeypatch.setattr(adoption,'_append',fault)
    response=central(world,'trade-source-retry')
    assert response.status_code==409 and sql_rows(world.runtime)==frozen
    monkeypatch.setattr(adoption,'_append',original)
    assert central(world,'trade-source-retry').status_code==200


def test_concurrent_assignment_same_key_commits_one_whole_trade_boundary(world):
    rest(world)
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses=list(pool.map(lambda _:central(world),range(2)))
    assert all(response.status_code==200 for response in responses) and responses[0].json()==responses[1].json()
    assert command(world.runtime,lambda ctx:sum('control_trade' in row.definition['command'] for row in ctx.rows(m.BuildingMoraleVersion)))==1
    frozen=sql_rows(world.runtime)
    assert central(world).json()==responses[0].json() and sql_rows(world.runtime)==frozen


@pytest.mark.parametrize('damage',['trade-removed','group-removed','foreign'])
def test_cold_admission_rejects_missing_or_replaced_whole_source_without_repair(world,damage):
    from terralocal.server.domain import building_morale_cursor as cursor

    rest(world)
    assert central(world).status_code==200
    with world.runtime.database.transaction() as session:
        point=session.get(m.BuildingMoraleCursor,1)
        changed=copy.deepcopy(point.production)
        if damage=='foreign':
            changed['control_trade_context']['catalog_hash']='authored-replaced-source'
        else:
            changed.pop('control_trade_context' if damage=='trade-removed' else 'control_group_context')
        point.production=changed
        point.state_hash=cursor._hash({key:getattr(point,key) for key in (*cursor.FIELDS,'production')})
    world.runtime.database.close()
    frozen=sql_rows(world.runtime)
    with pytest.raises(ValueError):
        Runtime(world.runtime.settings,accepted_snapshot=world.runtime._natural_reference)
    assert sql_rows(world.runtime)==frozen
