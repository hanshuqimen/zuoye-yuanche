"""Owned traffic exercises material unlocks after an actually credited task."""

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from copy import deepcopy

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from test_module_catalog import tables, write_tables
from test_native_battle_finish import complete, encoded, start_native
from test_native_battle_start import login
from test_native_battle_usage import authored_stats, database_rows

from terralocal.config import Settings
from terralocal.server.domain import accounts
from terralocal.server.gamedata import import_data
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.persistence.database import Database
from terralocal.server.protocol.delta import apply
from terralocal.server.services.runtime import Runtime


@pytest.fixture
def unlock_runtime(tmp_path, request):
    value = tables()
    advanced = value["uniequip_table"]["equipDict"]["module_owned"]
    advanced["unlockLevel"] = 4
    advanced["unlockFavors"]["1"] = 19
    advanced["itemCost"]["1"] = [
        {"id":"4001", "count":2, "type":"GOLD"},
        {"id":"4001", "count":3, "type":"GOLD"},
        {"id":"material", "count":2, "type":"MATERIAL"}]
    variant = getattr(request, "param", None)
    if variant == "cost-missing":
        advanced["itemCost"] = None
    elif variant == "favor-missing":
        advanced["unlockFavors"] = None
    elif variant == "future":
        advanced["uniEquipGetTime"] = 1_800_000_005
    elif variant == "special":
        advanced["isSpecialEquip"] = True
    elif variant == "template":
        advanced["tmplId"] = "template_synthetic"
        value["uniequip_table"]["charEquip"] = {
            "char_synthetic":["module_initial"], "template_synthetic":["module_owned"]}
        value["uniequip_table"]["missionList"]["module_mission"]["paramList"][-1] = "template_synthetic"
    elif variant == "equipment":
        second = deepcopy(advanced)
        second.update(uniEquipId="module_second", hasUnlockMission=False, missionList=[])
        value["uniequip_table"]["equipDict"]["module_second"] = second
        value["uniequip_table"]["charEquip"]["char_synthetic"].append("module_second")
        value["stage_table"]["stages"]["tr_06"] = {
            **value["stage_table"]["stages"]["test_1"], "stageId":"tr_06", "canBattleReplay":False}
    elif isinstance(variant,str) and variant.startswith("upgrade"):
        advanced["itemCost"].update({
            "2":[{"id":"4001","count":2,"type":"GOLD"},
                 {"id":"material","count":1,"type":"MATERIAL"},
                 {"id":"4001","count":5,"type":"GOLD"},
                 {"id":"material","count":2,"type":"MATERIAL"}],
            "3":[{"id":"4001","count":11,"type":"GOLD"},
                 {"id":"material","count":4,"type":"MATERIAL"}]})
        advanced["unlockFavors"].update({"2":19,"3":20})
        if variant.startswith("upgrade-cost-missing-"):
            advanced["itemCost"].pop(variant[-1])
        elif variant == "upgrade-favor-missing":
            advanced["unlockFavors"].pop("3")
        elif variant == "upgrade-target-favor-only":
            advanced["unlockFavors"].update({"2":20,"3":19})
        elif variant in {"upgrade-explicit-zero","upgrade-zero-no-curve"}:
            advanced["itemCost"].update({"2":[],"3":[]})
            advanced["unlockFavors"].update({"1":0,"2":0,"3":0})
            if variant == "upgrade-zero-no-curve":
                advanced.update(hasUnlockMission=False,missionList=[])
                value["uniequip_table"]["missionList"].pop("module_mission")
        value["stage_table"]["stages"]["tr_06"] = {
            **value["stage_table"]["stages"]["test_1"], "stageId":"tr_06", "canBattleReplay":False}
    elif variant in {"second-task", "battle-count-task"}:
        value["uniequip_table"]["missionList"]["second_task"] = {
            "uniEquipMissionId":"second_task", "uniEquipId":"module_owned",
            "template":"EquipmentSkillCast" if variant == "second-task" else "EquipmentSkillCastBattle",
            "paramList":(["char_synthetic", "skill", "5", "char_synthetic"] if variant == "second-task"
                         else ["2", "skill", "2", "char_synthetic"]),
            "desc":"Authored accumulated task", "jumpStageId":None, "uniEquipMissionSort":3}
        advanced["missionList"].append("second_task")
    value["character_table"]["char_synthetic"]["phases"].append({"maxLevel":5, "evolveCost":[]})
    value["gamedata_const"]["characterExpMap"].append([400, 500, 600, 700])
    value["gamedata_const"]["characterUpgradeCostMap"].append([90, 120, 150, 180])
    for stage in value["stage_table"]["stages"].values():
        stage.update(stageType="MAIN", difficulty="NORMAL", diffGroup="NONE", apProtectTimes=0,
                     isPredefined=False, isStagePatch=False)
    value["stage_table"]["apProtectZoneInfo"] = {}
    value["favor_table"] = {"maxFavor":20, "favorFrames":[
        {"level":point, "data":{"favorPoint":point, "percent":percent, "battlePhase":phase}}
        for point, percent, phase in ((0, 0, 0), (10, 50, 25), (20, 100, 50))]}
    if variant == "upgrade-zero-no-curve":
        value.pop("favor_table")
    source = tmp_path / "source"
    write_tables(source, value)
    manifest = import_data(source, tmp_path / "data/cache")
    settings = Settings(data_dir=tmp_path / "data", gamedata_hash=manifest["hash"], tls=False)
    settings.save()
    runtime = Runtime(settings)
    runtime.drop_rules = {key:{"rewards":[], "first_rewards":[]} for key in ("test_1", "test_2")}
    with runtime.database.transaction() as session:
        clock = session.get(m.ServerClockState, 1)
        clock.mode, clock.fixed_at = "fixed", 1_800_000_000
        accounts.create_account(session, runtime.data, "Doctor")
        op = session.get(m.Operator, 1)
        op.evolve_phase, op.level, op.trust = 2, 4, 15
        session.add(m.InventoryItem(account_id=1, item_id="material", count=10))
    yield runtime
    runtime.database.close()


