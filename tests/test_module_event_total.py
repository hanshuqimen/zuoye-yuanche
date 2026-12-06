"""Cumulative event progress is reconstructed from unique owned settlements."""

import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy

import pytest
from fastapi.testclient import TestClient
from test_character_templates import BASE, PATCH, qualify
from test_module_catalog import write_tables
from test_module_profession_exclusion import mission_id, progress
from test_module_profession_exclusion import tables as profession_tables
from test_module_unlock import unlock
from test_native_battle_finish import complete, encoded
from test_native_battle_start import begin, login
from test_native_battle_usage import database_rows
from test_template_formations import body as formation_body
from test_template_formations import save as save_formation
from test_template_module_cumulative import start_payload

from terralocal.config import Settings
from terralocal.server.domain import accounts
from terralocal.server.domain import module_event_totals as totals
from terralocal.server.gamedata import import_data
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.persistence.database import Database
from terralocal.server.protocol.delta import apply
from terralocal.server.protocol.sync import SyncDataAssembler
from terralocal.server.services.backups import backup_existing_save, recover_backup
from terralocal.server.services.runtime import Runtime

TOKEN = "token_synthetic"


@pytest.fixture(params=[(BASE, "death"), (PATCH, "death"), (BASE, "projectile"), (BASE, "spawn")])
def total_task(tmp_path, request):
    parameters = request.param
    actor, kind = parameters[:2]
    proxy = len(parameters) == 3 and parameters[2]
    value = profession_tables(actor, proxy=proxy)
    key = {"death": "DEATHDETAIL," + actor + ",BOSS,ELITE",
           "projectile": "PROJECTILEBORN," + actor + ",projectile_synthetic",
           "spawn": "SPAWN," + TOKEN}[kind]
    value["character_table"][BASE]["displayTokenDict"] = {TOKEN: True}
    row = value["uniequip_table"]["missionList"][mission_id(actor)]
    row.update(template="EquipmentEventTotal", paramList=[actor, key, "5"], jumpStageId=None,
               desc="Authored non-assist owner's five cumulative event observations")
    write_tables(tmp_path / "source", value)
    manifest = import_data(tmp_path / "source", tmp_path / "data/cache")
    settings = Settings(data_dir=tmp_path / "data", gamedata_hash=manifest["hash"], tls=False)
    settings.save()
    runtime = Runtime(settings)
    runtime.drop_rules = {stage: {"rewards": [], "first_rewards": []} for stage in ("test_1", "test_2")}
    with runtime.database.transaction() as session:
        clock = session.get(m.ServerClockState, 1)
        clock.mode, clock.fixed_at = "fixed", 1_800_000_000
        accounts.create_account(session, runtime.data, "Doctor")
        op = session.get(m.Operator, 1)
        op.evolve_phase, op.level = 2, 4
        session.get(m.SanityState, 1).current = 200
        session.add(m.InventoryItem(account_id=1, item_id="material", count=20))
        if proxy:
            session.add(m.StageProgress(account_id=1, stage_id="tr_06", stars=2, unlocked=True))
    qualify(runtime, at=1_800_000_000)
    token = login(runtime)
    with TestClient(create_game_app(runtime)) as client:
        assert save_formation(client, token, formation_body(current=actor, patch_skill=1)).status_code == 200
    yield runtime, token, actor, key
    runtime.database.close()


def telemetry(key, count):
    return {"extraBattleInfo": [{"Key": key, "Value": count}]}


def settle(client, runtime, token, actor, key, count=3, *, name="first", state=3):
    response = begin(client, token, start_payload(template=actor), key="start-" + name)
    assert response.status_code == 200, response.text
    ident = response.json()["battleId"]
    before = runtime.sync(token)["user"]
    response = complete(client, token, encoded(ident, state=state,
        trace_changes={"stats": telemetry(key, count)}), key="finish-" + name)
    return ident, before, response


