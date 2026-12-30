"""SQLite persistence and admission reject forged, rehashed carry state."""
import copy
import shutil
from types import SimpleNamespace
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from training_assist_player_fixture import assign, begin, clock, inspect, sql_rows
from training_carry_player_fixture import meter
from training_carry_player_fixture import world as make_world

from terralocal.config import Settings
from terralocal.server.domain import building_morale_cursor as cursor
from terralocal.server.domain import building_training_journal as journal
from terralocal.server.gamedata.accepted_data import AcceptedDataSnapshot
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.services.runtime import Runtime


@pytest.fixture
def world(tmp_path):
    yield from make_world(tmp_path)


def ready_next(world):
    assert assign(world).status_code == 200 and begin(world).status_code == 200
    clock(world, 27429)
    world.runtime.sync(world.token)
    assert begin(world, key='second-for-recovery').status_code == 200
    clock(world, 27430)
    return world.runtime.sync(world.token)['user']


@pytest.mark.parametrize('local_copy', [False, True])
def test_paid_credit_AP_whole_user_and_next_completion_survive_SQL_recovery(world, tmp_path, local_copy):
    expected_user = ready_next(world)
    expected = inspect(world)
    if local_copy:
        target = tmp_path/'new-local-SQL-copy'
        target.mkdir()
        world.runtime.database.backup(target/'terralocal.sqlite3')
        shutil.copytree(world.runtime.settings.data_dir/'cache', target/'cache')
        identity = world.runtime.settings.gamedata_hash
        settings = Settings(data_dir=target, gamedata_hash=identity, tls=False)
        accepted = AcceptedDataSnapshot(target/'cache'/identity,
            world.runtime.settings.data_dir/'cache'/identity, expected_hash=identity)
    else:
        settings, accepted = world.runtime.settings, world.runtime._natural_reference
        world.runtime.database.close()
    reopened = Runtime(settings, accepted_snapshot=accepted)
    try:
        with TestClient(create_game_app(reopened)) as client:
            fresh = SimpleNamespace(runtime=reopened, client=client, token=world.token)
            assert reopened.sync(world.token)['user'] == expected_user
            restored = inspect(fresh)
            assert restored.jobs == expected.jobs and restored.frame == expected.frame
            assert restored.production == expected.production and meter(restored) == meter(expected)
            clock(fresh, 54858)
            reopened.sync(fresh.token)
            done = inspect(fresh)
            assert done.masteries[(1, 'skill')] == 2 and done.completions == 2
            assert (done.books, done.material, done.gold) == (expected.books, expected.material, expected.gold)
    finally:
        reopened.database.close()


@pytest.mark.parametrize('damage', ['elapsed', 'credit', 'job', 'downgrade'])
def test_forged_well_typed_cursor_with_recomputed_wrapper_is_rejected_without_SQL_writes(world, damage):
    ready_next(world)
    with world.runtime.database.transaction() as session:
        point = session.get(m.BuildingMoraleCursor, 1)
        value = copy.deepcopy(point.production)
        context = value['training_context']
        meter = context['station']['carry']
        if damage == 'elapsed':
            meter['elapsed']['numerator'] += 1
        elif damage == 'credit':
            meter['initial_credit']['numerator'] = 0
            meter['credit_rule_id'] = None
        elif damage == 'job':
            meter['lesson']['job_id'] = str(UUID(int=900))
        else:
            context['schema'] = 'building-training-consumer-inputs-v1'
            context.pop('carry_catalog_hash')
            context['station']['schema'] = 'building-training-joint-work-v1'
            context['station'].pop('carry')
        point.production = value
        point.state_hash = cursor._hash({key: getattr(point, key) for key in (*cursor.FIELDS, 'production')})
    before = sql_rows(world.runtime)
    settings, accepted = world.runtime.settings, world.runtime._natural_reference
    world.runtime.database.close()
    with pytest.raises((ValueError, RuntimeError)):
        Runtime(settings, accepted_snapshot=accepted)
    assert sql_rows(world.runtime) == before


@pytest.mark.parametrize('operation', [['START'], 'ASSIGN'])
def test_rehashed_boundary_cannot_relabel_a_credit_start_as_assignment(world, operation):
    ready_next(world)
    with world.runtime.database.transaction() as session:
        row = session.query(m.TrainingAssistVersion).order_by(m.TrainingAssistVersion.sequence.desc()).first()
        value = copy.deepcopy(row.definition)
        value['operation'] = operation
        row.definition, row.definition_hash = value, fingerprint(value)
        if operation == 'ASSIGN':
            row.origin = 'ASSIGN'
        event = session.get(m.DomainEvent, row.event_id)
        event.payload = journal.payload(row)
    before = sql_rows(world.runtime)
    settings, accepted = world.runtime.settings, world.runtime._natural_reference
    world.runtime.database.close()
    with pytest.raises((ValueError, RuntimeError)):
        Runtime(settings, accepted_snapshot=accepted)
    assert sql_rows(world.runtime) == before
