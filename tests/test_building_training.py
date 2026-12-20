"""Training accounting, independent jobs, offline completion and hostile save admission."""
import copy
import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from test_social_shop import clock, rows
from training_fixture import tables

from terralocal.admin.app import create_admin_app
from terralocal.config import Settings
from terralocal.server.domain import accounts
from terralocal.server.domain import building_training as training
from terralocal.server.domain.context import Context
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata import import_data
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.persistence import models as m
from terralocal.server.persistence.migrations import REVISION
from terralocal.server.protocol.delta import apply
from terralocal.server.services.runtime import Runtime

NOW = 1_800_000_000


@pytest.fixture
def runtime(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    for name, value in tables().items():
        (source / (name + ".json")).write_text(json.dumps(value), encoding="utf-8")
    manifest = import_data(source, tmp_path / "data/cache")
    settings = Settings(data_dir=tmp_path / "data", gamedata_hash=manifest["hash"], tls=False)
    settings.save()
    result = Runtime(settings)
    with result.database.transaction() as session:
        state = session.get(m.ServerClockState, 1)
        state.mode, state.fixed_at = "fixed", NOW
        accounts.create_account(session, result.data, "Doctor")
        ctx = Context(session, result.data, 1)
        op = ctx.operator(1)
        op.evolve_phase, op.skill_level = 2, 7  # Explicit QA opening, never a claimed natural progression.
        ctx.change_item("book", 30)
        ctx.change_item("material", 30)
    yield result
    result.database.close()


def prepare(runtime, level=3):
    with runtime.database.transaction() as session:
        return training.prepare_room(Context(session, runtime.data, 1), "slot_qa", level,
                                     preparation="Authored isolated QA; not construction")


def post(client, token, route, body=None, key=None):
    return client.post("/building/" + route, json={} if body is None else body,
                       headers={"secret": token, "seqnum": key or route})


def assign(client, token, positions=None, key="assign"):
    return post(client, token, "assignChar", {"roomSlotId": "slot_qa", "charInstIdList": [-1, 1] if positions is None else positions}, key)


def start(client, token, key="start", skill=0):
    return post(client, token, "upgradeSpecialization", {"skillIndex": skill}, key)


def state(runtime):
    with runtime.database.transaction(write=False) as session:
        ctx = Context(session, runtime.data, 1)
        room, jobs, skills = training.history(ctx)
        events = [r for r in ctx.rows(m.DomainEvent) if r.event_type == training.COMPLETED]
        return SimpleNamespace(room=room, jobs=jobs, skills=skills, events=events,
                               books=ctx.balance("book"), gold=ctx.balance("4001"))


def progress(runtime, token, ident):
    return runtime.sync(token)["user"]["mission"]["missions"]["GUIDE"][ident]["progress"][0]["value"]


def test_native_cost_timer_completion_delta_and_operation_source_once(runtime, client, token):
    prepare(runtime)
    before = runtime.sync(token)["user"]
    response = assign(client, token)
    assert response.status_code == 200, response.text
    assert apply(before, response.json()["playerDataDelta"]) == runtime.sync(token)["user"]
    before = runtime.sync(token)["user"]
    initial = state(runtime)
    response = start(client, token)
    assert response.status_code == 200, response.text
    after = runtime.sync(token)["user"]
    running_view = after
    assert apply(before, response.json()["playerDataDelta"]) == after
    running = state(runtime)
    assert len(running.jobs) == 1 and running.books == initial.books - 2 and running.gold == initial.gold - 20
    assert after["troop"]["chars"]["1"]["skills"][0]["completeUpgradeTime"] == NOW + 5
    assert after["building"]["rooms"]["TRAINING"]["slot_qa"]["trainee"]["processPoint"] == 5
    assert progress(runtime, token, "g_mastery_count") == 0
    assert start(client, token).json() == response.json()
    baseline = rows(runtime)
    assert start(client, token, key="other-active").status_code == 409
    assert post(client, token, "completeUpgradeSpecialization", key="early").status_code == 409
    assert rows(runtime) == baseline
    clock(runtime, NOW + 5)
    response = post(client, token, "completeUpgradeSpecialization", key="finish")
    assert response.status_code == 200, response.text
    after = runtime.sync(token)["user"]
    assert apply(running_view, response.json()["playerDataDelta"]) == after
    assert after["troop"]["chars"]["1"]["skills"][0]["specializeLevel"] == 1
    assert after["troop"]["chars"]["1"]["skills"][0]["completeUpgradeTime"] == -1
    assert state(runtime).jobs[0].state == "COMPLETED"
    assert len(state(runtime).events) == 1 and progress(runtime, token, "g_mastery_count") == 1
    assert post(client, token, "completeUpgradeSpecialization", key="finish").json() == response.json()
    assert post(client, token, "completeUpgradeSpecialization", key="finish-new-key").status_code == 200
    assert len(state(runtime).events) == 1 and state(runtime).books == running.books


def test_offline_due_job_survives_cold_start_and_completes_without_confirmation(runtime, client, token):
    prepare(runtime)
    assert assign(client, token).status_code == 200
    assert start(client, token).status_code == 200
    clock(runtime, NOW + 100)
    runtime.database.close()
    restarted = Runtime(runtime.settings)
    try:
        after = restarted.sync(token)["user"]
        assert after["troop"]["chars"]["1"]["skills"][0]["specializeLevel"] == 1
        stable = rows(restarted)
        assert restarted.sync(token)["user"] == after and rows(restarted) == stable
        saved = state(restarted)
        assert saved.jobs[0].due_at == NOW + 5 and saved.jobs[0].completed_at == NOW + 100
        assert saved.events[0].payload["completed_at"] == NOW + 5
        assert progress(restarted, token, "g_mastery_count") == 1
    finally:
        restarted.database.close()


@pytest.mark.parametrize("same_key", [True, False])
def test_concurrent_start_and_cross_login_retry_never_charge_twice(runtime, client, token, same_key):
    prepare(runtime)
    assert assign(client, token).status_code == 200
    runtime.sync(token)
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda i: start(client, token, key="parallel" if same_key else "parallel-" + str(i)), range(2)))
    assert sorted(r.status_code for r in responses) == ([200, 200] if same_key else [200, 409])
    assert len(state(runtime).jobs) == 1 and state(runtime).books == 28
    if same_key:
        assert responses[0].json() == responses[1].json()
        with runtime.database.transaction() as session:
            next_token = accounts.login(session, runtime.settings, name="Doctor")["secret"]
        assert start(client, next_token, key="parallel").json() == responses[0].json()
        assert len(state(runtime).jobs) == 1 and state(runtime).books == 28


