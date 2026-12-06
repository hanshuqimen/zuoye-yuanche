"""Atomicity, frozen ownership, retry and recovery for qualifying battle counts."""

import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy

import pytest
import test_module_event_battles as fixtures
from fastapi.testclient import TestClient
from test_character_templates import BASE, PATCH
from test_module_profession_exclusion import mission_id, progress
from test_module_unlock import unlock
from test_native_battle_finish import complete, encoded
from test_native_battle_start import begin
from test_native_battle_usage import database_rows
from test_native_replay import save as save_replay
from test_template_battles import logged
from test_template_formations import body as formation_body
from test_template_formations import save as save_formation
from test_template_module_cumulative import start_payload

from terralocal.server.domain import module_event_battles as battles
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.persistence.database import Database
from terralocal.server.services.backups import backup_existing_save, recover_backup
from terralocal.server.services.runtime import Runtime

threshold_task = fixtures.threshold_task


@pytest.mark.parametrize("case", ["absent", "null", "empty", "zero", "wrong-key", "char-pool", "runtime-pool"])
def test_missing_or_other_counter_pools_cannot_qualify(threshold_task, case):
    runtime, token, actor, key, _ = threshold_task
    stats = fixtures.telemetry(key)
    if case == "absent":
        stats.pop("extraBattleInfo")
    elif case == "null":
        stats["extraBattleInfo"] = None
    elif case == "empty":
        stats["extraBattleInfo"] = []
    elif case == "zero":
        stats["extraBattleInfo"][0]["Value"] = 0
    elif case == "wrong-key":
        stats["extraBattleInfo"][0]["Key"] += "_other"
    elif case == "char-pool":
        stats.pop("extraBattleInfo")
        stats["charStats"][0]["Value"] = 30
    else:
        stats["extraBattleInfoStats"] = stats.pop("extraBattleInfo")
    with TestClient(create_game_app(runtime)) as client:
        assert fixtures.settle(client, token, actor, key, stats=stats)[1].status_code == 200
    assert progress(runtime, token, actor)["value"] == 0


@pytest.mark.parametrize("case", ["bool", "negative", "excess", "duplicate"])
def test_malformed_selected_counts_roll_back_entire_request(threshold_task, case):
    runtime, token, actor, key, _ = threshold_task
    stats = fixtures.telemetry(key)
    if case == "duplicate":
        stats["extraBattleInfo"] *= 2
    else:
        stats["extraBattleInfo"][0]["Value"] = {"bool": True, "negative": -1, "excess": 100001}[case]
    with TestClient(create_game_app(runtime)) as client:
        ident = begin(client, token, start_payload(template=actor)).json()["battleId"]
        held = database_rows(runtime)
        response = complete(client, token, encoded(ident, state=3, trace_changes={"stats": stats}))
        assert response.status_code == 400 and database_rows(runtime) == held


def test_concurrent_retry_and_equivalent_wire_pools_count_only_one_battle(threshold_task):
    runtime, token, actor, key, _ = threshold_task
    with TestClient(create_game_app(runtime)) as client:
        ident = begin(client, token, start_payload(template=actor)).json()["battleId"]
        request = encoded(ident, state=3, trace_changes={"stats": fixtures.telemetry(key)})
        with ThreadPoolExecutor(max_workers=2) as pool:
            replies = list(pool.map(lambda seq: complete(client, token, request, key=seq), ["first", "parallel"]))
        assert all(r.status_code == 200 for r in replies), [r.text for r in replies]
        stats = fixtures.telemetry(key)
        stats["extraBattleInfo"] = {key: 3, "unrelated-event": 99}
        assert complete(client, token, encoded(ident, state=3, trace_changes={"stats": stats}), key="equivalent").status_code == 200
        held = database_rows(runtime)
        conflict = complete(client, token, encoded(ident, state=3,
            trace_changes={"stats": fixtures.telemetry(key, 4)}), key="conflict")
        assert conflict.status_code == 409 and database_rows(runtime) == held
    assert progress(runtime, token, actor) == {"value": 1, "target": 2}
    with runtime.database.transaction(write=False) as session:
        assert session.query(m.ModuleMissionEvent).filter_by(mission_id=mission_id(actor)).count() == 1


