"""Training room upgrades retain the actual version used by each mastery job."""
import copy
from types import SimpleNamespace

import pytest
from construction_fixture import tables as construction_tables
from fastapi.testclient import TestClient
from test_building_construction import accepted_authored_snapshot
from test_social_shop import clock, rows
from training_fixture import tables as training_tables

from terralocal.server.domain import accounts
from terralocal.server.domain import building_construction as building
from terralocal.server.domain import building_training as training
from terralocal.server.domain.context import Context
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.services.runtime import Runtime

NOW = 1_800_200_000


@pytest.fixture
def bridge(tmp_path):
    values = training_tables()
    values["building_data"] = construction_tables()["building_data"]
    for room in values["building_data"]["rooms"].values():
        for phase in room["phases"]:
            phase["buildCost"]["time"] = 0
    settings, accepted = accepted_authored_snapshot(tmp_path, values)
    runtime = Runtime(settings, accepted_snapshot=accepted)
    with runtime.database.transaction() as session:
        state = session.get(m.ServerClockState, 1)
        state.mode, state.fixed_at = "fixed", NOW
        accounts.create_account(session, runtime.data, "Doctor")
        ctx = Context(session, runtime.data, 1)
        op = ctx.operator(1)
        op.evolve_phase, op.skill_level = 2, 7
        ctx.change_item("material", 500)
        ctx.change_item("book", 100)
        token = accounts.login(session, settings, name="Doctor")["secret"]
        cleared = list(runtime.construction_catalog.slot_ids)
        building.prepare(ctx, cleared, {"central": {"room_id": "CONTROL", "level": 3},
            "output_a": {"room_id": "POWER", "level": 3}, "function_b": {"room_id": "HIRE", "level": 1}},
            labor_value=runtime.construction_catalog.capacity(cleared),
            reason="Authored version bridge QA, no retail initialization")
    with TestClient(create_game_app(runtime=runtime)) as client:
        yield SimpleNamespace(runtime=runtime, client=client, token=token)
    runtime.database.close()


def construct(bridge, level=1):
    return bridge.runtime.mutate(bridge.token, None, "construct-" + str(level), "bridge-construction", {"level": level},
        lambda ctx: building.construct(ctx, "function_c", "TRAINING", target_level=level if level > 1 else None),
        account_scoped=True)


def post(bridge, route, body, key):
    return bridge.client.post("/building/" + route, json=body, headers={"secret": bridge.token, "seqnum": key})


def assign(bridge, trainee, key):
    return post(bridge, "assignChar", {"roomSlotId": "function_c", "charInstIdList": [-1, trainee]}, key)


def start(bridge, key):
    return post(bridge, "upgradeSpecialization", {"skillIndex": 0}, key)


def snapshot(bridge):
    with bridge.runtime.database.transaction(write=False) as session:
        ctx = Context(session, bridge.runtime.data, 1)
        room, jobs, _ = training.history(ctx)
        return room.definition, [copy.deepcopy({column.name: getattr(job, column.name) for column in m.TrainingJob.__table__.columns})
                                 for job in sorted(jobs, key=lambda row: row.started_at)]


def test_three_masteries_remain_bound_to_the_room_version_that_started_them(bridge):
    construct(bridge)
    completed, old_reply, at = [], None, NOW
    for level, duration in ((1, 5), (2, 7), (3, 9)):
        if level > 1:
            construct(bridge, level)
            current, jobs = snapshot(bridge)
            assert jobs == completed
            assert current["level"] == level
        assert assign(bridge, 1, "assign-" + str(level)).status_code == 200
        response = start(bridge, "mastery-" + str(level))
        assert response.status_code == 200, response.text
        if level == 1:
            old_reply = response.json()
        current, jobs = snapshot(bridge)
        assert jobs[-1]["definition"]["building_version_id"] == current["building_version_id"]
        assert jobs[-1]["definition"]["room_definition_hash"] == fingerprint(current)
        at += duration
        clock(bridge.runtime, at)
        bridge.runtime.sync(bridge.token)
        assert assign(bridge, -1, "clear-" + str(level)).status_code == 200
        _, completed = snapshot(bridge)
    assert len({job["definition"]["building_version_id"] for job in completed}) == 3
    before = rows(bridge.runtime)
    assert start(bridge, "mastery-1").json() == old_reply
    assert rows(bridge.runtime) == before
    with bridge.runtime.database.transaction(write=False) as session:
        ctx = Context(session, bridge.runtime.data, 1)
        assert len([event for event in ctx.rows(m.DomainEvent) if event.event_type == training.LINKED]) == 1
        assert len([event for event in ctx.rows(m.DomainEvent) if event.event_type == training.COMPLETED]) == 3
        assert session.query(m.OperatorSkill).filter_by(operator_id=1, skill_id="skill").one().mastery == 3
    cold = Runtime(bridge.runtime.settings, accepted_snapshot=bridge.runtime.data._accepted_snapshot)
    try:
        assert rows(cold) == before
    finally:
        cold.database.close()


@pytest.mark.parametrize("finished", [False, True])
def test_upgrade_requires_ending_training_and_unassigning_without_changing_old_job(bridge, finished):
    construct(bridge)
    assert assign(bridge, 1, "assign").status_code == 200
    assert start(bridge, "start").status_code == 200
    if finished:
        clock(bridge.runtime, NOW + 5)
        bridge.runtime.sync(bridge.token)
    before = rows(bridge.runtime)
    with pytest.raises(DomainError) as failure:
        construct(bridge, 2)
    assert failure.value.status == 409 and rows(bridge.runtime) == before