def test_room_cap_and_all_three_masteries_follow_distinct_costs_and_durations(runtime, client, token):
    prepare(runtime)
    assert assign(client, token).status_code == 200
    at = NOW
    for index, duration in enumerate((5, 7, 9)):
        assert start(client, token, key="level-" + str(index)).status_code == 200
        at += duration
        clock(runtime, at)
        assert post(client, token, "completeUpgradeSpecialization", key="finish-" + str(index)).status_code == 200
        assert state(runtime).skills[(1, "skill")].mastery == index + 1
    assert state(runtime).books == 21 and len(state(runtime).events) == 3
    before = rows(runtime)
    assert start(client, token, key="already-max").status_code == 409
    assert rows(runtime) == before


def test_level_one_room_refuses_mastery_two_without_charging(runtime, client, token):
    prepare(runtime, level=1)
    assert assign(client, token).status_code == 200
    assert start(client, token).status_code == 200
    clock(runtime, NOW + 5)
    runtime.sync(token)
    before = rows(runtime)
    response = start(client, token, key="over-room-cap")
    assert response.status_code == 409 and rows(runtime) == before


@pytest.mark.parametrize("change", ["phase", "rank", "cost", "legacy-plan"])
def test_invalid_growth_resources_and_unmanaged_plan_refuse_atomically(runtime, client, token, change):
    prepare(runtime)
    assert assign(client, token).status_code == 200
    with runtime.database.transaction() as session:
        op = session.get(m.Operator, 1)
        if change == "phase":
            op.evolve_phase = 1
        elif change == "rank":
            op.skill_level = 6
        elif change == "cost":
            session.get(m.InventoryItem, (1, "book")).count = 0
        else:
            session.query(m.OperatorSkill).filter_by(operator_id=1).one().training_complete_at = NOW + 50
    runtime.sync(token)
    before = rows(runtime)
    response = start(client, token)
    assert response.status_code in {400, 409} and rows(runtime) == before


