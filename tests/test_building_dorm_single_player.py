"""Normal dorm placement, exact persisted locks, HTTP deltas and restart."""
import copy
from concurrent.futures import ThreadPoolExecutor

import pytest
from natural_building_fixture import command
from training_assist_player_fixture import clock, make_runtime, post, sql_rows, tables

from terralocal.server.domain import building_dorm_single_adoption as adoption
from terralocal.server.domain import building_morale as morale
from terralocal.server.domain import building_morale_cursor as cursor
from terralocal.server.domain.errors import DomainError
from terralocal.server.persistence import models as m
from terralocal.server.protocol.delta import apply
from terralocal.server.services.runtime import Runtime

SINGLE = 'authored-single-own'
TEXT = ('进驻宿舍时，使该宿舍内除自身以外心情未满的某个干员每小时恢复+0.5（同种效果取最高）'
    '；同时自身心情每小时恢复+0.25')


def values(*,unlock=1):
    value=tables()
    value['building_data']['buffs'][SINGLE]={'buffId':SINGLE,'buffName':'Authored whole dormant recovery',
        'roomType':'DORMITORY','buffCategory':'RECOVERY','description':TEXT,'efficiency':0,'targets':[]}
    value['building_data']['chars']['char_other']['buffChar'].append(
        {'buffData':[{'buffId':SINGLE,'cond':{'phase':0,'level':unlock}}]})
    return value


@pytest.fixture
def world(tmp_path):
    for current in make_runtime(tmp_path,values=values(),balances={'1':1000,'2':2000,'3':1000}):
        yield current


def user(world):
    return world.runtime.sync(world.token)['user']


def test_first_dorm_player_assignment_adopts_v17_without_refill_and_has_complete_delta(world):
    before=user(world)
    old=command(world.runtime,lambda ctx:[(row.id,copy.deepcopy(row.definition)) for row in ctx.rows(m.BuildingMoraleVersion)])
    response=post(world,'assignChar',{'roomSlotId':'dorm_a','charInstIdList':[1,2,3]},'dorm-v17-first')
    assert response.status_code==200,response.text
    after=user(world)
    assert apply(before,response.json()['playerDataDelta'])==after
    assert {key:after['building']['chars'][key]['ap'] for key in ('1','2','3')}=={'1':1000,'2':2000,'3':1000}
    single=after['building']['rooms']['DORMITORY']['dorm_a']['buff']['apCost']['single']
    assert single=={'target':'1','value':1}
    latest=command(world.runtime,lambda ctx:morale.history(ctx)[0])
    assert latest.definition['schema']=='building-production-morale-v17'
    assert command(world.runtime,lambda ctx:[(row.id,row.definition) for row in ctx.rows(m.BuildingMoraleVersion)
        if row.id in {ident for ident,_ in old}])==old
    frozen=sql_rows(world.runtime)
    assert post(world,'assignChar',{'roomSlotId':'dorm_a','charInstIdList':[1,2,3]},'dorm-v17-first').json()==response.json()
    assert sql_rows(world.runtime)==frozen


def test_target_position_is_persisted_and_survives_server_restart(world):
    response=post(world,'assignChar',{'roomSlotId':'dorm_a','charInstIdList':[1,2]},'dorm-v17-pair')
    assert response.status_code==200,response.text
    response=post(world,'assignChar',{'roomSlotId':'dorm_a','charInstIdList':[1,2,3]},'dorm-v17-later')
    assert response.status_code==200,response.text
    clock(world,10)
    after=user(world)
    assert after['building']['rooms']['DORMITORY']['dorm_a']['buff']['apCost']['single']['target']=='1'
    assert after['building']['chars']['1']['ap']>after['building']['chars']['3']['ap']
    frozen=sql_rows(world.runtime)
    cold=Runtime(world.runtime.settings,accepted_snapshot=world.runtime._natural_reference)
    try:
        assert cold.sync(world.token)['user']==after and sql_rows(cold)==frozen
    finally:
        cold.database.close()


def test_late_adoption_failure_rolls_back_full_save_and_same_key_retries_once(world,monkeypatch):
    frozen=sql_rows(world.runtime)
    original=adoption._append
    def fault(*args,**kwargs):
        original(*args,**kwargs)
        raise DomainError('AUTHORED_DORM_LATE','Explicit late dormant-source failure',409)
    monkeypatch.setattr(adoption,'_append',fault)
    response=post(world,'assignChar',{'roomSlotId':'dorm_a','charInstIdList':[1,2]},'dorm-v17-rollback')
    assert response.status_code==409,response.text
    assert sql_rows(world.runtime)==frozen
    monkeypatch.setattr(adoption,'_append',original)
    before=user(world)
    response=post(world,'assignChar',{'roomSlotId':'dorm_a','charInstIdList':[1,2]},'dorm-v17-rollback')
    assert response.status_code==200,response.text
    assert apply(before,response.json()['playerDataDelta'])==user(world)
    versions=command(world.runtime,lambda ctx:ctx.rows(m.BuildingMoraleVersion))
    assert sum('dorm_single' in row.definition['command'] for row in versions)==1


