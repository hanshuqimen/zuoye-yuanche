"""Pinned fall-down formation tasks and the selected per-entity bind selector."""

import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy

import pytest
from fastapi.testclient import TestClient
from test_character_templates import BASE, PATCH
from test_module_event_missions import event_task as _event_task
from test_module_event_missions import settle, stats
from test_module_profession_exclusion import mission_id, progress
from test_native_battle_finish import complete, encoded
from test_native_battle_start import begin
from test_native_battle_usage import database_rows
from test_template_formations import body as formation_body
from test_template_formations import save as save_formation
from test_template_module_cumulative import start_payload

from terralocal.server.domain import module_event_missions as events
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.persistence.database import Database
from terralocal.server.protocol.delta import apply
from terralocal.server.protocol.sync import SyncDataAssembler
from terralocal.server.services.backups import backup_existing_save, recover_backup
from terralocal.server.services.runtime import Runtime

FALL = "SIMPLE,enemy_synthetic,fall_down"
BIND = "SIMPLE,*,output_unmovable"
event_task = _event_task
pytestmark = pytest.mark.parametrize("event_task", [(BASE, FALL), (PATCH, FALL), (BASE, BIND), (PATCH, BIND)], indirect=True)


def telemetry(key, *, deploy=True):
    result = stats(key)
    if not deploy:
        result["charStats"] = []
    if key == BIND:
        result["extraBattleInfo"] = [{"Key": "SIMPLE,enemy_a,output_unmovable", "Value": 1},
                                   {"Key": "SIMPLE,enemy_b,output_unmovable", "Value": 1}]
    return result


def test_matching_simple_stage_task_survives_cold(event_task):
    runtime, token, actor, key = event_task
    with TestClient(create_game_app(runtime)) as client:
        _, _, response = settle(client, runtime, token, actor, telemetry(key, deploy=key == BIND))
        assert response.status_code == 200, response.text
    assert progress(runtime, token, actor) == {"value": 1, "target": 1}
    held = deepcopy(runtime.sync(token)["user"])
    runtime.database.close()
    cold = Runtime(runtime.settings)
    try:
        assert cold.sync(token)["user"] == held
    finally:
        cold.database.close()


@pytest.mark.parametrize("pool", ["absent", "null", "zero"])
def test_deployment_is_required_only_for_the_bind_task(event_task, pool):
    runtime, token, actor, key = event_task
    value = telemetry(key)
    if pool == "absent":
        value.pop("charStats")
    elif pool == "null":
        value["charStats"] = None
    else:
        value["charStats"][0]["Value"] = 0
    with TestClient(create_game_app(runtime)) as client:
        _, before, response = settle(client, runtime, token, actor, value)
        assert response.status_code == 200, response.text
        assert apply(before, response.json()["playerDataDelta"]) == runtime.sync(token)["user"]
    assert progress(runtime, token, actor)["value"] == (0 if key == BIND else 1)


@pytest.mark.parametrize("case", ["absent", "null", "empty", "below", "wrong-name", "two-stars", "failure", "stage"])
def test_event_and_clear_boundaries(event_task, case):
    runtime, token, actor, key = event_task
    value, state, stage = telemetry(key), 3, "test_1"
    if case == "absent":
        value.pop("extraBattleInfo")
    elif case == "null":
        value["extraBattleInfo"] = None
    elif case == "empty":
        value["extraBattleInfo"] = []
    elif case == "below":
        value["extraBattleInfo"][0]["Value"] = 0
    elif case == "wrong-name":
        for row in value["extraBattleInfo"]:
            row["Key"] += "_wrong"
    elif case == "two-stars":
        state = 2
    elif case == "failure":
        state = 1
    else:
        stage = "test_2"
    with TestClient(create_game_app(runtime)) as client:
        assert settle(client, runtime, token, actor, value, state=state, stage=stage)[2].status_code == 200
    assert progress(runtime, token, actor)["value"] == 0


def test_another_saved_form_cannot_credit_a_formation_only_task(event_task):
    runtime, token, actor, key = event_task
    other = PATCH if actor == BASE else BASE
    with TestClient(create_game_app(runtime)) as client:
        response = save_formation(client, token, formation_body(current=other, patch_skill=1), seq="wrong-form")
        assert response.status_code == 200
        assert settle(client, runtime, token, other, telemetry(key))[2].status_code == 200
    assert progress(runtime, token, actor)["value"] == 0


