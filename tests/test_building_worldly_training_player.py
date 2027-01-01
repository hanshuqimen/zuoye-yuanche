import copy
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction
from types import SimpleNamespace

import pytest
from natural_building_fixture import command
from training_assist_player_fixture import assign, begin, clock, inspect, post, sql_rows
from worldly_player_fixture import tables as worldly_tables
from worldly_player_fixture import world as make_world

from terralocal.server.domain import building_morale as morale
from terralocal.server.domain import building_training_assist as assist
from terralocal.server.domain import building_training_journal as journal
from terralocal.server.domain import building_training_state as state
from terralocal.server.domain.context import Context
from terralocal.server.domain.errors import DomainError
from terralocal.server.persistence import models as m
from terralocal.server.protocol.delta import apply
from terralocal.server.services.runtime import Runtime


@pytest.fixture
def world(tmp_path):
    yield from make_world(tmp_path)


def ready(world):
    response = post(world,'assignChar',{'roomSlotId':'dorm_a','charInstIdList':[world.ids['world_yu']]},'worldly-train-rest')
    assert response.status_code == 200,response.text
    clock(world,1000)
    world.runtime.sync(world.token)
    response = post(world,'assignChar',{'roomSlotId':'central','charInstIdList':[
        world.ids['world_dusk'],world.ids['world_ling'],world.ids['world_chong']]},'worldly-train-control')
    assert response.status_code == 200,response.text


def test_normal_paid_v4_job_retimes_at_band_and_other_room_shift_then_completes_once(world):
    ready(world)
    before = world.runtime.sync(world.token)['user']
    response = assign(world,trainer=world.ids['world_yu'])
    assert response.status_code == 200,response.text
    after = world.runtime.sync(world.token)['user']
    assert apply(before,response.json()['playerDataDelta']) == after
    opening = inspect(world)
    assert opening.production['training_context']['schema'] == state.WORLDLY_SCHEMA
    before = after
    response = begin(world)
    assert response.status_code == 200,response.text
    start_response = response.json()
    after = world.runtime.sync(world.token)['user']
    assert apply(before,response.json()['playerDataDelta']) == after
    started = inspect(world)
    assert started.jobs[0]['definition']['assistance']['schema'] == journal.WORLDLY_JOB_SCHEMA
    assert (started.books,started.material,started.gold) == (opening.books-2,opening.material-1,opening.gold-20)
    clock(world,1050)
    world.runtime.sync(world.token)
    past = inspect(world)
    remaining = copy.deepcopy(past.production['training_context']['station']['work'])
    before = world.runtime.sync(world.token)['user']
    response = post(world,'assignChar',{'roomSlotId':'central','charInstIdList':[
        world.ids['world_dusk'],world.ids['world_chong']]},'worldly-reduce-points')
    assert response.status_code == 200,response.text
    after = world.runtime.sync(world.token)['user']
    assert apply(before,response.json()['playerDataDelta']) == after
    moved = inspect(world)
    assert moved.production['training_context']['station']['work'] == remaining
    assert moved.jobs[0]['due_at'] > past.jobs[0]['due_at']
    assert moved.jobs[0]['definition'] == started.jobs[0]['definition']
    due = moved.jobs[0]['due_at']
    with world.runtime.database.transaction(write=False) as session:
        ctx = Context(session,world.runtime.data,1)
        assert morale.history(ctx)[0].definition['schema'] == state.WORLDLY_TRAJECTORY_SCHEMA
    from training_assist_player_fixture import NOW

    clock(world,due-NOW)
    before = world.runtime.sync(world.token)['user']
    response = post(world,'completeUpgradeSpecialization',{},'worldly-complete')
    assert response.status_code == 200,response.text
    after = world.runtime.sync(world.token)['user']
    assert apply(before,response.json()['playerDataDelta']) == after
    done = inspect(world)
    assert done.masteries[(1,'skill')] == done.completions == 1
    assert (done.books,done.material,done.gold) == (started.books,started.material,started.gold)
    assert Fraction(**done.frame['workers'][str(world.ids['world_yu'])]['ap']) < Fraction(**opening.frame['workers'][str(world.ids['world_yu'])]['ap'])
    frozen = sql_rows(world.runtime)
    assert begin(world).json() == start_response
    assert sql_rows(world.runtime) == frozen