def test_module_materials_wait_for_the_declared_number_of_battles(threshold_task):
    runtime, token, actor, key, _ = threshold_task
    module = "module_owned" if actor == BASE else "module_patch"
    args = {"equipId": module, "templateId": None if actor == BASE else PATCH}
    with TestClient(create_game_app(runtime)) as client:
        assert fixtures.settle(client, token, actor, key)[1].status_code == 200
        held = database_rows(runtime)
        assert unlock(client, token, seq="pending", **args).status_code == 409
        assert database_rows(runtime) == held
        assert fixtures.settle(client, token, actor, key, name="second")[1].status_code == 200
        response = unlock(client, token, seq="ready", **args)
        assert response.status_code == 200, response.text
    with runtime.database.transaction(write=False) as session:
        assert session.get(m.InventoryItem, (1, "material")).count == 18
        assert session.query(m.OperatorModule).filter_by(operator_id=1, module_id=module).one().unlocked


def test_failure_after_event_insert_rolls_back_progress_and_settlement(threshold_task, monkeypatch):
    runtime, token, actor, key, _ = threshold_task
    original, injected = battles.credit, []

    def fail(*args):
        original(*args)
        assert args[0].session.query(m.ModuleMissionEvent).filter_by(mission_id=mission_id(actor)).count() == 1
        injected.append(True)
        raise RuntimeError("Authored failure after threshold event insertion")

    with TestClient(create_game_app(runtime), raise_server_exceptions=False) as client:
        ident = begin(client, token, start_payload(template=actor)).json()["battleId"]
        held = database_rows(runtime)
        request = encoded(ident, state=3, trace_changes={"stats": fixtures.telemetry(key)})
        with monkeypatch.context() as local:
            local.setattr(battles, "credit", fail)
            assert complete(client, token, request).status_code == 500
        assert injected and database_rows(runtime) == held
        assert complete(client, token, request).status_code == 200
    assert progress(runtime, token, actor)["value"] == 1


@pytest.mark.parametrize("damage", ["policy", "empty", "target", "threshold", "basis", "counter", "observed", "progress", "codec"])
def test_resigned_bad_sources_fail_readonly_startup(threshold_task, damage, monkeypatch):
    runtime, token, actor, key, _ = threshold_task
    with TestClient(create_game_app(runtime)) as client:
        ident, reply = fixtures.settle(client, token, actor, key)
        assert reply.status_code == 200
    runtime.database.close()
    with sqlite3.connect(runtime.settings.database_path) as db:
        context = json.loads(db.execute("SELECT native_context FROM battle_sessions WHERE id=?", (ident,)).fetchone()[0])
        saved = context[battles.KEY]
        entry = saved["value"]["entries"][0]
        old_hash = entry["rule_hash"]
        if damage == "policy":
            saved["value"]["policy"] = "unknown"
        elif damage == "empty":
            saved["value"]["entries"] = []
        elif damage == "target":
            entry["rule"]["parameters"][0], entry["rule"]["target"] = "9", 9
            db.execute("UPDATE module_mission_progress SET target=9")
        elif damage == "threshold":
            entry["rule"]["parameters"][3] = "2"
        elif damage == "basis":
            entry["rule"]["basis"]["level"] = 99
        elif damage == "counter":
            context[battles.FACTS]["values"] = [[key, 2]]
        elif damage == "observed":
            db.execute("UPDATE module_mission_events SET observed_count=4")
        elif damage == "progress":
            db.execute("UPDATE module_mission_progress SET progress=2")
        else:
            context[battles.FACTS]["codec"] = "cn-android-2.7.71-module-events-v2"
        entry["rule_hash"] = fingerprint(entry["rule"])
        for table in ("module_mission_progress", "module_mission_events"):
            db.execute('UPDATE "' + table + '" SET rule_hash=? WHERE rule_hash=?', (entry["rule_hash"], old_hash))
        saved["hash"] = fingerprint(saved["value"])
        context[battles.FACTS_HASH] = fingerprint(context[battles.FACTS])
        db.execute("UPDATE battle_sessions SET native_context=? WHERE id=?", (json.dumps(context), ident))
    held, writable = runtime.settings.database_path.read_bytes(), []
    monkeypatch.setattr(Database, "initialize", lambda self: writable.append(True))
    with pytest.raises(ValueError):
        Runtime(runtime.settings)
    assert not writable and runtime.settings.database_path.read_bytes() == held