def test_link_failure_rolls_back_room_version_materials_labor_events_and_receipt(bridge, monkeypatch):
    before = rows(bridge.runtime)

    def fail(*args):
        raise DomainError("INJECTED", "Authored link failure", 503)

    monkeypatch.setattr(training, "link_constructed", fail)
    with pytest.raises(DomainError) as failure:
        construct(bridge)
    assert failure.value.code == "INJECTED" and failure.value.status == 503
    assert rows(bridge.runtime) == before


def test_explicit_training_request_links_preexisting_version_without_starting_a_new_build(bridge):
    # Simulate an earlier 0066 versioned baseline, not an unversioned training room.
    with bridge.runtime.database.transaction() as session:
        ctx = Context(session, bridge.runtime.data, 1)
        building.construct(ctx, "function_c", "TRAINING")
        room = session.get(m.NativeTrainingRoom, 1)
        event = session.get(m.DomainEvent, room.preparation_event_id)
        session.delete(room)
        session.delete(event)
    cold = Runtime(bridge.runtime.settings, accepted_snapshot=bridge.runtime.data._accepted_snapshot)
    try:
        with cold.database.transaction(write=False) as session:
            assert session.get(m.NativeTrainingRoom, 1) is None
    finally:
        cold.database.close()
    with bridge.runtime.database.transaction(write=False) as session:
        versions = session.query(m.BuildingRoomVersion).count()
        material = Context(session, bridge.runtime.data, 1).balance("material")
    assert assign(bridge, 1, "link-existing").status_code == 200
    with bridge.runtime.database.transaction(write=False) as session:
        assert session.query(m.BuildingRoomVersion).count() == versions
        assert Context(session, bridge.runtime.data, 1).balance("material") == material


@pytest.mark.parametrize("damage", ["current-level", "current-foreign-version", "missing-job-version", "future-job-version"])
def test_mismatched_room_or_job_version_is_rejected_before_any_write(bridge, damage):
    construct(bridge)
    assert assign(bridge, 1, "assign").status_code == 200
    assert start(bridge, "start").status_code == 200
    clock(bridge.runtime, NOW + 5)
    bridge.runtime.sync(bridge.token)
    assert assign(bridge, -1, "clear").status_code == 200
    construct(bridge, 2)
    with bridge.runtime.database.transaction() as session:
        room = session.get(m.NativeTrainingRoom, 1)
        job = session.query(m.TrainingJob).one()
        if damage == "current-level":
            room.level = 3
        elif damage == "current-foreign-version":
            mutated = copy.deepcopy(room.definition)
            mutated["building_version_id"] = "00000000-0000-0000-0000-000000000001"
            room.definition, room.definition_hash = mutated, fingerprint(mutated)
        else:
            mutated = copy.deepcopy(job.definition)
            if damage == "missing-job-version":
                mutated.pop("building_version_id")
            else:
                mutated["building_version_id"] = room.definition["building_version_id"]
                mutated["room_definition_hash"] = room.definition_hash
            job.definition, job.definition_hash = mutated, fingerprint(mutated)
            for ident in (job.start_event_id, job.completion_event_id):
                event = session.get(m.DomainEvent, ident)
                event.payload = {**event.payload, "definition_hash": job.definition_hash}
    before = rows(bridge.runtime)
    with pytest.raises(ValueError):
        Runtime(bridge.runtime.settings, accepted_snapshot=bridge.runtime.data._accepted_snapshot)
    assert rows(bridge.runtime) == before


def test_source_room_boundaries_are_part_of_job_admission(bridge):
    construct(bridge)
    assert assign(bridge, 1, "assign").status_code == 200
    assert start(bridge, "start").status_code == 200
    clock(bridge.runtime, NOW + 5)
    bridge.runtime.sync(bridge.token)
    assert assign(bridge, -1, "clear").status_code == 200
    construct(bridge, 2)
    with bridge.runtime.database.transaction() as session:
        room = session.get(m.NativeTrainingRoom, 1)
        job = session.query(m.TrainingJob).one()
        room.last_observed_at = job.completed_at = job.last_observed_at = NOW + 6
        event = session.get(m.DomainEvent, job.completion_event_id)
        event.occurred_at = NOW + 6
    before = rows(bridge.runtime)
    with pytest.raises(ValueError):
        training.preflight(bridge.runtime.data, bridge.runtime.database.path)
    assert rows(bridge.runtime) == before


def test_restore_rejects_an_invalid_constructed_training_job_before_replacing_live_data(bridge, monkeypatch):
    import json
    import sqlite3

    from terralocal.server.services import backups

    construct(bridge)
    assert assign(bridge, 1, "assign").status_code == 200
    assert start(bridge, "start").status_code == 200
    monkeypatch.setattr(backups, "_sha256", lambda *args: pytest.fail("File SHA must not run"))
    service = backups.BackupService(bridge.runtime)
    path = service.directory / "manual-20261220T020000.000000Z.sqlite3"
    bridge.runtime.database.backup(path)
    with sqlite3.connect(path) as db:
        ident, raw = db.execute("SELECT id,definition FROM training_jobs").fetchone()
        definition = json.loads(raw)
        definition.pop("building_version_id")
        db.execute("UPDATE training_jobs SET definition=? WHERE id=?", (json.dumps(definition), ident))
    saved = SimpleNamespace(path=path, info=backups._configuration_hashes(bridge.runtime))
    monkeypatch.setattr(backups, "_read_snapshot", lambda *args, **kwargs: saved)
    monkeypatch.setattr(backups, "_check_copied_database", lambda *args: None)
    before = rows(bridge.runtime)
    with pytest.raises(ValueError, match="训练"):
        service.restore(path.name)
    assert rows(bridge.runtime) == before