def test_learning_whole_dorm_rule_in_place_binds_old_AP_before_future_recovery(tmp_path):
    for world in make_runtime(tmp_path,values=values(unlock=3),balances={'1':1000,'2':2000,'3':1000}):
        response=post(world,'assignChar',{'roomSlotId':'dorm_a','charInstIdList':[1,2]},'dorm-v17-pre-unlock')
        assert response.status_code==200,response.text
        before=user(world)
        def learn(ctx):
            ctx.operator(2).level=3
            ctx.session.flush()
            morale.refresh(ctx)
        command(world.runtime,learn)
        after=user(world)
        assert after['building']['chars']['1']['ap']==before['building']['chars']['1']['ap']
        assert after['building']['chars']['2']['ap']==before['building']['chars']['2']['ap']
        assert after['building']['rooms']['DORMITORY']['dorm_a']['buff']['apCost']['single']['target']=='1'


def test_recomputed_observation_summary_does_not_authorize_a_different_locked_target(world):
    assert post(world,'assignChar',{'roomSlotId':'dorm_a','charInstIdList':[1,2]},'dorm-lock-original').status_code==200
    assert post(world,'assignChar',{'roomSlotId':'dorm_a','charInstIdList':[1,2,3]},'dorm-lock-later').status_code==200
    clock(world,10)
    assert user(world)['building']['rooms']['DORMITORY']['dorm_a']['buff']['apCost']['single']['target']=='1'
    def damage(ctx):
        row=ctx.session.get(m.BuildingMoraleCursor,1)
        value=copy.deepcopy(row.production)
        value['dorm_single_context']['rooms']['dorm_a']['target']='3'
        row.production=value
        row.state_hash=cursor._hash({key:getattr(row,key) for key in (*cursor.FIELDS,'production')})
    command(world.runtime,damage)
    frozen=sql_rows(world.runtime)
    with pytest.raises(DomainError):
        user(world)
    assert sql_rows(world.runtime)==frozen
    with pytest.raises(ValueError):
        Runtime(world.runtime.settings,accepted_snapshot=world.runtime._natural_reference)
    assert sql_rows(world.runtime)==frozen


def test_concurrent_same_key_creates_one_source_and_one_placement_boundary(world):
    body={'roomSlotId':'dorm_a','charInstIdList':[1,2,3]}
    with ThreadPoolExecutor(max_workers=2) as pool:
        replies=list(pool.map(lambda _:post(world,'assignChar',body,'dorm-concurrent-one-key'),range(2)))
    assert all(reply.status_code==200 for reply in replies)
    assert replies[0].json()==replies[1].json()
    versions=command(world.runtime,lambda ctx:ctx.rows(m.BuildingMoraleVersion))
    assert sum('dorm_single' in row.definition['command'] for row in versions)==1
    assert user(world)['building']['rooms']['DORMITORY']['dorm_a']['buff']['apCost']['single']['target']=='1'


def test_coalesced_multiple_dorm_assignments_replay_the_actual_staff_versions(tmp_path):
    from workshop_environment_fixture import make_room
    from workshop_environment_fixture import tables as room_tables

    from terralocal.server.domain import building_staffing as staffing

    raw=room_tables(rule=None)
    raw['building_data']['buffs'][SINGLE]={'buffId':SINGLE,'buffName':'Authored whole dormant recovery',
        'roomType':'DORMITORY','buffCategory':'RECOVERY','description':TEXT,'efficiency':0,'targets':[]}
    raw['building_data']['chars']['char_staff_third']['buffChar']=[
        {'buffData':[{'buffId':SINGLE,'cond':{'phase':0,'level':1}}]}]
    for world in make_room(tmp_path,values=raw,adopted=False,environment=False,staffed=False,dorm_ap=(0,)):
        response=world.client.post('/building/assignChar',json={'roomSlotId':'dorm_a','charInstIdList':[2,3]},
            headers={'secret':world.token,'seqnum':'dorm-coalesced-adopt'})
        assert response.status_code==200,response.text
        before=command(world.runtime,lambda ctx:morale.history(ctx)[0].definition['bindings']['staff_cut'])
        def move(ctx):
            staffing.assign(ctx,'dorm_b',[2])
            staffing.assign(ctx,'dorm_a',[1,3])
            morale.refresh(ctx)
        command(world.runtime,move)
        latest=command(world.runtime,lambda ctx:morale.history(ctx)[0])
        assert latest.definition['bindings']['staff_cut']==before+2
        rooms=latest.definition['production']['dorm_single_context']['rooms']
        assert rooms['dorm_a']['providers']==['3'] and rooms['dorm_a']['target']=='1'
        assert rooms['dorm_b']['providers']==[] and rooms['dorm_b']['target'] is None