def test_empty_active_admission_cannot_hide_the_task(threshold_task, monkeypatch):
    runtime, token, actor, key, _ = threshold_task
    with TestClient(create_game_app(runtime)) as client:
        ident = begin(client, token, start_payload(template=actor)).json()["battleId"]
        with runtime.database.transaction() as session:
            source = session.get(m.BattleSession, ident)
            context = deepcopy(source.native_context)
            context[battles.KEY]["value"]["entries"] = []
            context[battles.KEY]["hash"] = fingerprint(context[battles.KEY]["value"])
            source.native_context = context
        held = database_rows(runtime)
        reply = complete(client, token, encoded(ident, state=3, trace_changes={"stats": fixtures.telemetry(key)}))
        assert reply.status_code == 503 and database_rows(runtime) == held
    runtime.database.close()
    held, writable = runtime.settings.database_path.read_bytes(), []
    monkeypatch.setattr(Database, "initialize", lambda self: writable.append(True))
    with pytest.raises(ValueError):
        Runtime(runtime.settings)
    assert not writable and runtime.settings.database_path.read_bytes() == held


def test_old_unadmitted_battle_cannot_be_backfilled(threshold_task):
    runtime, token, actor, key, _ = threshold_task
    with TestClient(create_game_app(runtime)) as client:
        ident = begin(client, token, start_payload(template=actor)).json()["battleId"]
        with runtime.database.transaction() as session:
            source = session.get(m.BattleSession, ident)
            source.native_context = {k: v for k, v in source.native_context.items() if k != battles.KEY}
        assert complete(client, token, encoded(ident, state=3, trace_changes={"stats": fixtures.telemetry(key)})).status_code == 200
    assert progress(runtime, token, actor)["value"] == 0
    with runtime.database.transaction(write=False) as session:
        assert battles.FACTS not in session.get(m.BattleSession, ident).native_context


def test_partial_battle_count_survives_true_backup_restore(threshold_task, tmp_path):
    runtime, token, actor, key, _ = threshold_task
    with TestClient(create_game_app(runtime)) as client:
        assert fixtures.settle(client, token, actor, key)[1].status_code == 200
    held = database_rows(runtime)
    backup = backup_existing_save(runtime.settings)
    target = tmp_path / "restored/owned.sqlite3"
    recover_backup(runtime.settings, backup["name"], target)
    with sqlite3.connect(target) as db:
        for table, rows in held.items():
            assert db.execute('SELECT * FROM "' + table + '" ORDER BY rowid').fetchall() == rows


@pytest.mark.parametrize("threshold_task", [(BASE, "fall", True), (PATCH, "fall", True),
    (BASE, "death", True), (PATCH, "death", True), (BASE, "retrigger", True)], indirect=True)
def test_proxy_uses_saved_owner_and_counts_another_qualifying_battle(threshold_task):
    runtime, token, actor, key, _ = threshold_task
    with TestClient(create_game_app(runtime)) as client:
        first, reply = fixtures.settle(client, token, actor, key)
        assert reply.status_code == 200
        replay = logged(template=actor, skill="skill" if actor == BASE else "patch_second", index=0 if actor == BASE else 1)
        assert save_replay(client, token, first, replay).status_code == 200
        other = PATCH if actor == BASE else BASE
        assert save_formation(client, token, formation_body(current=other, patch_skill=1), seq="other-form").status_code == 200
        payload = start_payload(template=actor)
        payload["isReplay"], payload["squad"]["name"] = True, None
        reply = begin(client, token, payload, key="proxy-start")
        assert reply.status_code == 200, reply.text
        latest = reply.json()["battleId"]
        reply = complete(client, token, encoded(latest, state=3,
            trace_changes={"stats": fixtures.telemetry(key)}), key="proxy-finish")
        assert reply.status_code == 200, reply.text
    assert progress(runtime, token, actor) == {"value": 2, "target": 2}
    with runtime.database.transaction(write=False) as session:
        source = session.get(m.BattleSession, latest)
        assert source.native_context["formation_mode"] == "AUTO_BATTLE"
        assert source.native_context["replay_source_battle_id"] == first
        assert session.query(m.ModuleMissionProgress).filter_by(mission_id=mission_id(actor)).one().battle_id == latest
