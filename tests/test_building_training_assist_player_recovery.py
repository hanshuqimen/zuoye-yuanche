"""Cold admission and local SQL-copy recovery of actual authored player commands."""

import copy
import shutil
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from training_assist_player_fixture import assign, begin, clock, inspect, make_runtime, sql_rows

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
    yield from make_runtime(tmp_path)


@pytest.mark.parametrize("copy_database", [False, True])
def test_paid_work_AP_and_whole_user_survive_cold_or_new_local_SQL_copy(world, tmp_path, copy_database):
    assert assign(world).status_code == 200
    assert begin(world).status_code == 200
    clock(world, 50)
    expected_user = world.runtime.sync(world.token)["user"]
    expected = inspect(world)
    if copy_database:
        target = tmp_path / "new-local-SQL-copy"
        target.mkdir()
        world.runtime.database.backup(target / "terralocal.sqlite3")
        shutil.copytree(world.runtime.settings.data_dir / "cache", target / "cache")
        identity = world.runtime.settings.gamedata_hash
        settings = Settings(data_dir=target, gamedata_hash=identity, tls=False)
        accepted = AcceptedDataSnapshot(target / "cache" / identity,
            world.runtime.settings.data_dir / "cache" / identity, expected_hash=identity)
    else:
        settings, accepted = world.runtime.settings, world.runtime._natural_reference
        world.runtime.database.close()
    reopened = Runtime(settings, accepted_snapshot=accepted)
    try:
        with TestClient(create_game_app(reopened)) as client:
            fresh = SimpleNamespace(runtime=reopened, client=client, token=world.token)
            assert reopened.sync(world.token)["user"] == expected_user
            current = inspect(fresh)
            assert current.jobs == expected.jobs and current.frame == expected.frame and current.production == expected.production
            clock(fresh, 200)
            reopened.sync(world.token)
            assert inspect(fresh).completions == 1 and inspect(fresh).masteries[(1, "skill")] == 1
            assert inspect(fresh).books == expected.books
    finally:
        reopened.database.close()


@pytest.mark.parametrize("damage", ["deadline", "placement", "work", "event", "removed_consumer"])
def test_corrupt_assistant_player_save_refuses_before_startup_can_repair_any_row(world, damage):
    assert assign(world).status_code == 200
    assert begin(world).status_code == 200
    clock(world, 50)
    world.runtime.sync(world.token)
    with world.runtime.database.transaction() as session:
        if damage == "deadline":
            job = session.query(m.TrainingJob).one()
            job.due_at += 1
            session.query(m.OperatorSkill).filter_by(operator_id=1, skill_id="skill").one().training_complete_at += 1
        elif damage == "placement":
            session.get(m.NativeTrainingRoom, 1).trainee_id = 3
        elif damage == "work":
            point = session.get(m.BuildingMoraleCursor, 1)
            updated = copy.deepcopy(point.production)
            updated["training_context"]["station"]["work"]["remaining_work"]["numerator"] += 1
            point.production = updated
            point.state_hash = cursor._hash({key: getattr(point, key) for key in (*cursor.FIELDS, "production")})
        elif damage == "event":
            source = session.query(m.TrainingAssistVersion).order_by(m.TrainingAssistVersion.sequence.desc()).first()
            session.delete(session.get(m.DomainEvent, source.event_id))
        else:
            point = session.get(m.BuildingMoraleCursor, 1)
            head = session.get(m.BuildingMoraleVersion, point.version_id)
            value = copy.deepcopy(head.definition)
            value["production"].pop("training_context")
            from terralocal.server.domain.building_production_state import descriptor

            value["schema"], value["policy"] = descriptor(value["production"])
            head.definition, head.definition_hash = value, fingerprint(value)
            event = session.get(m.DomainEvent, head.event_id)
            event.payload = {**event.payload, "definition_hash": head.definition_hash}
    world.runtime.database.close()
    before = sql_rows(world.runtime)
    with pytest.raises(ValueError):
        Runtime(world.runtime.settings, accepted_snapshot=world.runtime._natural_reference)
    assert sql_rows(world.runtime) == before


def test_completed_source_and_old_start_receipt_survive_cold_start(world):
    assert assign(world).status_code == 200
    reply = begin(world)
    assert reply.status_code == 200
    clock(world, 200)
    expected = world.runtime.sync(world.token)["user"]
    before = inspect(world)
    world.runtime.database.close()
    reopened = Runtime(world.runtime.settings, accepted_snapshot=world.runtime._natural_reference)
    try:
        with TestClient(create_game_app(reopened)) as client:
            fresh = SimpleNamespace(runtime=reopened, client=client, token=world.token)
            assert reopened.sync(world.token)["user"] == expected
            assert begin(fresh).json() == reply.json()
            after = inspect(fresh)
            assert after.completions == before.completions == 1 and after.jobs == before.jobs
            assert after.books == before.books
            with reopened.database.transaction(write=False) as session:
                versions = session.query(m.TrainingAssistVersion).order_by(m.TrainingAssistVersion.sequence).all()
                assert versions[-1].origin == "COMPLETE"
                assert session.query(m.DomainEvent).filter_by(event_type=journal.EVENT).count() == len(versions)
    finally:
        reopened.database.close()