@pytest.mark.parametrize(("route", "body", "status"), [
    ("upgradeSpecialization", {"skillIndex": True}, 422),
    ("upgradeSpecialization", {"skillIndex": 0, "targetLevel": 3}, 422),
    ("upgradeSpecialization", {"skillIndex": 1}, 400),
    ("assignChar", {"roomSlotId": "slot_qa", "charInstIdList": [True]}, 422),
    ("assignChar", {"roomSlotId": "slot_qa", "charInstIdList": [1, 1]}, 409),
    ("assignChar", {"roomSlotId": "slot_unknown", "charInstIdList": [1]}, 409),
    ("assignChar", {"roomSlotId": "slot_qa", "charInstIdList": [1, -1]}, 501),
    ("assignChar", {"roomSlotId": "slot_qa", "charInstIdList": [-1, 999]}, 404),
    ("completeUpgradeSpecialization", {"charInstId": 1}, 422),
])
def test_sparse_roles_strict_native_dto_and_unknown_sources(runtime, client, token, route, body, status):
    prepare(runtime)
    assert assign(client, token).status_code == 200
    runtime.sync(token)
    before = rows(runtime)
    response = post(client, token, route, body, "invalid")
    assert response.status_code == status and rows(runtime) == before


def test_active_trainee_cannot_move_and_clock_rewind_freezes_remaining_work(runtime, client, token):
    prepare(runtime)
    assert assign(client, token).status_code == 200
    assert start(client, token).status_code == 200
    clock(runtime, NOW + 2)
    before = runtime.sync(token)["user"]
    assert before["building"]["rooms"]["TRAINING"]["slot_qa"]["trainee"]["processPoint"] == 3
    stable = rows(runtime)
    assert assign(client, token, positions=[-1], key="remove-running").status_code == 409
    assert rows(runtime) == stable
    clock(runtime, NOW - 10)
    after = runtime.sync(token)["user"]
    assert after["building"] == before["building"]
    stable = rows(runtime)
    assert post(client, token, "completeUpgradeSpecialization", key="rewound").status_code == 409
    assert rows(runtime) == stable
    clock(runtime, NOW + 5)
    runtime.sync(token)
    assert assign(client, token, positions=[], key="clear-finished").status_code == 200
    assert state(runtime).room.trainee_id is None and len(state(runtime).events) == 1


def test_failure_after_cost_or_completion_rolls_back_every_table(runtime, client, token, monkeypatch):
    prepare(runtime)
    assert assign(client, token).status_code == 200
    runtime.sync(token)
    emit = training._emit

    def fail_start(ctx, name, **payload):
        if name == training.STARTED:
            raise DomainError("INJECTED", "Authored transaction failure", 503)
        return emit(ctx, name, **payload)

    before = rows(runtime)
    monkeypatch.setattr(training, "_emit", fail_start)
    assert start(client, token, key="failed-start").status_code == 503 and rows(runtime) == before
    monkeypatch.setattr(training, "_emit", emit)
    assert start(client, token).status_code == 200
    clock(runtime, NOW + 5)
    before = rows(runtime)

    def fail_complete(ctx, name, **payload):
        result = emit(ctx, name, **payload)
        if name == training.COMPLETED:
            raise DomainError("INJECTED", "Authored completion failure after subscribers", 503)
        return result

    monkeypatch.setattr(training, "_emit", fail_complete)
    assert post(client, token, "completeUpgradeSpecialization", key="failed-finish").status_code == 503
    assert rows(runtime) == before


