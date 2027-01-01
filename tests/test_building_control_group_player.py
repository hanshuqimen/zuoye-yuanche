import copy
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction

import pytest
from control_group_fixture import values
from natural_building_fixture import command
from training_assist_player_fixture import assign, begin, clock, inspect, make_runtime, post, sql_rows

from terralocal.server.domain import building_control_group_adoption as adoption
from terralocal.server.domain import building_control_group_state as groups
from terralocal.server.domain import building_morale as morale
from terralocal.server.domain.errors import DomainError
from terralocal.server.persistence import models as m
from terralocal.server.protocol.delta import apply
from terralocal.server.services.runtime import Runtime


@pytest.fixture
def world(tmp_path):
    for current in make_runtime(tmp_path,values=values()):
        def acquire(ctx):
            ids={}
            for char in ('char_control_lgd1','char_control_lgd2','char_group_alter_a','char_group_alter_b','char_control_c'):
                op,_=ctx.acquire_operator(char)
                op.evolve_phase=2 if char=='char_control_c' else 0
                ids[char]=op.id
            morale.refresh(ctx)
            return ids
        current.ids=command(current.runtime,acquire)
        yield current


def rest(world,seconds=50):
    response=post(world,'assignChar',{'roomSlotId':'dorm_a','charInstIdList':list(world.ids.values())},'group-rest')
    assert response.status_code==200,response.text
    clock(world,seconds)
    world.runtime.sync(world.token)


def central(world,key='group-control'):
    return post(world,'assignChar',{'roomSlotId':'central','charInstIdList':list(world.ids.values())},key)


def test_normal_control_assignment_atomically_adopts_groups_and_aura_then_paid_M1_completes(world):
    rest(world)
    before=world.runtime.sync(world.token)['user']
    response=central(world)
    assert response.status_code==200,response.text
    assert apply(before,response.json()['playerDataDelta'])==world.runtime.sync(world.token)['user']
    opening=inspect(world)
    assert opening.production['control_group_context']==groups.context(world.runtime.data)
    assert 'control_training_context' in opening.production
    assert assign(world).status_code==200 and begin(world).status_code==200
    started=inspect(world)
    clock(world,1000)
    response=post(world,'completeUpgradeSpecialization',{},'group-complete')
    assert response.status_code==200,response.text
    completed=inspect(world)
    assert completed.masteries[(1,'skill')]==1 and completed.completions==1
    assert (completed.books,completed.material,completed.gold)==(opening.books-2,opening.material-1,opening.gold-20)
    assert completed.jobs[0]['definition']==started.jobs[0]['definition']


def test_mid_paid_v14_adoption_keeps_past_work_payment_and_changes_only_future_helper_deadline(world):
    rest(world)
    response=post(world,'assignChar',{'roomSlotId':'central','charInstIdList':[world.ids['char_control_c']]},'group-aura-first')
    assert response.status_code==200,response.text
    assert assign(world).status_code==200 and begin(world).status_code==200
    started=inspect(world)
    assert 'control_group_context' not in started.production
    clock(world,75)
    world.runtime.sync(world.token)
    before=inspect(world)
    assert Fraction(**before.frame['workers'][str(world.ids['char_control_c'])]['ap'])>0
    response=central(world)
    assert response.status_code==200,response.text
    changed=inspect(world)
    assert changed.production['training_context']['station']['work']==before.production['training_context']['station']['work']
    assert changed.jobs[0]['definition']==started.jobs[0]['definition'] and changed.jobs[0]['start_event_id']==started.jobs[0]['start_event_id']
    assert changed.jobs[0]['due_at']<before.jobs[0]['due_at']
    assert (changed.books,changed.material,changed.gold)==(started.books,started.material,started.gold)
    expected=world.runtime.sync(world.token)['user']
    frozen=sql_rows(world.runtime)
    reopened=Runtime(world.runtime.settings,accepted_snapshot=world.runtime._natural_reference)
    try:
        assert reopened.sync(world.token)['user']==expected and sql_rows(reopened)==frozen
    finally:
        reopened.database.close()


