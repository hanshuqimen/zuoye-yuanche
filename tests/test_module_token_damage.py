"""Declared owner/token damage logs through isolated public HTTP settlements."""

import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor

import pytest
import test_module_damage as fixtures
from fastapi.testclient import TestClient
from test_character_templates import BASE, PATCH
from test_module_profession_exclusion import progress
from test_module_unlock import unlock
from test_native_battle_finish import complete, encoded
from test_native_battle_start import begin
from test_native_battle_usage import database_rows
from test_template_formations import body as formation_body
from test_template_formations import save as save_formation
from test_template_module_cumulative import start_payload

from terralocal.server.domain import module_damage
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.persistence.database import Database
from terralocal.server.protocol.delta import apply
from terralocal.server.protocol.sync import SyncDataAssembler
from terralocal.server.services.backups import backup_existing_save, recover_backup
from terralocal.server.services.runtime import Runtime

damage_task = fixtures.damage_task
pytestmark = pytest.mark.parametrize("damage_task", [(BASE, "EquipmentDamageTotalWithToken", 0)], indirect=True)
OWNER, TOKEN = "OUTPUT_DAMAGE_TOTAL," + BASE, "OUTPUT_DAMAGE_TOTAL,token_synthetic"


def logs(owner=-2, token=-1):
    return {"extraBattleInfo": [{"Key": OWNER, "Value": owner}, {"Key": TOKEN, "Value": token}]}


def test_partial_joint_damage_cold_backup_and_cap(damage_task):
    runtime, secret, actor, _, _ = damage_task
    with TestClient(create_game_app(runtime)) as client:
        first, before, reply = fixtures.settle(client, damage_task, stats=logs())
        assert reply.status_code == 200, reply.text
        assert progress(runtime, secret, actor) == {"value": 3, "target": 5}
        assert apply(before, reply.json()["playerDataDelta"]) == runtime.sync(secret)["user"]
    runtime.database.close()
    cold = Runtime(runtime.settings)
    cold.drop_rules = runtime.drop_rules
    try:
        assert progress(cold, secret, actor)["value"] == 3
        task = (cold, *damage_task[1:])
        with TestClient(create_game_app(cold)) as client:
            last, _, reply = fixtures.settle(client, task, stats=logs(-1, -1), name="second")
            assert reply.status_code == 200, reply.text
            assert progress(cold, secret, actor)["value"] == 5
            assert fixtures.settle(client, task, stats=logs(-150000, -120000), name="after-target")[2].status_code == 200
        with cold.database.transaction(write=False) as session:
            source = session.get(m.BattleSession, last)
            assert module_damage.FACTS not in source.native_context  # No invented charList aggregate.
            assert source.native_context[module_damage.OUTPUT_FACTS]["values"] == [[OWNER, -1], [TOKEN, -1]]
            assert source.native_context[module_damage.LEDGER]["entries"][0]["parent_battle_id"] == first
            assert session.query(m.ModuleMissionEvent).filter_by(mission_id="module_mission").count() == 2
        held = database_rows(cold)
        backup = backup_existing_save(cold.settings)
        target = cold.settings.data_dir / "token-restored.sqlite3"
        recover_backup(cold.settings, backup["name"], target)
        with sqlite3.connect(target) as db:
            for table, rows in held.items():
                assert db.execute('SELECT * FROM "' + table + '" ORDER BY rowid').fetchall() == rows
    finally:
        cold.database.close()


@pytest.mark.parametrize("stats,expected", [({}, 0), ({"extraBattleInfo": None}, 0), ({"extraBattleInfo": []}, 0),
    ({"extraBattleInfoStats": {OWNER: -5, TOKEN: -5}}, 0), ({"charList": {"1": [0, 0, [], [], [-20, 0, 0, 0, 0, 0], [], []]}}, 0),
    ({"extraBattleInfo": {"OUTPUT_DAMAGE_TOTAL,token_foreign": -100000}}, 0),
    ({"extraBattleInfo": {OWNER: -5}}, 5), ({"extraBattleInfo": {TOKEN: -5}}, 5),
    ({"extraBattleInfo": {OWNER: 5, TOKEN: -5}}, 0)])
