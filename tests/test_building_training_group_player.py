"""Paid v3 group work, other-room moves, replay, full delta and atomic failures."""
import copy
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from training_assist_player_fixture import NOW, assign, begin, clock, inspect, post, sql_rows
from training_group_player_fixture import world as make_world

from terralocal.server.domain import building_morale_cursor as cursor
from terralocal.server.domain import building_training_assist as assist
from terralocal.server.domain import building_training_journal as journal
from terralocal.server.domain import building_training_state as state
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.protocol.delta import apply
from terralocal.server.services.runtime import Runtime


@pytest.fixture
def world(tmp_path):
    yield from make_world(tmp_path)


def test_normal_URLs_pay_once_and_other_room_shift_recalculates_only_future_ETA(world):
    assert assign(world).status_code == 200
    opening = inspect(world)
    assert opening.production["training_context"]["schema"] == state.GROUP_SCHEMA
    before_user = world.runtime.sync(world.token)["user"]
    response = begin(world)
    assert response.status_code == 200
    assert apply(before_user, response.json()["playerDataDelta"]) == world.runtime.sync(world.token)["user"]
    started = inspect(world)
    assert started.jobs[0]["definition"]["assistance"]["schema"] == journal.GROUP_JOB_SCHEMA
    assert started.jobs[0]["due_at"] == NOW+227
    assert (started.books, started.material, started.gold) == (opening.books-2, opening.material-1, opening.gold-20)
    clock(world, 50)
    world.runtime.sync(world.token)
    before_user = world.runtime.sync(world.token)["user"]
    shifted = post(world, "assignChar", {"roomSlotId": "dorm_a", "charInstIdList": [3]}, "add-group-member")
    assert shifted.status_code == 200
    assert apply(before_user, shifted.json()["playerDataDelta"]) == world.runtime.sync(world.token)["user"]
    changed = inspect(world)
    assert changed.jobs[0]["due_at"] == NOW+212
    assert changed.jobs[0]["definition"] == started.jobs[0]["definition"]
    assert changed.jobs[0]["start_event_id"] == started.jobs[0]["start_event_id"]
    assert Fraction(**changed.production["training_context"]["station"]["work"]["remaining_work"]) == Fraction(405, 2)
    clock(world, 212)
    world.runtime.sync(world.token)
    completed = inspect(world)
    assert completed.completions == 1 and completed.masteries[(1, "skill")] == 1
    assert completed.frame["workers"]["2"]["ap"] == {"numerator": 9788, "denominator": 1}
    assert completed.frame["workers"]["1"]["ap"] == {"numerator": 123, "denominator": 1}
    assert begin(world).json() == response.json()
    before = sql_rows(world.runtime)
    assert begin(world).json() == response.json() and sql_rows(world.runtime) == before


def test_member_removal_and_cold_reopen_keep_paid_receipt_and_exact_progress(world):
    assert assign(world).status_code == 200 and begin(world).status_code == 200
    clock(world, 50)
    assert post(world, "assignChar", {"roomSlotId": "dorm_a", "charInstIdList": [3]}, "group-enter").status_code == 200
    clock(world, 100)
    assert post(world, "assignChar", {"roomSlotId": "dorm_a", "charInstIdList": []}, "group-leave").status_code == 200
    expected = inspect(world)
    assert expected.jobs[0]["due_at"] == NOW+222
    assert Fraction(**expected.production["training_context"]["station"]["work"]["remaining_work"]) == 140
    expected_user = world.runtime.sync(world.token)["user"]
    world.runtime.database.close()
    reopened = Runtime(world.runtime.settings, accepted_snapshot=world.runtime._natural_reference)
    try:
        with TestClient(create_game_app(reopened)) as client:
            fresh = SimpleNamespace(runtime=reopened, client=client, token=world.token)
            assert reopened.sync(world.token)["user"] == expected_user
            current = inspect(fresh)
            assert current.jobs == expected.jobs and current.frame == expected.frame and current.production == expected.production
            clock(fresh, 222)
            reopened.sync(world.token)
            done = inspect(fresh)
            assert done.completions == 1 and done.masteries[(1, "skill")] == 1
            assert (done.books, done.material, done.gold) == (expected.books, expected.material, expected.gold)
    finally:
        reopened.database.close()


def test_adopting_groups_mid_old_paid_job_preserves_work_and_old_immutable_schema(tmp_path):
    for world in make_world(tmp_path, old_helper=True):
        assert assign(world).status_code == 200 and begin(world).status_code == 200
        started = inspect(world)
        assert started.jobs[0]["definition"]["assistance"]["schema"] == journal.JOB_SCHEMA
        clock(world, 50)
        assert assign(world, trainer=3, key="adopt-group-mid-job").status_code == 200
        changed = inspect(world)
        assert changed.production["training_context"]["schema"] == state.GROUP_SCHEMA
        assert Fraction(**changed.production["training_context"]["station"]["work"]["remaining_work"]) == 195
        assert changed.jobs[0]["due_at"] == NOW+220
        assert changed.jobs[0]["definition"] == started.jobs[0]["definition"]
        assert changed.jobs[0]["start_event_id"] == started.jobs[0]["start_event_id"]
        assert (changed.books, changed.material, changed.gold) == (started.books, started.material, started.gold)
        with world.runtime.database.transaction(write=False) as session:
            versions = session.query(m.TrainingAssistVersion).order_by(m.TrainingAssistVersion.sequence).all()
            adoption = [row for row in versions if journal.operation(row) == "ENABLE_GROUPS"]
            assert len(adoption) == 1 and adoption[0].origin == "ASSIGN"
            assert versions[0].definition["context"]["schema"] == state.SCHEMA
        clock(world, 220)
        world.runtime.sync(world.token)
        assert inspect(world).completions == 1