def test_partial_cold_accumulation_caps_and_keeps_unique_sources(total_task):
    runtime, token, actor, key = total_task
    with TestClient(create_game_app(runtime)) as client:
        _, before, response = settle(client, runtime, token, actor, key)
        assert response.status_code == 200, response.text
        assert apply(before, response.json()["playerDataDelta"]) == runtime.sync(token)["user"]
        assert progress(runtime, token, actor) == {"value": 3, "target": 5}
    held = deepcopy(runtime.sync(token)["user"])
    runtime.database.close()
    cold = Runtime(runtime.settings)
    cold.drop_rules = runtime.drop_rules
    try:
        assert cold.sync(token)["user"] == held
        with TestClient(create_game_app(cold)) as client:
            latest, _, response = settle(client, cold, token, actor, key, 4, name="second")
            assert response.status_code == 200, response.text
            assert progress(cold, token, actor) == {"value": 5, "target": 5}
            assert settle(client, cold, token, actor, key, 9, name="completed")[2].status_code == 200
        with cold.database.transaction(write=False) as session:
            events = session.query(m.ModuleMissionEvent).filter_by(mission_id=mission_id(actor)).all()
            assert len(events) == 2 and sorted(e.observed_count for e in events) == [3, 4]
            assert session.query(m.ModuleMissionProgress).filter_by(mission_id=mission_id(actor)).one().battle_id == latest
    finally:
        cold.database.close()


@pytest.mark.parametrize("case", ["absent", "null", "empty", "zero", "wrong-key", "char-pool", "runtime-pool", "failure"])
def test_only_selected_extra_event_facts_count(total_task, case):
    runtime, token, actor, key = total_task
    value, state = telemetry(key, 3), 3
    if case == "absent":
        value = {}
    elif case == "null":
        value["extraBattleInfo"] = None
    elif case == "empty":
        value["extraBattleInfo"] = []
    elif case == "zero":
        value = telemetry(key, 0)
    elif case == "wrong-key":
        value = telemetry(key + "_wrong", 30)
    elif case == "char-pool":
        value = {"charStats": [{"Key": {"charId": TOKEN, "counterType": "SPAWN"}, "Value": 30}]}
    elif case == "runtime-pool":
        value["extraBattleInfoStats"] = value.pop("extraBattleInfo")
    else:
        state = 1
    with TestClient(create_game_app(runtime)) as client:
        ident = begin(client, token, start_payload(template=actor)).json()["battleId"]
        response = complete(client, token, encoded(ident, state=state, trace_changes={"stats": value}))
        assert response.status_code == 200, response.text
    assert progress(runtime, token, actor)["value"] == 0


def test_two_star_clear_and_high_counts_use_declared_target(total_task):
    runtime, token, actor, key = total_task
    with TestClient(create_game_app(runtime)) as client:
        assert settle(client, runtime, token, actor, key, 100000, state=2)[2].status_code == 200
    assert progress(runtime, token, actor) == {"value": 5, "target": 5}
    runtime.database.close()
    cold = Runtime(runtime.settings)
    try:
        assert progress(cold, token, actor)["value"] == 5
    finally:
        cold.database.close()


def test_concurrency_and_equivalent_pool_retry_do_not_double_credit(total_task):
    runtime, token, actor, key = total_task
    with TestClient(create_game_app(runtime)) as client:
        ident = begin(client, token, start_payload(template=actor)).json()["battleId"]
        request = encoded(ident, state=3, trace_changes={"stats": telemetry(key, 3)})
        with ThreadPoolExecutor(max_workers=2) as pool:
            replies = list(pool.map(lambda seq: complete(client, token, request, key=seq), ["finish-a", "finish-b"]))
        assert all(r.status_code == 200 for r in replies), [r.text for r in replies]
        value = {"extraBattleInfo": {key: 3, "unrelated-private-event": 50}}
        reply = complete(client, token, encoded(ident, state=3, trace_changes={"stats": value}), key="equivalent")
        assert reply.status_code == 200, reply.text
        held = database_rows(runtime)
        reply = complete(client, token, encoded(ident, state=3, trace_changes={"stats": telemetry(key, 4)}), key="conflict")
        assert reply.status_code == 409 and database_rows(runtime) == held
    assert progress(runtime, token, actor)["value"] == 3
    with runtime.database.transaction(write=False) as session:
        assert session.query(m.ModuleMissionEvent).filter_by(mission_id=mission_id(actor)).count() == 1
        assert session.get(m.BattleSession, ident).native_context[totals.FACTS]["values"] == [[key, 3]]


