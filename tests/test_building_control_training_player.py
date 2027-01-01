import copy
from concurrent.futures import ThreadPoolExecutor

import pytest
from control_training_fixture import values
from natural_building_fixture import command
from training_assist_player_fixture import SLOT, assign, begin, clock, inspect, make_runtime, post, sql_rows

from terralocal.server.domain import building_control_training_adoption as adoption
from terralocal.server.domain import building_control_training_state as aura
from terralocal.server.domain import building_morale as morale
from terralocal.server.domain.errors import DomainError
from terralocal.server.persistence import models as m
from terralocal.server.protocol.delta import apply
from terralocal.server.services.runtime import Runtime


@pytest.fixture
def world(tmp_path):
    for current in make_runtime(tmp_path,values=values()):
        def acquire(ctx):
            result = {}
            for char in ('char_control_a','char_control_b','char_control_c','char_control_lgd1'):
                op,_ = ctx.acquire_operator(char)
                op.evolve_phase = 2 if char=='char_control_c' else 0
                result[char] = op.id
            morale.refresh(ctx)
            return result
        current.ids = command(current.runtime,acquire)
        yield current


def rest(world):
    response = post(world,'assignChar',{'roomSlotId':'dorm_a','charInstIdList':list(world.ids.values())},'control-aura-rest')
    assert response.status_code==200,response.text
    clock(world,3600)
    world.runtime.sync(world.token)


def central(world,key='control-aura-central'):
    return post(world,'assignChar',{'roomSlotId':'central','charInstIdList':list(world.ids.values())},key)


def test_normal_control_assignment_adopts_from_base_only_and_paid_job_completes_with_one_highest_offer(world):
    rest(world)
    before = world.runtime.sync(world.token)['user']
    response = central(world)
    assert response.status_code==200,response.text
    after = world.runtime.sync(world.token)['user']
    assert apply(before,response.json()['playerDataDelta'])==after
    opening = inspect(world)
    assert opening.production['control_training_context']==aura.context(world.runtime.data)
    assert command(world.runtime,lambda ctx:morale.history(ctx)[0].definition['schema'])==aura.TRAJECTORY_SCHEMA
    assert assign(world).status_code==200
    before = world.runtime.sync(world.token)['user']
    response = begin(world)
    assert response.status_code==200,response.text
    after = world.runtime.sync(world.token)['user']
    assert apply(before,response.json()['playerDataDelta'])==after
    started = inspect(world)
    from training_assist_player_fixture import NOW

    assert started.jobs[0]['due_at']==NOW+3600+193  # ceil(260/(1+.05+.25+.05)).
    assert (started.books,started.material,started.gold)==(opening.books-2,opening.material-1,opening.gold-20)
    clock(world,3793)
    response = post(world,'completeUpgradeSpecialization',{},'control-aura-complete')
    assert response.status_code==200,response.text
    done = inspect(world)
    assert done.completions==1 and done.masteries[(1,'skill')]==1
    assert done.production['control_training_context']==opening.production['control_training_context']


def test_mid_paid_job_adoption_retains_past_work_original_receipt_and_cold_player(world):
    rest(world)
    assert assign(world).status_code==200 and begin(world).status_code==200
    started = inspect(world)
    clock(world,3650)
    world.runtime.sync(world.token)
    before = inspect(world)
    assert central(world).status_code==200
    changed = inspect(world)
    assert changed.production['training_context']['station']['work']==before.production['training_context']['station']['work']
    assert changed.jobs[0]['definition']==started.jobs[0]['definition']
    assert changed.jobs[0]['start_event_id']==started.jobs[0]['start_event_id']
    assert changed.jobs[0]['due_at'] < before.jobs[0]['due_at']
    expected = world.runtime.sync(world.token)['user']
    frozen = sql_rows(world.runtime)
    cold = Runtime(world.runtime.settings,accepted_snapshot=world.runtime._natural_reference)
    try:
        assert cold.sync(world.token)['user']==expected and sql_rows(cold)==frozen
    finally:
        cold.database.close()


def test_legacy_no_helper_job_is_adopted_at_zero_time_and_gets_only_future_control_speed(world):
    # Do not assign a helper: this starts the existing legacy job before any
    # joint training consumer. The new source must explicitly wrap that job.
    rest(world)
    assert assign(world,trainer=-1).status_code==200 and begin(world).status_code==200
    old = command(world.runtime,lambda ctx:copy.deepcopy(ctx.rows(m.TrainingJob)[0].definition))
    clock(world,3650)
    world.runtime.sync(world.token)
    response = central(world)
    assert response.status_code==200,response.text
    current = inspect(world)
    assert current.jobs[0]['definition']==old and 'assistance' not in old
    assert current.production['training_context']['station']['work']['remaining_work']=={'numerator':210,'denominator':1}
    from training_assist_player_fixture import NOW

    assert current.jobs[0]['due_at']==NOW+3850


def test_late_aura_adoption_failure_rolls_back_all_rows_and_same_key_can_retry(world,monkeypatch):
    rest(world)
    before = sql_rows(world.runtime)
    original = adoption._append
    def fault(*args,**kwargs):
        original(*args,**kwargs)
        raise DomainError('CONTROL_TRAINING_QA_LATE','Explicit late aura transaction fault',409)
    monkeypatch.setattr(adoption,'_append',fault)
    response = central(world,'control-aura-retry')
    assert response.status_code==409 and sql_rows(world.runtime)==before
    monkeypatch.setattr(adoption,'_append',original)
    assert central(world,'control-aura-retry').status_code==200