def unlock(client, token, seq="module-unlock", **changes):
    return client.post("/charBuild/unlockEquipment", headers={"secret":token, "seqnum":seq},
                       json={"charInstId":1, "templateId":None, "equipId":"module_owned", **changes})


def earn(client, runtime, token):
    ident = start_native(client, runtime, token)
    response = complete(client, token, encoded(ident, state=3, trace_changes={"stats":authored_stats()}))
    assert response.status_code == 200, response.text
    assert runtime.sync(token)["user"]["equipment"]["missions"]["module_mission"]["value"] == 1


def test_unlock_requires_task_and_commits_exact_cost_delta_cold_retry(unlock_runtime):
    runtime = unlock_runtime
    token = login(runtime)
    with TestClient(create_game_app(runtime)) as client:
        before_rows = database_rows(runtime)
        response = unlock(client, token, "pending")
        assert response.status_code == 409, response.text
        assert database_rows(runtime) == before_rows
        earn(client, runtime, token)
        before = runtime.sync(token)["user"]
        points = before["troop"]["chars"]["1"]["favorPoint"]
        assert points < 19 and runtime.data.favor_curve.percent_at(points) == runtime.data.favor_curve.percent_at(19)
        response = unlock(client, token)
        assert response.status_code == 200, response.text
        after = runtime.sync(token)["user"]
        assert apply(before, response.json()["playerDataDelta"]) == after
        assert before["status"]["gold"] - after["status"]["gold"] == 5
        assert before["inventory"]["material"] - after["inventory"]["material"] == 2
        assert after["troop"]["chars"]["1"]["equip"]["module_owned"] == {
            "hide":False, "locked":False, "level":1}
        assert after["troop"]["chars"]["1"]["currentEquip"] is None
        assert unlock(client, token).json() == response.json()
    runtime.database.close()
    cold = Runtime(runtime.settings)
    try:
        rows = database_rows(cold)
        with TestClient(create_game_app(cold)) as client:
            with ThreadPoolExecutor(max_workers=4) as workers:
                responses = list(workers.map(lambda i:unlock(client, token, "cold-retry-" + str(i)), range(4)))
            assert all(row.status_code == 200 for row in responses)
        after = database_rows(cold)
        for name in ("operator_modules", "currencies", "inventory_items", "module_mission_progress", "module_mission_events"):
            assert after[name] == rows[name]
        with cold.database.transaction(write=False) as session:
            events = session.scalars(select(m.DomainEvent).where(m.DomainEvent.event_type == "OperatorModuleUnlocked")).all()
            assert len(events) == 1 and events[0].payload["module_id"] == "module_owned"
    finally:
        cold.database.close()