def test_material_unlock_waits_for_cumulative_target(total_task):
    runtime, token, actor, key = total_task
    module = "module_owned" if actor == BASE else "module_patch"
    kwargs = {"equipId": module, "templateId": None if actor == BASE else PATCH}
    with TestClient(create_game_app(runtime)) as client:
        assert settle(client, runtime, token, actor, key)[2].status_code == 200
        held = database_rows(runtime)
        assert unlock(client, token, seq="pending", **kwargs).status_code == 409
        assert database_rows(runtime) == held
        assert settle(client, runtime, token, actor, key, 4, name="second")[2].status_code == 200
        response = unlock(client, token, seq="complete", **kwargs)
        assert response.status_code == 200, response.text
    with runtime.database.transaction(write=False) as session:
        assert session.get(m.InventoryItem, (1, "material")).count == 18
        assert session.query(m.OperatorModule).filter_by(operator_id=1, module_id=module).one().unlocked


def test_old_start_cannot_be_backfilled(total_task):
    runtime, token, actor, key = total_task
    with TestClient(create_game_app(runtime)) as client:
        ident = begin(client, token, start_payload(template=actor)).json()["battleId"]
        with runtime.database.transaction() as session:
            source = session.get(m.BattleSession, ident)
            source.native_context = {k: v for k, v in source.native_context.items() if k != totals.KEY}
        assert complete(client, token, encoded(ident, state=3, trace_changes={"stats": telemetry(key, 5)})).status_code == 200
    assert progress(runtime, token, actor)["value"] == 0
    with runtime.database.transaction(write=False) as session:
        assert totals.FACTS not in session.get(m.BattleSession, ident).native_context


def test_response_failure_rolls_back_partial_event_progress(total_task, monkeypatch):
    runtime, token, actor, key = total_task
    injected, original = [], SyncDataAssembler.assemble

    def fail(assembler):
        if assembler.ctx.session.query(m.ModuleMissionEvent).filter_by(mission_id=mission_id(actor)).count():
            injected.append(True)
            raise RuntimeError("Authored late cumulative event failure")
        return original(assembler)

    with TestClient(create_game_app(runtime), raise_server_exceptions=False) as client:
        ident = begin(client, token, start_payload(template=actor)).json()["battleId"]
        held = database_rows(runtime)
        with monkeypatch.context() as local:
            local.setattr(SyncDataAssembler, "assemble", fail)
            response = complete(client, token, encoded(ident, state=3, trace_changes={"stats": telemetry(key, 3)}))
        assert injected and response.status_code == 500 and database_rows(runtime) == held
        assert complete(client, token, encoded(ident, state=3, trace_changes={"stats": telemetry(key, 3)})).status_code == 200
    assert progress(runtime, token, actor)["value"] == 3