@pytest.mark.parametrize("phase", ["adoption", "start"])
def test_late_group_failure_rolls_back_every_SQL_row_and_original_key_can_retry(world, monkeypatch, phase):
    if phase == "start":
        assert assign(world).status_code == 200
    before = sql_rows(world.runtime)
    original = assist.history

    def fault(ctx):
        result = original(ctx)
        records = ctx.rows(m.TrainingAssistVersion)
        if ((phase == "adoption" and any(journal.operation(row) == "ENABLE_GROUPS" for row in records))
                or phase == "start" and ctx.rows(m.TrainingJob)):
            raise DomainError("GROUP_QA_LATE_FAILURE", "Authored late group transaction fault", 409)
        return result

    monkeypatch.setattr(assist, "history", fault)
    operation = assign if phase == "adoption" else begin
    response = operation(world, key="group-late-retry")
    assert response.status_code == 409 and sql_rows(world.runtime) == before
    monkeypatch.setattr(assist, "history", original)
    assert operation(world, key="group-late-retry").status_code == 200
    current = inspect(world)
    assert current.starts == (0 if phase == "adoption" else 1)


@pytest.mark.parametrize("same_key", [False, True])
def test_concurrent_group_starts_pay_one_job_without_duplicate_boundary(world, same_key):
    assert assign(world).status_code == 200
    opening = inspect(world)
    keys = ["group-concurrent", "group-concurrent" if same_key else "group-concurrent-other"]
    with ThreadPoolExecutor(max_workers=2) as pool:
        replies = list(pool.map(lambda key: begin(world, key=key), keys))
    assert sorted(reply.status_code for reply in replies) == ([200, 200] if same_key else [200, 409])
    current = inspect(world)
    assert len(current.jobs) == current.starts == 1
    assert (current.books, current.material, current.gold) == (opening.books-2, opening.material-1, opening.gold-20)
    if same_key:
        assert replies[0].json() == replies[1].json()


def test_unknown_complete_helper_effect_does_not_partially_adopt_or_spend(tmp_path):
    for world in make_world(tmp_path, unknown=True):
        before = sql_rows(world.runtime)
        response = assign(world)
        assert response.status_code == 501 and sql_rows(world.runtime) == before


@pytest.mark.parametrize("damage", ["group-source", "consumer-downgrade", "population", "adoption-operation"])
def test_corrupt_group_cursor_refuses_cold_admission_without_repairing_rows(world, damage):
    assert assign(world).status_code == 200 and begin(world).status_code == 200
    clock(world, 50)
    world.runtime.sync(world.token)
    with world.runtime.database.transaction() as session:
        point = session.get(m.BuildingMoraleCursor, 1)
        if damage == "adoption-operation":
            row = next(row for row in session.query(m.TrainingAssistVersion).all()
                if journal.operation(row) == "ENABLE_GROUPS")
            definition = copy.deepcopy(row.definition)
            definition["operation"] = "ASSIGN"
            row.definition, row.definition_hash = definition, fingerprint(definition)
            event = session.get(m.DomainEvent, row.event_id)
            event.payload = {**event.payload, "definition_hash": row.definition_hash}
        elif damage == "population":
            frame = copy.deepcopy(point.frame)
            frame["workers"]["3"].update(slot_id="dorm_a", index=0)
            point.frame = frame
        else:
            value = copy.deepcopy(point.production)
            if damage == "group-source":
                value["training_context"]["group_catalog_hash"] = "other"
            else:
                value["training_context"]["schema"] = state.SCHEMA
            point.production = value
        point.state_hash = cursor._hash({key: getattr(point, key) for key in (*cursor.FIELDS, "production")})
    world.runtime.database.close()
    before = sql_rows(world.runtime)
    with pytest.raises(ValueError):
        Runtime(world.runtime.settings, accepted_snapshot=world.runtime._natural_reference)
    assert sql_rows(world.runtime) == before


def test_carry_can_be_explicitly_enabled_after_groups_without_sharing_its_timer(tmp_path):
    for world in make_world(tmp_path, carry=True):
        assert assign(world).status_code == 200 and begin(world).status_code == 200
        clock(world, 50)
        assert assign(world, trainer=3, key="group-to-carry").status_code == 200
        current = inspect(world)
        assert state.group_enabled(current.production) and state.carry_enabled(current.production)
        assert current.production["training_context"]["station"]["carry"]["elapsed"]["numerator"] == 0
        clock(world, 100)
        world.runtime.sync(world.token)
        assert inspect(world).production["training_context"]["station"]["carry"]["elapsed"]["numerator"] == 50
        assert assign(world, trainer=2, key="carry-to-group").status_code == 200
        switched = inspect(world)
        assert switched.production["training_context"]["station"]["carry"]["pair"] is None
        assert switched.production["training_context"]["station"]["carry"]["elapsed"]["numerator"] == 0