@pytest.mark.parametrize("damage", ["uid", "due", "source", "event", "event-type", "skill", "room", "missing-table"])
def test_corrupt_candidate_is_refused_read_only_before_initialization(runtime, client, token, damage):
    prepare(runtime)
    assert assign(client, token).status_code == 200
    assert start(client, token).status_code == 200
    with runtime.database.transaction() as session:
        job = session.query(m.TrainingJob).one()
        if damage == "uid":
            job.uid = "foreign"
        elif damage == "due":
            job.due_at += 1
        elif damage == "source":
            definition = copy.deepcopy(job.definition)
            definition["source"]["levelUpCost"][0]["count"] = 1
            job.definition, job.definition_hash = definition, fingerprint(definition)
            event = session.get(m.DomainEvent, job.start_event_id)
            event.payload = {**event.payload, "definition_hash": job.definition_hash}
        elif damage == "event":
            session.delete(session.get(m.DomainEvent, job.start_event_id))
        elif damage == "event-type":
            event = session.get(m.DomainEvent, job.start_event_id)
            # SQLAlchemy's default JSON equality treats 1 and True as equal.
            # Force the intended on-disk corruption rather than a no-op ORM assignment.
            session.execute(m.DomainEvent.__table__.update().where(m.DomainEvent.id == event.id)
                            .values(payload={**event.payload, "value": True}))
        elif damage == "skill":
            session.query(m.OperatorSkill).filter_by(operator_id=1).one().training_complete_at += 1
        elif damage == "room":
            session.get(m.NativeTrainingRoom, 1).trainee_id = None
    runtime.database.close()
    if damage == "missing-table":
        with closing(sqlite3.connect(runtime.database.path)) as db:
            db.execute("DROP TABLE training_jobs")
            db.commit()
    before = rows(runtime)
    with pytest.raises(ValueError):
        Runtime(runtime.settings)
    assert rows(runtime) == before


def test_completed_skill_cannot_keep_an_unmanaged_timer(runtime, client, token):
    prepare(runtime)
    assert assign(client, token).status_code == 200
    assert start(client, token).status_code == 200
    clock(runtime, NOW + 5)
    runtime.sync(token)
    with runtime.database.transaction() as session:
        session.query(m.OperatorSkill).filter_by(operator_id=1).one().training_complete_at = NOW + 100
    before = rows(runtime)
    with pytest.raises(DomainError, match="训练来源"):
        runtime.sync(token)
    assert rows(runtime) == before


def test_gm_full_roster_cannot_overwrite_a_running_training_job(runtime, client, token):
    prepare(runtime)
    assert assign(client, token).status_code == 200
    assert start(client, token).status_code == 200
    before = rows(runtime)
    with pytest.raises(DomainError) as error, runtime.database.transaction() as session:
        accounts.complete_roster(Context(session, runtime.data, 1))
    assert error.value.code == "TRAINING_ACTIVE_GM_CONFLICT" and rows(runtime) == before


def test_deleted_training_tables_cannot_be_hidden_by_a_downgraded_stamp(runtime, client, token):
    prepare(runtime)
    assert assign(client, token).status_code == 200
    assert start(client, token).status_code == 200
    runtime.database.close()
    with closing(sqlite3.connect(runtime.database.path)) as db:
        db.execute("DROP TABLE training_jobs")
        db.execute("DROP TABLE native_training_rooms")
        db.execute("UPDATE alembic_version SET version_num='0064_mission_groups'")
        db.commit()
    before = rows(runtime)
    with pytest.raises(ValueError, match="训练保存版本"):
        Runtime(runtime.settings)
    assert rows(runtime) == before