@pytest.mark.parametrize("damage", ["policy", "empty", "target", "basis", "counter", "observed", "progress", "codec", "binding"])
def test_resigned_corruption_is_rejected_before_writable_initialization(total_task, damage, monkeypatch):
    runtime, token, actor, key = total_task
    with TestClient(create_game_app(runtime)) as client:
        ident, _, response = settle(client, runtime, token, actor, key)
        assert response.status_code == 200
    runtime.database.close()
    with sqlite3.connect(runtime.settings.database_path) as db:
        context = json.loads(db.execute("SELECT native_context FROM battle_sessions WHERE id=?", (ident,)).fetchone()[0])
        saved = context[totals.KEY]
        entry, old_hash = saved["value"]["entries"][0], saved["value"]["entries"][0]["rule_hash"]
        if damage == "policy":
            saved["value"]["policy"] = "unknown"
        elif damage == "empty":
            saved["value"]["entries"] = []
        elif damage == "target":
            entry["rule"]["parameters"][2], entry["rule"]["target"] = "9", 9
        elif damage == "basis":
            entry["rule"]["basis"]["level"] = 99
        elif damage == "counter":
            context[totals.FACTS]["values"][0][1] = 2
        elif damage == "binding":
            entry["rule"]["token_id"] = TOKEN + "_wrong"
        elif damage == "observed":
            db.execute("UPDATE module_mission_events SET observed_count=2 WHERE mission_id=?", (mission_id(actor),))
        elif damage == "progress":
            db.execute("UPDATE module_mission_progress SET progress=5 WHERE mission_id=?", (mission_id(actor),))
        else:
            context[totals.FACTS]["codec"] = "cn-android-2.7.71-module-events-v2"
        entry["rule_hash"] = fingerprint(entry["rule"])
        if entry["rule_hash"] != old_hash:
            for table in ("module_mission_events", "module_mission_progress"):
                db.execute("UPDATE " + table + " SET rule_hash=? WHERE mission_id=?", (entry["rule_hash"], mission_id(actor)))
        saved["hash"] = fingerprint(saved["value"])
        context[totals.FACTS_HASH] = fingerprint(context[totals.FACTS])
        db.execute("UPDATE battle_sessions SET native_context=? WHERE id=?", (json.dumps(context), ident))
    held, writable = runtime.settings.database_path.read_bytes(), []
    monkeypatch.setattr(Database, "initialize", lambda self: writable.append(True))
    with pytest.raises(ValueError):
        Runtime(runtime.settings)
    assert not writable and runtime.settings.database_path.read_bytes() == held


def test_active_empty_admission_cannot_hide_a_qualified_task(total_task, monkeypatch):
    runtime, token, actor, key = total_task
    with TestClient(create_game_app(runtime)) as client:
        ident = begin(client, token, start_payload(template=actor)).json()["battleId"]
        with runtime.database.transaction() as session:
            source = session.get(m.BattleSession, ident)
            context = deepcopy(source.native_context)
            value = context[totals.KEY]["value"]
            value["entries"], value["members"] = [], []
            context[totals.KEY]["hash"] = fingerprint(value)
            source.native_context = context
        held = database_rows(runtime)
        reply = complete(client, token, encoded(ident, state=3, trace_changes={"stats": telemetry(key, 3)}))
        assert reply.status_code == 503 and database_rows(runtime) == held
    runtime.database.close()
    held, writable = runtime.settings.database_path.read_bytes(), []
    monkeypatch.setattr(Database, "initialize", lambda self: writable.append(True))
    with pytest.raises(ValueError):
        Runtime(runtime.settings)
    assert not writable and runtime.settings.database_path.read_bytes() == held


def test_partial_progress_survives_independent_backup_restore(total_task, tmp_path):
    runtime, token, actor, key = total_task
    with TestClient(create_game_app(runtime)) as client:
        assert settle(client, runtime, token, actor, key)[2].status_code == 200
    held = database_rows(runtime)
    backup = backup_existing_save(runtime.settings)
    target = tmp_path / "restored/owned.sqlite3"
    recover_backup(runtime.settings, backup["name"], target)
    with sqlite3.connect(target) as db:
        for table, rows in held.items():
            assert db.execute('SELECT * FROM "' + table + '" ORDER BY rowid').fetchall() == rows