def test_concurrency_keeps_raw_entity_facts_and_retries_compare_them(event_task):
    runtime, token, actor, key = event_task
    value = telemetry(key)
    with TestClient(create_game_app(runtime)) as client:
        ident = begin(client, token, start_payload(template=actor)).json()["battleId"]
        request = encoded(ident, state=3, trace_changes={"stats": value})
        with ThreadPoolExecutor(max_workers=2) as pool:
            replies = list(pool.map(lambda seq: complete(client, token, request, key=seq), ["finish-a", "finish-b"]))
        assert all(r.status_code == 200 for r in replies), [r.text for r in replies]
        value["extraBattleInfo"] = {r["Key"]: r["Value"] for r in value["extraBattleInfo"]}
        assert complete(client, token, encoded(ident, state=3, trace_changes={"stats": value}), key="equivalent").status_code == 200
        held = database_rows(runtime)
        value["extraBattleInfo"][next(iter(value["extraBattleInfo"]))] += 1
        response = complete(client, token, encoded(ident, state=3, trace_changes={"stats": value}), key="conflict")
        assert response.status_code == 409 and database_rows(runtime) == held
    with runtime.database.transaction(write=False) as session:
        source = session.get(m.BattleSession, ident)
        assert source.native_context[events.FACTS]["codec"] == "cn-android-2.7.71-module-events-v2"
        assert len(source.native_context[events.FACTS]["values"]) == (2 if key == BIND else 1)
        assert session.query(m.ModuleMissionEvent).filter_by(mission_id=mission_id(actor)).count() == 1


def test_old_v1_empty_admission_never_backfills_simple_progress(event_task):
    runtime, token, actor, key = event_task
    with TestClient(create_game_app(runtime)) as client:
        ident = begin(client, token, start_payload(template=actor)).json()["battleId"]
        with runtime.database.transaction() as session:
            source = session.get(m.BattleSession, ident)
            context = deepcopy(source.native_context)
            value = context[events.KEY]["value"]
            value["policy"], value["members"], value["entries"] = events.POLICY, [], []
            context[events.KEY]["hash"] = fingerprint(value)
            source.native_context = context
        assert complete(client, token, encoded(ident, state=3, trace_changes={"stats": telemetry(key)})).status_code == 200
    assert progress(runtime, token, actor)["value"] == 0
    held = runtime.sync(token)["user"]
    runtime.database.close()
    cold = Runtime(runtime.settings)
    try:
        assert cold.sync(token)["user"] == held
    finally:
        cold.database.close()


def test_late_response_failure_rolls_back_simple_completion(event_task, monkeypatch):
    runtime, token, actor, key = event_task
    original, injected = SyncDataAssembler.assemble, []

    def fail(assembler):
        if assembler.ctx.session.query(m.ModuleMissionEvent).filter_by(mission_id=mission_id(actor)).count():
            injected.append(True)
            raise RuntimeError("Authored late SIMPLE response failure")
        return original(assembler)

    with TestClient(create_game_app(runtime), raise_server_exceptions=False) as client:
        ident = begin(client, token, start_payload(template=actor)).json()["battleId"]
        held = database_rows(runtime)
        with monkeypatch.context() as local:
            local.setattr(SyncDataAssembler, "assemble", fail)
            response = complete(client, token, encoded(ident, state=3, trace_changes={"stats": telemetry(key)}))
        assert injected and response.status_code == 500 and database_rows(runtime) == held
        assert complete(client, token, encoded(ident, state=3, trace_changes={"stats": telemetry(key)})).status_code == 200


@pytest.mark.parametrize("damage", ["admission-version", "codec", "counter", "observed", "entity"])
def test_resigned_corruption_fails_read_only_preflight(event_task, damage, monkeypatch):
    runtime, token, actor, key = event_task
    with TestClient(create_game_app(runtime)) as client:
        ident, _, response = settle(client, runtime, token, actor, telemetry(key))
        assert response.status_code == 200
    runtime.database.close()
    with sqlite3.connect(runtime.settings.database_path) as db:
        context = json.loads(db.execute("SELECT native_context FROM battle_sessions WHERE id=?", (ident,)).fetchone()[0])
        if damage == "admission-version":
            context[events.KEY]["value"]["policy"] = events.POLICY
            context[events.KEY]["hash"] = fingerprint(context[events.KEY]["value"])
        elif damage == "codec":
            context[events.FACTS]["codec"] = "cn-android-2.7.71-module-events-v1"
        elif damage == "counter":
            context[events.FACTS]["values"][0][1] = 0
        elif damage == "entity":
            context[events.FACTS]["values"][0][0] = "SIMPLE,,wrong_event"
        else:
            db.execute("UPDATE module_mission_events SET observed_count=99 WHERE mission_id=?", (mission_id(actor),))
        context[events.FACTS_HASH] = fingerprint(context[events.FACTS])
        db.execute("UPDATE battle_sessions SET native_context=? WHERE id=?", (json.dumps(context), ident))
    held, writable = runtime.settings.database_path.read_bytes(), []
    monkeypatch.setattr(Database, "initialize", lambda self: writable.append(True))
    with pytest.raises(ValueError):
        Runtime(runtime.settings)
    assert not writable and runtime.settings.database_path.read_bytes() == held


def test_completed_simple_tasks_survive_real_backup_restore(event_task, tmp_path):
    runtime, token, actor, key = event_task
    with TestClient(create_game_app(runtime)) as client:
        assert settle(client, runtime, token, actor, telemetry(key))[2].status_code == 200
    held = database_rows(runtime)
    backup = backup_existing_save(runtime.settings)
    target = tmp_path / "restored/owned.sqlite3"
    recover_backup(runtime.settings, backup["name"], target)
    with sqlite3.connect(target) as db:
        for table, rows in held.items():
            assert db.execute('SELECT * FROM "' + table + '" ORDER BY rowid').fetchall() == rows