def test_late_source_failure_rolls_back_full_SQL_and_original_key_retries(world,monkeypatch):
    rest(world)
    original=adoption._append
    def fault(*args,**kwargs):
        original(*args,**kwargs)
        raise DomainError('CONTROL_GROUP_QA_LATE','Explicit group adoption transaction fault',409)
    frozen=sql_rows(world.runtime)
    monkeypatch.setattr(adoption,'_append',fault)
    response=central(world,'group-retry')
    assert response.status_code==409 and sql_rows(world.runtime)==frozen
    monkeypatch.setattr(adoption,'_append',original)
    assert central(world,'group-retry').status_code==200


def test_concurrent_same_key_adoption_records_one_group_boundary_and_one_paid_start(world):
    rest(world)
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses=list(pool.map(lambda _:central(world),range(2)))
    assert all(response.status_code==200 for response in responses)
    assert responses[0].json()==responses[1].json()
    assert command(world.runtime,lambda ctx:sum('control_groups' in row.definition['command'] for row in ctx.rows(m.BuildingMoraleVersion)))==1
    assert assign(world).status_code==200
    with ThreadPoolExecutor(max_workers=2) as pool:
        starts=list(pool.map(lambda _:begin(world),range(2)))
    assert all(response.status_code==200 for response in starts) and starts[0].json()==starts[1].json()
    assert inspect(world).starts==1


def test_legacy_base_only_current_qualification_unlock_adopts_old_inputs_before_new_effect(tmp_path):
    raw=values()
    raw['building_data']['chars']['char_control_lgd1']['buffChar'][0]['buffData'][0]['cond']['phase']=2
    for world in make_runtime(tmp_path,values=raw):
        def acquire(ctx):
            op,_=ctx.acquire_operator('char_control_lgd1')
            morale.refresh(ctx)
            return op.id
        ident=command(world.runtime,acquire)
        assert post(world,'assignChar',{'roomSlotId':'dorm_a','charInstIdList':[ident]},'group-locked-rest').status_code==200
        clock(world,50)
        world.runtime.sync(world.token)
        response=post(world,'assignChar',{'roomSlotId':'central','charInstIdList':[ident]},'group-locked-control')
        assert response.status_code==200,response.text
        old=command(world.runtime,lambda ctx:copy.deepcopy(ctx.session.get(m.BuildingMoraleCursor,1)))
        assert old.production is None
        def unlock(ctx):
            ctx.operator(ident).evolve_phase=2
            return {}
        world.runtime.mutate(world.token,None,'group-unlock','group-QA-qualification',{'QA':True},unlock)
        changed=command(world.runtime,lambda ctx:copy.deepcopy(ctx.session.get(m.BuildingMoraleCursor,1)))
        assert changed.frame['workers'][str(ident)]['ap']==old.frame['workers'][str(ident)]['ap']
        assert changed.production['control_group_context']==groups.context(world.runtime.data)
        assert command(world.runtime,lambda ctx:morale.history(ctx)[0].definition['schema'])==groups.TRAJECTORY_SCHEMA


@pytest.mark.parametrize('damage',['removed','foreign'])
def test_cold_admission_rejects_changed_group_source_without_repairing_SQL(world,damage):
    from terralocal.server.domain import building_morale_cursor as cursor

    rest(world)
    assert central(world).status_code==200 and assign(world).status_code==200 and begin(world).status_code==200
    with world.runtime.database.transaction() as session:
        point=session.get(m.BuildingMoraleCursor,1)
        updated=copy.deepcopy(point.production)
        if damage=='removed':
            updated.pop('control_group_context')
        else:
            updated['control_group_context']['catalog_hash']='explicit-other-group-source'
        point.production=updated
        point.state_hash=cursor._hash({key:getattr(point,key) for key in (*cursor.FIELDS,'production')})
    world.runtime.database.close()
    before=sql_rows(world.runtime)
    with pytest.raises(ValueError):
        Runtime(world.runtime.settings,accepted_snapshot=world.runtime._natural_reference)
    assert sql_rows(world.runtime)==before