def test_empty_current_training_table_must_have_all_declared_columns(runtime):
    runtime.database.close()
    with closing(sqlite3.connect(runtime.database.path)) as db:
        db.execute("ALTER TABLE native_training_rooms RENAME COLUMN uid TO missing_uid")
        db.commit()
    before = rows(runtime)
    with pytest.raises(ValueError, match="缺少已声明字段"):
        Runtime(runtime.settings)
    assert rows(runtime) == before


def test_foreign_operator_account_uid_and_sdk_cannot_use_another_training_room(runtime, client, token):
    prepare(runtime)
    with runtime.database.transaction() as session:
        actor = accounts.create_account(session, runtime.data, "Other")
        foreign = session.query(m.Operator).filter_by(account_id=actor.id).first().id
        other_token = accounts.login(session, runtime.settings, name="Other")["secret"]
        sdk = accounts.login(session, runtime.settings, name="Doctor", kind="sdk")["secret"]
        uid = actor.uid
    runtime.sync(token)
    runtime.sync(other_token)
    before = rows(runtime)
    assert assign(client, token, positions=[-1, foreign]).status_code == 404
    assert start(client, other_token).status_code == 409
    assert start(client, sdk).status_code in {401, 403}
    response = client.post("/building/upgradeSpecialization", json={"skillIndex": 0},
                           headers={"secret": token, "uid": uid, "seqnum": "wrong-uid"})
    assert response.status_code in {401, 403} and rows(runtime) == before


def test_room_preparation_is_explicit_audited_and_never_overwrites(runtime):
    with pytest.raises(DomainError), runtime.database.transaction() as session:
        training.prepare_room(Context(session, runtime.data, 1), "slot_qa", 3, preparation=" ")
    assert prepare(runtime)["roomSlotId"] == "slot_qa"
    before = rows(runtime)
    with pytest.raises(DomainError):
        prepare(runtime, level=1)
    assert rows(runtime) == before
    with runtime.database.transaction(write=False) as session:
        audit = session.query(m.AuditLog).filter_by(action="training-room-prepare").one()
        assert audit.account_id == 1 and audit.detail["level"] == 3


def test_preparation_refuses_legacy_assignment_even_without_a_room_row(runtime):
    with runtime.database.transaction() as session:
        session.add(m.BuildingOperatorAssignment(operator_id=1, account_id=1, room_id="slot_qa", slot=0, updated_at=NOW))
    before = rows(runtime)
    with pytest.raises(DomainError) as error:
        prepare(runtime)
    assert error.value.code == "TRAINING_ROOM_CONFLICT" and rows(runtime) == before


@pytest.mark.parametrize("damage", ["zero-null", "wrong-cost-key", "boolean-time", "duplicate-cost"])
def test_incomplete_concrete_mastery_source_never_becomes_free_or_default_training(runtime, client, token, damage):
    prepare(runtime)
    assert assign(client, token).status_code == 200
    source = runtime.data.character("char_synthetic")["skills"][0]["levelUpCostCond"][0]
    if damage == "zero-null":
        source["lvlUpTime"], source["levelUpCost"] = 0, None
    elif damage == "wrong-cost-key":
        source["lvlUpCost"] = source.pop("levelUpCost")
    elif damage == "boolean-time":
        source["lvlUpTime"] = True
    else:
        source["levelUpCost"].append(copy.deepcopy(source["levelUpCost"][0]))
    runtime.sync(token)
    before = rows(runtime)
    assert start(client, token, key="invalid-concrete-source").status_code == 503
    assert rows(runtime) == before


@pytest.fixture
def admin(runtime):
    with TestClient(create_admin_app(runtime), base_url="http://127.0.0.1:8080") as result:
        result.headers["x-csrf-token"] = result.get("/api/session").json()["csrf"]
        yield result


