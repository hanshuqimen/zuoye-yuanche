"""A room debit must retain the canonical paid-training assistant binding."""
import pytest
from natural_building_fixture import command
from training_assist_player_fixture import assign, begin, inspect, make_runtime, sql_rows

from terralocal.server.domain import building_construction as construction
from terralocal.server.domain import building_power_ledger as ledger
from terralocal.server.domain import building_production_state as production
from terralocal.server.domain.errors import DomainError
from terralocal.server.json_values import same_json_value
from terralocal.server.persistence import models as m
from terralocal.server.protocol.delta import apply
from terralocal.server.services.runtime import Runtime


def prepared(tmp_path, running):
    for world in make_runtime(tmp_path):
        assert assign(world).status_code == 200
        if not production.is_power(inspect(world).production):
            command(world.runtime, lambda ctx: ledger.adopt(ctx, reason='Authored shared room debit before new construction'))
        if running:
            assert begin(world).status_code == 200
        yield world


@pytest.mark.parametrize('running', [False, True])
def test_another_room_build_preserves_the_assistant_trainee_paid_work_and_cold_save(tmp_path, running):
    for world in prepared(tmp_path, running):
        before = world.runtime.sync(world.token)['user']
        point = inspect(world)
        frozen = sql_rows(world.runtime)
        response = world.client.post('/building/buildRoom', json={'roomSlotId': 'output_b', 'roomId': 'MANUFACTURE'},
            headers={'secret': world.token, 'seqnum': 'other-room-with-assistant'})
        assert response.status_code == 200, response.text
        after = world.runtime.sync(world.token)['user']
        assert same_json_value(apply(before, response.json()['playerDataDelta']), after)
        current = inspect(world)
        assert current.production['training_context'] == point.production['training_context']
        assert current.frame['workers'] == point.frame['workers']
        assert current.frame['rooms']['output_b']['kind'] == 'MANUFACTURE'
        now = sql_rows(world.runtime)
        for name in ('training_jobs', 'training_assist_jobs', 'training_assist_versions'):
            assert now[name] == frozen[name], name
        cold = Runtime(world.runtime.settings, accepted_snapshot=world.runtime._natural_reference)
        try:
            assert same_json_value(cold.sync(world.token)['user'], after)
            assert sql_rows(cold) == now
        finally:
            cold.database.close()


def test_late_room_debit_fault_rolls_back_both_construction_and_running_training_then_retries(tmp_path, monkeypatch):
    for world in prepared(tmp_path, True):
        finish = ledger.finish_change
        def fault(*args, **kwargs):
            finish(*args, **kwargs)
            raise DomainError('CONSTRUCTION_ASSIST_LATE_QA', 'Late room debit QA', 409)
        frozen = sql_rows(world.runtime)
        monkeypatch.setattr(ledger, 'finish_change', fault)
        response = world.client.post('/building/buildRoom', json={'roomSlotId': 'output_b', 'roomId': 'MANUFACTURE'},
            headers={'secret': world.token, 'seqnum': 'room-assist-late'})
        assert response.status_code == 409, response.text
        assert sql_rows(world.runtime) == frozen
        monkeypatch.setattr(ledger, 'finish_change', finish)
        response = world.client.post('/building/buildRoom', json={'roomSlotId': 'output_b', 'roomId': 'MANUFACTURE'},
            headers={'secret': world.token, 'seqnum': 'room-assist-late'})
        assert response.status_code == 200, response.text


def test_construction_does_not_authorize_a_room_that_disagrees_with_the_assistant_journal(tmp_path):
    for world in prepared(tmp_path, True):
        frozen = sql_rows(world.runtime)
        def damage(ctx):
            room = ctx.session.get(m.NativeTrainingRoom, 1)
            room.trainee_id = 2
            construction.construct(ctx, 'output_b', 'MANUFACTURE')
        with pytest.raises(DomainError):
            command(world.runtime, damage)
        assert sql_rows(world.runtime) == frozen


def test_a_trainer_without_a_trainee_is_retained_after_an_unrelated_room_build(tmp_path):
    for world in prepared(tmp_path, False):
        assert assign(world, trainer=2, trainee=-1, key='trainer-alone').status_code == 200
        before = inspect(world)
        response = world.client.post('/building/buildRoom', json={'roomSlotId': 'output_b', 'roomId': 'MANUFACTURE'},
            headers={'secret': world.token, 'seqnum': 'room-trainer-alone'})
        assert response.status_code == 200, response.text
        current = inspect(world)
        assert current.frame['workers'] == before.frame['workers']
        assert current.production['training_context'] == before.production['training_context']