def test_only_admitted_signed_sources_count(damage_task, stats, expected):
    runtime, secret, actor, _, _ = damage_task
    with TestClient(create_game_app(runtime)) as client:
        reply = fixtures.settle(client, damage_task, stats=stats)[2]
        assert reply.status_code == 200, reply.text
    assert progress(runtime, secret, actor)["value"] == expected
    runtime.database.close()
    cold = Runtime(runtime.settings)
    cold.database.close()


def test_concurrency_semantic_retry_and_same_total_different_facts_conflict(damage_task):
    runtime, secret, actor, _, _ = damage_task
    with TestClient(create_game_app(runtime)) as client:
        ident = begin(client, secret, start_payload(template=actor)).json()["battleId"]
        payload = encoded(ident, state=3, trace_changes={"stats": logs()})
        with ThreadPoolExecutor(max_workers=2) as pool:
            replies = list(pool.map(lambda seq: complete(client, secret, payload, key=seq), ["a", "b"]))
        assert all(r.status_code == 200 for r in replies), [r.text for r in replies]
        equivalent = {"extraBattleInfo": {TOKEN: -1, OWNER: -2, "private": {"ignored": True}}}
        assert complete(client, secret, encoded(ident, state=3, trace_changes={"stats": equivalent}), key="equiv").status_code == 200
        held = database_rows(runtime)
        reply = complete(client, secret, encoded(ident, state=3, trace_changes={"stats": logs(-1, -2)}), key="conflict")
        assert reply.status_code == 409 and database_rows(runtime) == held
    assert progress(runtime, secret, actor)["value"] == 3


@pytest.mark.parametrize("bad", [True, 1.5, "-2", -(2**31) - 1])
def test_invalid_signed_log_is_atomic(damage_task, bad):
    runtime, secret, actor, _, _ = damage_task
    with TestClient(create_game_app(runtime)) as client:
        ident = begin(client, secret, start_payload(template=actor)).json()["battleId"]
        held = database_rows(runtime)
        reply = complete(client, secret, encoded(ident, state=3, trace_changes={"stats": logs(bad, -1)}))
        assert reply.status_code == 400 and database_rows(runtime) == held


def test_wrong_form_and_failed_clear_do_not_credit(damage_task):
    runtime, secret, actor, _, _ = damage_task
    with TestClient(create_game_app(runtime)) as client:
        assert fixtures.settle(client, damage_task, stats=logs(-6, -6), state=1)[2].status_code == 200
        assert save_formation(client, secret, formation_body(current=PATCH, patch_skill=1), seq="patch").status_code == 200
        task = (runtime, secret, PATCH, *damage_task[3:])
        assert fixtures.settle(client, task, stats=logs(-6, -6), name="other-form")[2].status_code == 200
    assert progress(runtime, secret, actor)["value"] == 0


def test_legacy_admission_is_not_backfilled(damage_task):
    runtime, secret, actor, _, _ = damage_task
    with TestClient(create_game_app(runtime)) as client:
        ident = begin(client, secret, start_payload(template=actor)).json()["battleId"]
        with runtime.database.transaction() as session:
            source = session.get(m.BattleSession, ident)
            source.native_context = {k: v for k, v in source.native_context.items() if k != module_damage.KEY}
        assert complete(client, secret, encoded(ident, state=3, trace_changes={"stats": logs(-6, -6)})).status_code == 200
    assert progress(runtime, secret, actor)["value"] == 0