def test_concurrent_control_adoption_same_key_has_one_source_boundary(world):
    rest(world)
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda _:central(world),range(2)))
    assert all(response.status_code==200 for response in responses)
    assert responses[0].json()==responses[1].json()
    assert command(world.runtime,lambda ctx:sum('control_training' in row.definition['command'] for row in ctx.rows(m.BuildingMoraleVersion)))==1
    frozen = sql_rows(world.runtime)
    assert central(world).json()==responses[0].json() and sql_rows(world.runtime)==frozen


def test_running_helper_removed_keeps_control_bonus_and_paid_work(world):
    rest(world)
    assert central(world).status_code==200 and assign(world).status_code==200 and begin(world).status_code==200
    clock(world,3650)
    world.runtime.sync(world.token)
    before = inspect(world)
    response = post(world,'assignChar',{'roomSlotId':SLOT,'charInstIdList':[-1,1]},'control-remove-helper')
    assert response.status_code==200,response.text
    current = inspect(world)
    assert current.production['training_context']['station']['work']==before.production['training_context']['station']['work']
    assert current.jobs[0]['due_at'] > before.jobs[0]['due_at']
    user = world.runtime.sync(world.token)['user']
    assert user['building']['rooms']['TRAINING'][SLOT]['trainee']['speed']==1.05


def test_control_adopted_before_training_room_binds_future_no_helper_start(tmp_path):
    from types import SimpleNamespace

    from fastapi.testclient import TestClient
    from natural_building_fixture import start

    from terralocal.server.domain import building_construction as construction
    from terralocal.server.main import create_game_app

    runtime = start(tmp_path,values())
    def prepare(ctx):
        teacher,_ = ctx.acquire_operator('char_control_a')
        for ident,item in ctx.data.table('item_table')['items'].items():
            if item['itemType'] in {'MATERIAL','GOLD'}:
                ctx.change_item(ident,100000 if ident=='4001' else 1000)
        ctx.operator(1).evolve_phase,ctx.operator(1).skill_level = 2,7
        placements = {'central':{'room_id':'CONTROL','level':3},'output_a':{'room_id':'POWER','level':3},
            'function_b':{'room_id':'HIRE','level':1},'dorm_a':{'room_id':'DORMITORY','level':1}}
        construction.prepare(ctx,list(runtime.construction_catalog.slot_ids),placements,
            labor_value=runtime.construction_catalog.capacity(runtime.construction_catalog.slot_ids),reason='Explicit early aura before training construction')
        morale.prepare(ctx,{str(op.id):10000 for op in ctx.rows(m.Operator)},
            {'central':'WORKING','output_a':'WORKING','function_b':'STOPPED','dorm_a':'REST'},reason='Explicit first QA AP only')
        return teacher.id
    try:
        teacher = command(runtime,prepare)
        with TestClient(create_game_app(runtime)) as client:
            fresh = SimpleNamespace(runtime=runtime,client=client,token=runtime._test_token)
            response = post(fresh,'assignChar',{'roomSlotId':'central','charInstIdList':[teacher]},'aura-before-room')
            assert response.status_code==200,response.text
            assert command(runtime,lambda ctx:ctx.rows(m.TrainingAssistVersion))==[]
            # Use the ordinary transaction boundary: direct Context calls omit
            # Runtime's final AP/input refresh after the room is constructed.
            before = runtime.sync(fresh.token)['user']
            response = post(fresh,'buildRoom',{'roomSlotId':SLOT,'roomId':'TRAINING'},'aura-then-build-room')
            assert response.status_code==200,response.text
            assert apply(before,response.json()['playerDataDelta'])==runtime.sync(fresh.token)['user']
            response = assign(fresh,trainer=-1)
            assert response.status_code==200,response.text
            response = begin(fresh)
            assert response.status_code==200,response.text
            current = inspect(fresh)
            from training_assist_player_fixture import NOW

            assert current.jobs[0]['due_at']==NOW+248
            assert current.production['control_training_context']==aura.context(runtime.data)
            assert current.production['training_context']['station']['trainer_id'] is None
            assert runtime.sync(fresh.token)['user']['building']['rooms']['TRAINING'][SLOT]['trainee']['speed']==1.05
    finally:
        runtime.database.close()


@pytest.mark.parametrize('damage',['removed_source','foreign_source'])
def test_cold_admission_refuses_removed_or_foreign_aura_without_repairing_rows(world,damage):
    from terralocal.server.domain import building_morale_cursor as cursor

    rest(world)
    assert central(world).status_code==200 and assign(world).status_code==200 and begin(world).status_code==200
    with world.runtime.database.transaction() as session:
        point = session.get(m.BuildingMoraleCursor,1)
        changed = copy.deepcopy(point.production)
        if damage=='removed_source':
            changed.pop('control_training_context')
        else:
            changed['control_training_context']['catalog_hash'] = 'explicit-other-aura-source'
        point.production = changed
        point.state_hash = cursor._hash({key:getattr(point,key) for key in (*cursor.FIELDS,'production')})
    world.runtime.database.close()
    before = sql_rows(world.runtime)
    with pytest.raises(ValueError):
        Runtime(world.runtime.settings,accepted_snapshot=world.runtime._natural_reference)
    assert sql_rows(world.runtime)==before