@pytest.mark.parametrize("kind", ["level", "phase", "favor", "gold", "material"])
def test_unmet_condition_or_one_missing_cost_is_atomic(unlock_runtime, kind):
    runtime = unlock_runtime
    token = login(runtime)
    with TestClient(create_game_app(runtime)) as client:
        earn(client, runtime, token)
        with runtime.database.transaction() as session:
            op = session.get(m.Operator, 1)
            if kind == "level":
                op.level = 3
            elif kind == "phase":
                op.evolve_phase = 1
            elif kind == "favor":
                op.trust = 9
            elif kind == "gold":
                session.get(m.Currency, (1, "4001")).balance = 4
            else:
                session.get(m.InventoryItem, (1, "material")).count = 1
        before = database_rows(runtime)
        response = unlock(client, token)
        assert response.status_code in {400, 409}, response.text
        assert database_rows(runtime) == before


@pytest.mark.parametrize("unlock_runtime", ["cost-missing", "favor-missing"], indirect=True)
def test_missing_rule_is_unavailable_not_free(unlock_runtime):
    runtime = unlock_runtime
    token = login(runtime)
    with TestClient(create_game_app(runtime)) as client:
        earn(client, runtime, token)
        before = database_rows(runtime)
        response = unlock(client, token)
        assert response.status_code == 503, response.text
        assert database_rows(runtime) == before


@pytest.mark.parametrize("unlock_runtime", ["special", "template", "future", "second-task"], indirect=True)
def test_unsupported_or_unreleased_or_another_pending_task_never_unlocks(unlock_runtime, request):
    runtime = unlock_runtime
    token = login(runtime)
    variant = request.node.callspec.params["unlock_runtime"]
    with TestClient(create_game_app(runtime)) as client:
        if variant == "second-task":
            earn(client, runtime, token)
        before = database_rows(runtime)
        response = unlock(client, token)
        assert response.status_code == (501 if variant == "special" else 409), response.text
        if variant == "template":
            assert response.json()["error"]["code"] == "MODULE_TEMPLATE_MISMATCH"
        assert database_rows(runtime) == before


def test_late_assembly_failure_rolls_back_cost_equipment_and_receipt(unlock_runtime, monkeypatch):
    from terralocal.server.protocol.sync import SyncDataAssembler

    runtime = unlock_runtime
    token = login(runtime)
    with TestClient(create_game_app(runtime), raise_server_exceptions=False) as client:
        earn(client, runtime, token)
        original = SyncDataAssembler.assemble

        def fail_after_unlock(self):
            if self.ctx.session.scalar(select(m.OperatorModule)) is not None:
                raise RuntimeError("Authored failure after material deduction")
            return original(self)

        before = database_rows(runtime)
        with monkeypatch.context() as patch:
            patch.setattr(SyncDataAssembler, "assemble", fail_after_unlock)
            assert unlock(client, token).status_code == 500
        assert database_rows(runtime) == before
        assert unlock(client, token).status_code == 200


@pytest.mark.parametrize("changes", [
    {"charInstId":True}, {"charInstId":0}, {"charInstId":2**31}, {"charInstId":"1"},
    {"equipId":""}, {"equipId":"a" * 161}, {"templateId":False}, {"unexpected":1}])
def test_strict_unlock_request_never_writes(unlock_runtime, changes):
    runtime = unlock_runtime
    token = login(runtime)
    before = database_rows(runtime)
    with TestClient(create_game_app(runtime)) as client:
        assert unlock(client, token, **changes).status_code == 422
    assert database_rows(runtime) == before