def test_material_unlock_requires_combined_target(damage_task):
    runtime, secret, actor, _, _ = damage_task
    with TestClient(create_game_app(runtime)) as client:
        assert fixtures.settle(client, damage_task, stats=logs(-2, -2))[2].status_code == 200
        held = database_rows(runtime)
        assert unlock(client, secret, seq="pending", equipId="module_owned").status_code == 409
        assert database_rows(runtime) == held
        assert fixtures.settle(client, damage_task, stats=logs(0, -1), name="target")[2].status_code == 200
        reply = unlock(client, secret, seq="unlocked", equipId="module_owned")
        assert reply.status_code == 200, reply.text
    with runtime.database.transaction(write=False) as session:
        assert session.get(m.InventoryItem, (1, "material")).count == 18


def test_late_response_failure_rolls_back_every_log_and_progress_write(damage_task, monkeypatch):
    runtime, secret, actor, _, _ = damage_task
    original, injected = SyncDataAssembler.assemble, []

    def fail(assembler):
        if assembler.ctx.session.query(m.ModuleMissionEvent).filter_by(mission_id="module_mission").count():
            injected.append(True)
            raise RuntimeError("Authored token damage rollback")
        return original(assembler)

    with TestClient(create_game_app(runtime), raise_server_exceptions=False) as client:
        ident = begin(client, secret, start_payload(template=actor)).json()["battleId"]
        request = encoded(ident, state=3, trace_changes={"stats": logs()})
        held = database_rows(runtime)
        with monkeypatch.context() as local:
            local.setattr(SyncDataAssembler, "assemble", fail)
            reply = complete(client, secret, request)
        assert injected and reply.status_code == 500 and database_rows(runtime) == held
        assert complete(client, secret, request).status_code == 200


@pytest.mark.parametrize("corruption", ["facts", "codec", "selection", "log-key", "table-hash", "rule-policy", "orphan", "progress"])
def test_resigned_token_receipts_are_readonly_rejected(damage_task, corruption, monkeypatch):
    runtime, secret, actor, _, _ = damage_task
    with TestClient(create_game_app(runtime)) as client:
        ident, _, reply = fixtures.settle(client, damage_task, stats=logs())
        assert reply.status_code == 200
    runtime.database.close()
    with sqlite3.connect(runtime.settings.database_path) as db:
        context = json.loads(db.execute("SELECT native_context FROM battle_sessions WHERE id=?", (ident,)).fetchone()[0])
        rule = context[module_damage.KEY]["value"]["entries"][0]["rule"]
        if corruption == "facts":
            context[module_damage.OUTPUT_FACTS]["values"][0][1] = -3
        elif corruption == "codec":
            context[module_damage.OUTPUT_FACTS]["codec"] += "-bad"
        elif corruption == "selection":
            context[module_damage.OUTPUT_FACTS]["keys"] = [OWNER]
        elif corruption == "log-key":
            rule["log_keys"][1] = "OUTPUT_DAMAGE_TOTAL,token_foreign"
        elif corruption == "table-hash":
            rule["log_table_hash"] = "0" * 64
        elif corruption == "rule-policy":
            rule["policy"] = module_damage.POLICY
        elif corruption == "orphan":
            db.execute("DELETE FROM module_mission_events WHERE battle_id=?", (ident,))
        else:
            db.execute("UPDATE module_mission_progress SET progress=4 WHERE mission_id='module_mission'")
        context[module_damage.KEY]["hash"] = fingerprint(context[module_damage.KEY]["value"])
        context[module_damage.OUTPUT_HASH] = fingerprint(context[module_damage.OUTPUT_FACTS])
        db.execute("UPDATE battle_sessions SET native_context=? WHERE id=?", (json.dumps(context), ident))
    held, writable = runtime.settings.database_path.read_bytes(), []
    monkeypatch.setattr(Database, "initialize", lambda self: writable.append(True))
    with pytest.raises(ValueError):
        Runtime(runtime.settings)
    assert not writable and runtime.settings.database_path.read_bytes() == held
