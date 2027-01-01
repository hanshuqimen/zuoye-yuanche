import copy
from concurrent.futures import ThreadPoolExecutor

import pytest
from natural_building_fixture import command
from training_assist_player_fixture import assign, begin, clock, inspect, post, sql_rows
from worldly_player_fixture import world as make_world

from terralocal.server.domain import building_morale as morale
from terralocal.server.domain import building_worldly_adoption as adoption
from terralocal.server.domain import building_worldly_state as worldly
from terralocal.server.domain.errors import DomainError
from terralocal.server.persistence import models as m
from terralocal.server.protocol.delta import apply
from terralocal.server.services.runtime import Runtime


@pytest.fixture
def world(tmp_path):
    yield from make_world(tmp_path)


def central(world,key='worldly-control'):
    return post(world,'assignChar',{'roomSlotId':'central','charInstIdList':[
        world.ids['world_dusk'],world.ids['world_ling'],world.ids['world_chong']]},key)


def test_player_assignment_adopts_once_full_delta_exact_boundary_and_cold(world):
    before = world.runtime.sync(world.token)['user']
    previous = command(world.runtime,lambda ctx:[(row.id,copy.deepcopy(row.definition)) for row in ctx.rows(m.BuildingMoraleVersion)])
    response = central(world)
    assert response.status_code == 200,response.text
    after = world.runtime.sync(world.token)['user']
    assert apply(before,response.json()['playerDataDelta']) == after
    assert inspect(world).production['worldly_context'] == worldly.context(world.runtime.data)
    frozen = sql_rows(world.runtime)
    assert central(world).json() == response.json() and sql_rows(world.runtime) == frozen
    assert command(world.runtime,lambda ctx:[(row.id,row.definition) for row in ctx.rows(m.BuildingMoraleVersion)
        if row.id in {ident for ident,_ in previous}]) == previous
    clock(world,40)
    user = world.runtime.sync(world.token)['user']
    current = inspect(world)
    assert current.frame['workers'][str(world.ids['world_dusk'])]['ap'] == {'numerator':43179,'denominator':1}
    assert command(world.runtime,lambda ctx:morale.history(ctx)[0].definition['schema']) == worldly.TRAJECTORY_SCHEMA
    rows = sql_rows(world.runtime)
    cold = Runtime(world.runtime.settings,accepted_snapshot=world.runtime._natural_reference)
    try:
        assert cold.sync(world.token)['user'] == user and sql_rows(cold) == rows
    finally:
        cold.database.close()


def test_dorm_yu_recovers_naturally_using_stationed_sui_and_retains_global_binding(world):
    assert central(world).status_code == 200
    before = world.runtime.sync(world.token)['user']
    response = post(world,'assignChar',{'roomSlotId':'dorm_a','charInstIdList':[world.ids['world_yu']]},'yu-dorm')
    assert response.status_code == 200,response.text
    after = world.runtime.sync(world.token)['user']
    assert apply(before,response.json()['playerDataDelta']) == after
    clock(world,100)
    world.runtime.sync(world.token)
    current = inspect(world)
    assert current.frame['workers'][str(world.ids['world_yu'])]['ap']['numerator'] > 0
    assert current.production['worldly_context'] == worldly.context(world.runtime.data)


def test_late_adoption_error_rolls_back_all_SQL_and_same_key_retries(world,monkeypatch):
    before = sql_rows(world.runtime)
    original = adoption._append
    def fault(*args,**kwargs):
        original(*args,**kwargs)
        raise DomainError('WORLDLY_QA_LATE_FAILURE','Explicit late transaction failure',409)
    monkeypatch.setattr(adoption,'_append',fault)
    response = central(world,'retry-worldly')
    assert response.status_code == 409 and sql_rows(world.runtime) == before
    monkeypatch.setattr(adoption,'_append',original)
    assert central(world,'retry-worldly').status_code == 200


def test_concurrent_same_key_assignment_has_one_global_adoption(world):
    with ThreadPoolExecutor(max_workers=2) as pool:
        replies = list(pool.map(lambda _:central(world),range(2)))
    assert all(response.status_code == 200 for response in replies)
    assert replies[0].json() == replies[1].json()
    assert command(world.runtime,lambda ctx:sum('worldly' in row.definition['command'] for row in ctx.rows(m.BuildingMoraleVersion))) == 1


def test_global_adoption_and_shifts_preserve_an_existing_paid_ordinary_job(world):
    assert assign(world).status_code == 200 and begin(world).status_code == 200
    old = inspect(world)
    clock(world,50)
    assert central(world).status_code == 200
    changed = inspect(world)
    assert changed.jobs[0]['definition'] == old.jobs[0]['definition']
    assert changed.production['training_context']['station']['work']['remaining_work'] == {'numerator':195,'denominator':1}
    assert changed.production['worldly_context'] == worldly.context(world.runtime.data)
    clock(world,200)
    world.runtime.sync(world.token)
    done = inspect(world)
    assert done.completions == 1 and done.masteries[(1,'skill')] == 1
    assert (done.books,done.gold,done.material) == (old.books,old.gold,old.material)