def test_admin_prepares_room_with_csrf_reason_audit_and_no_overwrite(runtime, admin):
    body = {"accountId": 1, "action": "prepare-training-room", "id": "slot_qa", "value": 3, "title": "Authored local room"}
    before = rows(runtime)
    assert admin.post("/api/gm", json=body, headers={"x-csrf-token": ""}).status_code == 403
    assert admin.post("/api/gm", json={**body, "id": None}).status_code == 422
    assert admin.post("/api/gm", json={**body, "title": " "}).status_code == 400
    assert rows(runtime) == before
    response = admin.post("/api/gm", json=body)
    assert response.status_code == 200 and response.json()["trainingRoom"]["roomSlotId"] == "slot_qa"
    before = rows(runtime)
    assert admin.post("/api/gm", json=body).status_code == 409 and rows(runtime) == before
    view = admin.get("/api/accounts/1").json()["training"]
    assert view["room"]["level"] == 3 and view["jobs"] == [] and rows(runtime) == before
    with runtime.database.transaction(write=False) as session:
        assert session.query(m.AuditLog).filter_by(actor="admin", action="prepare-training-room").count() == 1
        assert session.query(m.AuditLog).filter_by(actor="admin", action="training-room-prepare").count() == 1


def test_admin_due_view_is_read_only_and_game_sync_registers_completion(runtime, client, token, admin):
    prepare(runtime)
    assert assign(client, token).status_code == 200
    assert start(client, token).status_code == 200
    clock(runtime, NOW + 5)
    before = rows(runtime)
    view = admin.get("/api/accounts/1").json()["training"]
    assert view["jobs"][0]["state"] == "DUE" and view["jobs"][0]["settledAt"] is None
    assert rows(runtime) == before
    response = admin.post("/api/gm", json={"accountId": 1, "action": "complete-roster"})
    assert response.status_code == 409 and rows(runtime) == before
    assert post(client, token, "sync", key="due-game-sync").status_code == 200
    view = admin.get("/api/accounts/1").json()["training"]
    assert view["jobs"][0]["state"] == "COMPLETED" and view["jobs"][0]["settledAt"] == NOW + 5
    assert len(state(runtime).events) == 1


def test_additive_0064_migration_preserves_all_prior_business_rows(runtime, token):
    runtime.sync(token)
    runtime.database.close()
    with closing(sqlite3.connect(runtime.database.path)) as db:
        db.execute("DROP TABLE training_jobs")
        db.execute("DROP TABLE native_training_rooms")
        db.execute("UPDATE alembic_version SET version_num='0064_mission_groups'")
        db.commit()
    before = rows(runtime)
    restarted = Runtime(runtime.settings)
    try:
        after = rows(restarted)
        assert after["native_training_rooms"] == after["training_jobs"] == []
        assert after["alembic_version"] == [(REVISION,)]
        assert {k: v for k, v in after.items() if k not in {"alembic_version", "native_training_rooms", "training_jobs"}} == {
            k: v for k, v in before.items() if k != "alembic_version"}
    finally:
        restarted.database.close()


def test_restore_candidate_training_validation_precedes_active_replacement(runtime, client, token, monkeypatch):
    from terralocal.server.services import backups

    prepare(runtime)
    assert assign(client, token).status_code == 200
    assert start(client, token).status_code == 200
    service = backups.BackupService(runtime)
    path = service.directory / "manual-20261220T000000.000000Z.sqlite3"
    runtime.database.backup(path)
    with closing(sqlite3.connect(path)) as db:
        db.execute("UPDATE training_jobs SET uid='foreign'")
        db.commit()
    saved = SimpleNamespace(path=path, info=backups._configuration_hashes(runtime))
    monkeypatch.setattr(backups, "_read_snapshot", lambda *args, **kwargs: saved)
    monkeypatch.setattr(backups, "_check_copied_database", lambda *args: None)
    monkeypatch.setattr(backups, "_sha256", lambda *args: pytest.fail("File SHA must not run"))
    before = rows(runtime)
    with pytest.raises(ValueError):
        service.restore(path.name)
    assert rows(runtime) == before