def test_mid_paid_ordinary_job_adopts_worldly_without_repaying_or_rewriting_start(world):
    ready(world)
    assert assign(world).status_code == 200 and begin(world).status_code == 200
    started = inspect(world)
    assert started.jobs[0]['definition']['assistance']['schema'] == journal.JOB_SCHEMA
    clock(world,1050)
    response = assign(world,trainer=world.ids['world_yu'],key='worldly-mid-paid')
    assert response.status_code == 200,response.text
    changed = inspect(world)
    assert changed.production['training_context']['station']['work']['remaining_work'] == {'numerator':195,'denominator':1}
    assert changed.jobs[0]['definition'] == started.jobs[0]['definition']
    assert changed.jobs[0]['start_event_id'] == started.jobs[0]['start_event_id']
    assert (changed.books,changed.material,changed.gold) == (started.books,started.material,started.gold)
    with world.runtime.database.transaction(write=False) as session:
        rows = session.query(m.TrainingAssistVersion).all()
        adopted = [row for row in rows if journal.operation(row)=='ENABLE_WORLDLY']
        assert len(adopted)==1 and adopted[0].origin=='ASSIGN'


@pytest.mark.parametrize('phase',['adoption','start'])
def test_late_v4_failure_rolls_back_every_SQL_row_and_original_key_retries(world,monkeypatch,phase):
    ready(world)
    if phase == 'start':
        assert assign(world,trainer=world.ids['world_yu']).status_code == 200
    before = sql_rows(world.runtime)
    original = assist.history
    def fault(ctx):
        result = original(ctx)
        if (phase=='adoption' and any(journal.operation(row)=='ENABLE_WORLDLY' for row in ctx.rows(m.TrainingAssistVersion))
                or phase=='start' and ctx.rows(m.TrainingJob)):
            raise DomainError('WORLDLY_TRAINING_QA_LATE','Explicit late Worldly transaction failure',409)
        return result
    monkeypatch.setattr(assist,'history',fault)
    def operation():
        return assign(world,trainer=world.ids['world_yu'],key='worldly-late') if phase=='adoption' else begin(world,key='worldly-late')
    response = operation()
    assert response.status_code == 409 and sql_rows(world.runtime) == before
    monkeypatch.setattr(assist,'history',original)
    assert operation().status_code == 200


@pytest.mark.parametrize('same_key',[True,False])
def test_concurrent_worldly_start_pays_once(world,same_key):
    ready(world)
    assert assign(world,trainer=world.ids['world_yu']).status_code == 200
    opening = inspect(world)
    keys = ['worldly-concurrent','worldly-concurrent' if same_key else 'worldly-concurrent-other']
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda key:begin(world,key=key),keys))
    assert sorted(response.status_code for response in responses) == ([200,200] if same_key else [200,409])
    current = inspect(world)
    assert current.starts == len(current.jobs) == 1
    assert (current.books,current.material,current.gold) == (opening.books-2,opening.material-1,opening.gold-20)


def test_v4_cold_reopen_preserves_whole_player_and_paid_job(world):
    ready(world)
    assert assign(world,trainer=world.ids['world_yu']).status_code == 200
    assert begin(world).status_code == 200
    clock(world,1050)
    expected = world.runtime.sync(world.token)['user']
    before = sql_rows(world.runtime)
    cold = Runtime(world.runtime.settings,accepted_snapshot=world.runtime._natural_reference)
    try:
        assert cold.sync(world.token)['user'] == expected and sql_rows(cold) == before
    finally:
        cold.database.close()


def test_qualification_unlock_adopts_old_inputs_before_applying_new_worldly_effect(world):
    def initial(ctx):
        ctx.operator(world.ids['world_yu']).evolve_phase = 1
        morale.refresh(ctx)
    command(world.runtime,initial)
    assert assign(world,trainer=world.ids['world_yu']).status_code == 200
    assert begin(world).status_code == 200
    old = inspect(world)
    assert old.production['training_context']['schema'] == state.SCHEMA
    clock(world,50)
    world.runtime.sync(world.token)
    before = inspect(world)
    def unlock(ctx):
        ctx.operator(world.ids['world_yu']).evolve_phase = 2
        morale.refresh(ctx)
        return {}
    response = world.runtime.mutate(world.token,None,'worldly-unlock','explicit-QA-qualification',{},unlock,account_scoped=True)
    after = inspect(world)
    assert after.production['training_context']['schema'] == state.WORLDLY_SCHEMA
    assert after.production['training_context']['station']['work'] == before.production['training_context']['station']['work']
    assert after.jobs[0]['definition'] == old.jobs[0]['definition']
    assert 'playerDataDelta' in response