def test_account_isolation_unknown_ids_and_no_read_grants(unlock_runtime):
    runtime = unlock_runtime
    token = login(runtime)
    with runtime.database.transaction() as session:
        accounts.create_account(session, runtime.data, "Other")
        other = accounts.login(session, runtime.settings, name="Other")["secret"]
    with TestClient(create_game_app(runtime)) as client:
        for changes, status in (({"charInstId":2}, 404), ({"equipId":"unknown"}, 404),
                                ({"equipId":"module_initial"}, 501), ({"templateId":"unowned_template"}, 503)):
            before = database_rows(runtime)
            assert unlock(client, token, **changes).status_code == status
            assert database_rows(runtime) == before
        earn(client, runtime, token)
        assert unlock(client, token).status_code == 200
    assert runtime.sync(token)["user"]["troop"]["chars"]["1"]["equip"]["module_owned"]["level"] == 1
    rows = database_rows(runtime)
    assert runtime.sync(other)["user"]["troop"]["chars"]["2"]["equip"] == {}
    assert database_rows(runtime)["operator_modules"] == rows["operator_modules"]


def test_pending_owned_row_is_updated_once_and_relogin_does_not_charge(unlock_runtime):
    runtime = unlock_runtime
    token = login(runtime)
    with runtime.database.transaction() as session:
        session.add(m.OperatorModule(operator_id=1, module_id="module_owned", level=0, unlocked=False))
    assert runtime.sync(token)["user"]["troop"]["chars"]["1"]["equip"]["module_owned"] == {
        "hide":False, "locked":True, "level":0}
    with TestClient(create_game_app(runtime)) as client:
        earn(client, runtime, token)
        assert unlock(client, token).status_code == 200
        new_token = login(runtime)
        before = database_rows(runtime)
        # Ownership persists even if the local clock rewinds after the unlock.
        with runtime.database.transaction() as session:
            session.get(m.ServerClockState, 1).fixed_at = 1_600_000_000
        assert unlock(client, new_token, "another-login").status_code == 200
        after = database_rows(runtime)
        for key in ("operator_modules", "currencies", "inventory_items"):
            assert after[key] == before[key]
        assert len(after["operator_modules"]) == 1


@pytest.mark.parametrize("damage", ["level", "level-flag", "raw-flag", "unknown", "orphan", "column", "table"])
def test_corrupt_equipment_is_rejected_before_writable_startup(unlock_runtime, monkeypatch, damage):
    runtime = unlock_runtime
    token = login(runtime)
    with TestClient(create_game_app(runtime)) as client:
        earn(client, runtime, token)
        assert unlock(client, token).status_code == 200
    runtime.database.close()
    path = runtime.database.path
    with closing(sqlite3.connect(path)) as db, db:
        if damage == "level":
            db.execute("UPDATE operator_modules SET level=4")
        elif damage == "level-flag":
            db.execute("UPDATE operator_modules SET level=0")
        elif damage == "raw-flag":
            db.execute("UPDATE operator_modules SET unlocked=2")
        elif damage == "unknown":
            db.execute("UPDATE operator_modules SET module_id='unknown'")
        elif damage == "orphan":
            db.execute("UPDATE operator_modules SET operator_id=999")
        elif damage == "column":
            db.execute("ALTER TABLE operator_modules RENAME COLUMN level TO broken_level")
        else:
            db.execute("DROP TABLE operator_modules")
    before = path.read_bytes()
    writable = []
    monkeypatch.setattr(Database, "initialize", lambda self:writable.append(True))
    with pytest.raises(ValueError, match="模组保存"):
        Runtime(runtime.settings)
    assert writable == [] and path.read_bytes() == before


def test_module_task_cost_and_ownership_survive_standalone_recovery(unlock_runtime, tmp_path):
    from terralocal.server.services.backups import backup_existing_save, recover_backup

    runtime = unlock_runtime
    token = login(runtime)
    with TestClient(create_game_app(runtime)) as client:
        earn(client, runtime, token)
        assert unlock(client, token).status_code == 200
    before = database_rows(runtime)
    archive = backup_existing_save(runtime.settings)
    target = tmp_path / "recovered/save.sqlite3"
    recover_backup(runtime.settings, archive["name"], target)
    with closing(sqlite3.connect(target)) as db:
        assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        for key in ("operator_modules", "module_mission_progress", "module_mission_events", "currencies", "inventory_items"):
            assert db.execute('SELECT * FROM "' + key + '" ORDER BY rowid').fetchall() == before[key]
