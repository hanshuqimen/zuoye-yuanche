"""Immutable task sources survive restart; damaged bindings fail before writes."""

import copy
import shutil
import uuid

import pytest
from fastapi.testclient import TestClient
from natural_building_fixture import command
from sqlalchemy.orm.attributes import flag_modified
from test_building_workshop import process
from test_friend_relations import full
from test_social_shop import rows
from workshop_mission_fixture import history, make_room, progress

from terralocal.server.domain import workshop_missions as tasks
from terralocal.server.gamedata.accepted_data import AcceptedDataSnapshot
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.services.runtime import Runtime


@pytest.fixture
def room(tmp_path):
    yield from make_room(tmp_path)


def test_cold_start_preserves_complete_user_all_tables_and_cached_source_response(room, tmp_path):
    result = process(room, "skill", 2)
    assert result.status_code == 200
    expected, frozen = full(room), rows(room.runtime)
    previous = room.runtime
    previous.database.close()
    cold = Runtime(previous.settings, accepted_snapshot=previous._natural_reference)
    try:
        assert cold.sync(room.token)["user"] == expected and rows(cold) == frozen
        room.runtime = cold
        assert progress(room, "ws_sub_count") == 4 and len(history(room)["counted"]) == 1
        target = tmp_path / "copy"
        target.mkdir()
        shutil.copytree(cold.data.directory, target / "cache" / cold.settings.gamedata_hash)
        cold.database.backup(target / cold.database.path.name)
        accepted = AcceptedDataSnapshot(target / "cache" / cold.settings.gamedata_hash,
            previous._natural_reference.reference, expected_hash=cold.settings.gamedata_hash)
        restored = Runtime(cold.settings.model_copy(update={"data_dir": target}), accepted_snapshot=accepted)
        try:
            assert restored.sync(room.token)["user"] == expected and rows(restored) == frozen
            with TestClient(create_game_app(restored)) as client:
                cached = client.post("/building/workshopSynthesis", json={"formulaId": "skill", "times": 2},
                    headers={"secret": room.token, "idempotency-key": "craft"})
                assert cached.status_code == 200 and cached.json() == result.json()
            assert rows(restored) == frozen
        finally:
            restored.database.close()
    finally:
        cold.database.close()


def test_observation_and_cold_start_never_adopt_or_credit_a_task_baseline(room):
    full(room)
    frozen = rows(room.runtime)
    assert history(room) is None
    previous = room.runtime
    previous.database.close()
    cold = Runtime(previous.settings, accepted_snapshot=previous._natural_reference)
    try:
        cold.sync(room.token)
        assert rows(cold) == frozen
        assert not command(cold, lambda ctx: tasks.FLAG in ctx.profile.flags)
    finally:
        cold.database.close()


@pytest.mark.parametrize("damage", ["baseline-missing", "count-missing", "all-events-missing", "flag-missing", "flag-source",
    "catalog", "before", "after", "amount", "facts", "sequence-bool", "account-bool", "duplicate", "progress", "zero-row-missing"])
def test_damaged_task_ledgers_fail_cold_start_without_repairing_the_save(room, damage):
    assert process(room, "skill", 2).status_code == 200
    with room.runtime.database.transaction() as session:
        events = session.query(m.DomainEvent).filter(m.DomainEvent.event_type.in_(tasks.EVENTS)).all()
        base = next(row for row in events if row.event_type == tasks.BASELINE)
        counted = next(row for row in events if row.event_type == tasks.COUNTED)
        if damage.endswith("missing") and damage in {"baseline-missing", "count-missing", "all-events-missing"}:
            for row in events if damage == "all-events-missing" else [base if damage == "baseline-missing" else counted]:
                session.delete(row)
        elif damage in {"flag-missing", "flag-source"}:
            profile = session.get(m.PlayerProfile, room.id)
            flags = copy.deepcopy(profile.flags)
            if damage == "flag-missing":
                flags.pop(tasks.FLAG)
            else:
                flags[tasks.FLAG]["baseline_event_id"] = str(uuid.uuid4())
            profile.flags = flags
        elif damage == "duplicate":
            session.add(m.DomainEvent(id=str(uuid.uuid4()), account_id=room.id, event_type=tasks.COUNTED,
                occurred_at=counted.occurred_at, payload=copy.deepcopy(counted.payload)))
        elif damage in {"progress", "zero-row-missing"}:
            row = session.get(m.MissionProgress, (room.id, "ws_sub_count" if damage == "progress" else "ws_sub_secondary", "permanent"))
            if damage == "progress":
                row.progress += 1
            else:
                session.delete(row)
        else:
            value = copy.deepcopy(counted.payload["definition"])
            if damage == "catalog":
                value["catalog_hash"] = "wrong-local-source"
            elif damage in {"before", "after"}:
                value[damage]["ws_sub_count"] += 1
            elif damage == "amount":
                value["amounts"]["ws_sub_count"] += 1
            elif damage == "facts":
                value["facts"]["primary"]["count"] += 1
            elif damage == "sequence-bool":
                value["sequence"] = True
            else:
                value["account_id"] = True
            counted.payload = tasks._payload(value)
            flag_modified(counted, "payload")
    frozen = rows(room.runtime)
    room.runtime.database.close()
    with pytest.raises(ValueError, match="加工任务"):
        Runtime(room.runtime.settings, accepted_snapshot=room.runtime._natural_reference)
    assert rows(room.runtime) == frozen