@pytest.mark.parametrize('damage',['missing','forged'])
def test_paid_boundary_itself_requires_complete_global_source_even_without_full_morale_replay(world,damage):
    ready(world)
    assert assign(world,trainer=world.ids['world_yu']).status_code == 200
    with world.runtime.database.transaction(write=False) as session:
        row = session.query(m.TrainingAssistVersion).order_by(m.TrainingAssistVersion.sequence.desc()).first()
        after = session.get(m.BuildingMoraleVersion,row.definition['after_morale_id'])
        forged = SimpleNamespace(**{column.name:copy.deepcopy(getattr(after,column.name)) for column in m.BuildingMoraleVersion.__table__.columns})
        if damage=='missing':
            forged.definition['production'].pop('worldly_context')
        else:
            forged.definition['production']['worldly_context']['data_hash'] = 'other'
        def get(model,ident):
            return forged if model is m.BuildingMoraleVersion and ident==after.id else session.get(model,ident)
        with pytest.raises(DomainError):
            journal.validate_version(world.runtime.data,row,get)


def test_v4_switches_back_to_group_and_carry_without_losing_work_or_accumulating_for_yu(tmp_path):
    from training_carry_fixture import TEXT as CARRY_TEXT
    from training_group_clock_fixture import TEXT as GROUP_TEXT

    from terralocal.server.domain import building_training as training
    from terralocal.server.domain import building_training_clock as clock_source

    values = worldly_tables()
    building = values['building_data']
    building['buffs']['interop-carry'] = {**copy.deepcopy(building['buffs']['training-helper']),
        'buffId':'interop-carry','description':CARRY_TEXT,'efficiency':0}
    building['chars']['char_other']['buffChar'].append({'buffData':[{'buffId':'interop-carry','cond':{'phase':0,'level':1}}]})
    building['buffs']['interop-group'] = {**copy.deepcopy(building['buffs']['training-helper']),
        'buffId':'interop-group','description':GROUP_TEXT,'efficiency':0}
    building['chars']['char_staff_third']['buffChar'] = [{'buffData':[{'buffId':'interop-group','cond':{'phase':0,'level':1}}]}]
    values['character_table']['char_staff_third'].update(name='交互导师',isNotObtainable=False)
    values['gamedata_const']['termDescriptionDict']['authored.group'] = {
        'termId':'authored.group','termName':'同伴','description':'包含以下干员\n交互导师、年'}
    for fresh in make_world(tmp_path,values=values):
        group_id = command(fresh.runtime,lambda ctx:ctx.acquire_operator('char_staff_third')[0].id)
        assert post(fresh,'assignChar',{'roomSlotId':'dorm_a','charInstIdList':[fresh.ids['world_yu'],group_id]},'interop-rest').status_code==200
        clock(fresh,1000)
        fresh.runtime.sync(fresh.token)
        assert assign(fresh,trainer=group_id).status_code==200 and begin(fresh).status_code==200
        started = inspect(fresh)
        clock(fresh,1050)
        fresh.runtime.sync(fresh.token)
        old_work = inspect(fresh).production['training_context']['station']['work']
        for trainer,key in [(fresh.ids['world_yu'],'interop-yu'),(2,'interop-carry')]:
            response = assign(fresh,trainer=trainer,key=key)
            assert response.status_code==200,response.text
            assert inspect(fresh).production['training_context']['station']['work']==old_work
        carrying = inspect(fresh)
        assert carrying.production['training_context']['station']['carry']['pair'] is not None
        clock(fresh,1070)
        fresh.runtime.sync(fresh.token)
        running = inspect(fresh)
        assert running.production['training_context']['station']['carry']['elapsed']=={'numerator':20,'denominator':1}
        work = copy.deepcopy(running.production['training_context']['station']['work'])
        assert assign(fresh,trainer=fresh.ids['world_yu'],key='interop-yu-again').status_code==200
        assert assign(fresh,trainer=group_id,key='interop-group-again').status_code==200
        changed = inspect(fresh)
        station = changed.production['training_context']['station']
        assert changed.production['training_context']['schema']==state.WORLDLY_SCHEMA
        assert station['groups'] is True and station['carry']['pair'] is None
        assert station['carry']['elapsed']=={'numerator':0,'denominator':1} and station['work']==work
        assert changed.jobs[0]['definition']==started.jobs[0]['definition']
        assert (changed.books,changed.material,changed.gold)==(started.books,started.material,started.gold)
        def view(ctx):
            last,root = morale.history(ctx)
            point,frame = assist.cursor.read(ctx,last,root)
            current = state._station(point.production['training_context']['station'],data=ctx.data)
            qualified = {ident:{key:row[key] for key in ('phase','level')}
                for ident,row in point.production['skill_context']['qualifications'].items()}
            quote = clock_source.terms(ctx.data,frame,qualified,current)
            assert training.history(ctx)[1][0].definition==started.jobs[0]['definition']
            return quote.additional_ap_per_hour,assist.view(ctx).speed
        assert command(fresh.runtime,view)==(0,Fraction(23,20))
