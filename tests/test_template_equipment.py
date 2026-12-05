"""Owned per-form selection and material transactions, using authored tables."""

import sqlite3
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from test_character_templates import BASE, PATCH, qualify
from test_equipment_selection import choose
from test_module_catalog import write_tables
from test_module_unlock import unlock
from test_native_battle_start import login
from test_native_battle_usage import database_rows
from test_template_formations import body as formation_body
from test_template_formations import formation_tables, ready
from test_template_formations import rich_runtime as rich_runtime
from test_template_formations import save as save_formation

from terralocal.config import Settings
from terralocal.server.domain import accounts
from terralocal.server.gamedata import import_data
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.persistence.database import Database
from terralocal.server.protocol.delta import apply
from terralocal.server.protocol.sync import SyncDataAssembler
from terralocal.server.services.backups import backup_existing_save, recover_backup
from terralocal.server.services.runtime import Runtime


def owned(runtime, module="module_patch", level=1):
    with runtime.database.transaction() as session:
        session.add(m.OperatorModule(operator_id=1, module_id=module, unlocked=True, level=level))


def select(client, token, key="template-select", *, template=PATCH, module="module_patch", **changes):
    return choose(client, token, key, templateId=template, equipId=module, **changes)


def test_template_selection_delta_independent_defaults_and_cold(rich_runtime):
    runtime, token = rich_runtime, ready(rich_runtime)
    owned(runtime)
    with TestClient(create_game_app(runtime)) as client:
        assert save_formation(client, token, formation_body()).status_code == 200
        before = runtime.sync(token)["user"]
        original = database_rows(runtime)
        response = select(client, token)
        assert response.status_code == 200, response.text
        after = runtime.sync(token)["user"]
        assert apply(before, response.json()["playerDataDelta"]) == after
        char = after["troop"]["chars"]["1"]
        assert char["currentEquip"] is None and char["tmpl"][BASE]["currentEquip"] is None
        assert char["tmpl"][PATCH]["currentEquip"] == "module_patch"
        assert char["currentTmpl"] == before["troop"]["chars"]["1"]["currentTmpl"]
        assert select(client, token).json() == response.json()
        for name in ("currencies", "inventory_items", "operator_modules", "squad_slots"):
            assert database_rows(runtime)[name] == original[name]
    runtime.database.close()
    cold = Runtime(runtime.settings)
    try:
        assert cold.sync(token)["user"] == after
    finally:
        cold.database.close()


def test_explicit_base_selection_does_not_change_child_default(rich_runtime):
    runtime, token = rich_runtime, ready(rich_runtime)
    owned(runtime)
    owned(runtime, "module_initial")
    with TestClient(create_game_app(runtime)) as client:
        assert select(client, token).status_code == 200
        result = select(client, token, "base-select", template=BASE, module="module_initial")
        assert result.status_code == 200, result.text
        char = runtime.sync(token)["user"]["troop"]["chars"]["1"]
        assert char["currentEquip"] == char["tmpl"][BASE]["currentEquip"] == "module_initial"
        assert char["tmpl"][PATCH]["currentEquip"] == "module_patch"


@pytest.fixture
def advanced_template_runtime(tmp_path, request):
    tables = formation_tables()
    for char in (tables["character_table"][BASE], tables["char_patch_table"]["patchChars"][PATCH]):
        char["phases"].append({"maxLevel": 5, "evolveCost": []})
    tables["gamedata_const"]["characterExpMap"].append([400, 500, 600, 700])
    tables["gamedata_const"]["characterUpgradeCostMap"].append([90, 120, 150, 180])
    module = tables["uniequip_table"]["equipDict"]["module_patch"]
    module.update(type="ADVANCED", unlockLevel=4, hasUnlockMission=False, missionList=[],
        itemCost={"1": [{"id": "4001", "count": 2, "type": "GOLD"}, {"id": "4001", "count": 3, "type": "GOLD"},
                        {"id": "material", "count": 2, "type": "MATERIAL"}],
                  "2": [{"id": "4001", "count": 7, "type": "GOLD"}],
                  "3": [{"id": "material", "count": 4, "type": "MATERIAL"}]},
        unlockFavors={"1": 0, "2": 0, "3": 0})
    variant = getattr(request, "param", None)
    if variant == "missing-unlock-cost":
        del module["itemCost"]["1"]
    elif variant == "missing-upgrade-cost":
        del module["itemCost"]["2"]
    elif variant == "missing-target-favor":
        del module["unlockFavors"]["3"]
    elif variant == "positive-favor-without-curve":
        module["unlockFavors"]["3"] = 1
        del tables["favor_table"]
    elif variant == "missions-required":
        module.update(hasUnlockMission=True, missionList=["patch_task"])
        tables["uniequip_table"]["missionList"]["patch_task"] = {
            "uniEquipMissionId": "patch_task", "uniEquipId": "module_patch", "template": "EquipmentSkillCast",
            "paramList": [PATCH, "patch_skill", "5", PATCH], "desc": "Authored unresolved form task",
            "jumpStageId": None, "uniEquipMissionSort": 1}
    source = tmp_path / "source"
    write_tables(source, tables)
    manifest = import_data(source, tmp_path / "data/cache")
    settings = Settings(data_dir=tmp_path / "data", gamedata_hash=manifest["hash"], tls=False)
    settings.save()
    runtime = Runtime(settings)
    with runtime.database.transaction() as session:
        clock = session.get(m.ServerClockState, 1)
        clock.mode, clock.fixed_at = "fixed", 1_800_000_000
        accounts.create_account(session, runtime.data, "Doctor")
        op = session.get(m.Operator, 1)
        op.evolve_phase, op.level = 2, 4
        session.get(m.Currency, (1, "4001")).balance = 100
        session.add(m.InventoryItem(account_id=1, item_id="material", count=20))
    qualify(runtime, at=1_800_000_000)
    runtime.sync(login(runtime))
    yield runtime
    runtime.database.close()


def upgrade(client, token, *, level=3, key="template-upgrade", template=PATCH):
    return client.post("/charBuild/upgradeEquipment", json={"charInstId": 1, "templateId": template,
        "equipId": "module_patch", "targetLevel": level}, headers={"secret": token, "seqnum": key})


def test_template_unlock_and_upgrade_pay_only_declared_scoped_tiers(advanced_template_runtime, tmp_path):
    runtime, token = advanced_template_runtime, login(advanced_template_runtime)
    with TestClient(create_game_app(runtime)) as client:
        before = runtime.sync(token)["user"]
        unlocked = unlock(client, token, templateId=PATCH, equipId="module_patch")
        assert unlocked.status_code == 200, unlocked.text
        assert apply(before, unlocked.json()["playerDataDelta"]) == runtime.sync(token)["user"]
        with runtime.database.transaction(write=False) as session:
            assert session.get(m.Currency, (1, "4001")).balance == 95
            assert session.get(m.InventoryItem, (1, "material")).count == 18
        before = runtime.sync(token)["user"]
        response = upgrade(client, token)
        assert response.status_code == 200, response.text
        assert apply(before, response.json()["playerDataDelta"]) == runtime.sync(token)["user"]
        rows = database_rows(runtime)
        assert unlock(client, token, seq="new-unlock", templateId=PATCH, equipId="module_patch").status_code == 200
        assert upgrade(client, token, level=2, key="delayed-lower").status_code == 200
        for name in ("currencies", "inventory_items", "operator_modules", "domain_events"):
            assert database_rows(runtime)[name] == rows[name]
    with runtime.database.transaction(write=False) as session:
        assert session.get(m.Currency, (1, "4001")).balance == 88
        assert session.get(m.InventoryItem, (1, "material")).count == 14
        assert session.query(m.OperatorModule).filter_by(operator_id=1, module_id="module_patch").one().level == 3
        assert session.get(m.OperatorTemplate, (1, PATCH)).current_module is None
        assert session.get(m.Operator, 1).current_module is None
    archive = backup_existing_save(runtime.settings)
    recover_backup(runtime.settings, archive["name"], tmp_path / "restored/own.sqlite3")


def test_template_selection_concurrent_retries_write_one_event(rich_runtime):
    runtime, token = rich_runtime, ready(rich_runtime)
    owned(runtime)
    before = database_rows(runtime)
    with TestClient(create_game_app(runtime)) as client, ThreadPoolExecutor(max_workers=4) as pool:
        responses = list(pool.map(lambda key: select(client, token, key), ["same", "same", "a", "b"]))
    assert all(response.status_code == 200 for response in responses)
    assert responses[0].json() == responses[1].json()
    after = database_rows(runtime)
    for name in ("currencies", "inventory_items", "operator_modules"):
        assert after[name] == before[name]
    with runtime.database.transaction(write=False) as session:
        assert session.query(m.DomainEvent).filter_by(event_type="OperatorModuleSelected").count() == 1


def test_template_selection_late_failure_rolls_back_default_event_and_receipt(rich_runtime, monkeypatch):
    runtime, token = rich_runtime, ready(rich_runtime)
    owned(runtime)
    before = database_rows(runtime)
    original = SyncDataAssembler.assemble

    def fail_after_change(self):
        if self.ctx.session.get(m.OperatorTemplate, (1, PATCH)).current_module:
            raise RuntimeError("Authored late failure after per-form default selection")
        return original(self)

    monkeypatch.setattr(SyncDataAssembler, "assemble", fail_after_change)
    with TestClient(create_game_app(runtime), raise_server_exceptions=False) as client:
        assert select(client, token).status_code == 500
    assert database_rows(runtime) == before


@pytest.mark.parametrize("damage", ["missing-owner", "locked", "base-scope", "null-scope", "foreign-module", "unknown-template"])
def test_template_selection_scope_or_ownership_conflicts_are_atomic(rich_runtime, damage):
    runtime, token = rich_runtime, ready(rich_runtime)
    template, module = PATCH, "module_patch"
    if damage != "missing-owner":
        owned(runtime, level=1)
    if damage == "locked":
        with runtime.database.transaction() as session:
            row = session.query(m.OperatorModule).filter_by(module_id=module).one()
            row.level, row.unlocked = 0, False
    elif damage == "base-scope":
        template = BASE
    elif damage == "null-scope":
        template = None
    elif damage == "foreign-module":
        module = "module_initial"
    elif damage == "unknown-template":
        template = "unrelated-template"
    before = database_rows(runtime)
    with TestClient(create_game_app(runtime)) as client:
        response = select(client, token, template=template, module=module)
        assert response.status_code == (404 if damage == "unknown-template" else 409), response.text
    assert database_rows(runtime) == before


def test_unowned_template_and_foreign_account_are_rejected_before_selection(rich_runtime):
    runtime, token = rich_runtime, login(rich_runtime)
    with runtime.database.transaction() as session:
        accounts.create_account(session, runtime.data, "Other")
        other = accounts.login(session, runtime.settings, name="Other")["secret"]
    runtime.sync(token)
    before = database_rows(runtime)
    with TestClient(create_game_app(runtime)) as client:
        assert select(client, token).status_code == 409
        assert select(client, other).status_code == 404
    assert database_rows(runtime) == before


def test_concurrent_template_unlock_and_upgrade_charge_one_copy_of_each_tier(advanced_template_runtime):
    runtime, token = advanced_template_runtime, login(advanced_template_runtime)
    with TestClient(create_game_app(runtime)) as client, ThreadPoolExecutor(max_workers=4) as pool:
        replies = list(pool.map(lambda key: unlock(client, token, seq=key, templateId=PATCH, equipId="module_patch"),
                                ["same", "same", "unlock-a", "unlock-b"]))
        assert all(reply.status_code == 200 for reply in replies)
        assert replies[0].json() == replies[1].json()
        replies = list(pool.map(lambda key: upgrade(client, token, key=key), ["upgrade", "upgrade", "upgrade-a", "upgrade-b"]))
        assert all(reply.status_code == 200 for reply in replies)
        assert replies[0].json() == replies[1].json()
    with runtime.database.transaction(write=False) as session:
        assert session.get(m.Currency, (1, "4001")).balance == 88
        assert session.get(m.InventoryItem, (1, "material")).count == 14
        assert session.query(m.OperatorModule).filter_by(module_id="module_patch").count() == 1
        for kind in ("OperatorModuleUnlocked", "OperatorModuleUpgraded"):
            assert session.query(m.DomainEvent).filter_by(event_type=kind).count() == 1


@pytest.mark.parametrize("operation", ["unlock", "upgrade"])
def test_template_material_late_failure_rolls_back_all_tables(advanced_template_runtime, monkeypatch, operation):
    runtime, token = advanced_template_runtime, login(advanced_template_runtime)
    with TestClient(create_game_app(runtime), raise_server_exceptions=False) as client:
        if operation == "upgrade":
            assert unlock(client, token, templateId=PATCH, equipId="module_patch").status_code == 200
        before = database_rows(runtime)
        original = SyncDataAssembler.assemble

        def fail_after_materials(self):
            row = self.ctx.session.query(m.OperatorModule).filter_by(module_id="module_patch").first()
            if row and row.level == (1 if operation == "unlock" else 3):
                raise RuntimeError("Authored failure after scoped ownership/material/event writes")
            return original(self)

        monkeypatch.setattr(SyncDataAssembler, "assemble", fail_after_materials)
        response = (unlock(client, token, templateId=PATCH, equipId="module_patch") if operation == "unlock"
                    else upgrade(client, token))
        assert response.status_code == 500
    assert database_rows(runtime) == before


@pytest.mark.parametrize("advanced_template_runtime,operation,expected", [
    ("missing-unlock-cost", "unlock", 503), ("missions-required", "unlock", 409),
    ("missing-upgrade-cost", "upgrade", 503), ("missing-target-favor", "upgrade", 503),
    ("positive-favor-without-curve", "upgrade", 503),
], indirect=["advanced_template_runtime"])
def test_template_missing_rules_or_uncredited_tasks_do_not_become_free_unlocks(
        advanced_template_runtime, operation, expected):
    runtime, token = advanced_template_runtime, login(advanced_template_runtime)
    with TestClient(create_game_app(runtime)) as client:
        if operation == "upgrade":
            assert unlock(client, token, templateId=PATCH, equipId="module_patch").status_code == 200
        before = database_rows(runtime)
        response = (unlock(client, token, seq="missing-rule", templateId=PATCH, equipId="module_patch")
                    if operation == "unlock" else upgrade(client, token))
        assert response.status_code == expected, response.text
    assert database_rows(runtime) == before


@pytest.mark.parametrize("lack", ["gold", "material", "phase", "time"])
def test_template_unlock_retains_resource_growth_and_calendar_rules(advanced_template_runtime, lack):
    runtime, token = advanced_template_runtime, login(advanced_template_runtime)
    with runtime.database.transaction() as session:
        if lack == "gold":
            session.get(m.Currency, (1, "4001")).balance = 4
        elif lack == "material":
            session.get(m.InventoryItem, (1, "material")).count = 1
        elif lack == "phase":
            op = session.get(m.Operator, 1)
            op.evolve_phase, op.level = 1, 1
        else:
            session.get(m.ServerClockState, 1).fixed_at = 1_600_000_000
    before = database_rows(runtime)
    with TestClient(create_game_app(runtime)) as client:
        result = unlock(client, token, templateId=PATCH, equipId="module_patch")
        assert result.status_code == (400 if lack in {"gold", "material"} else 409), result.text
    assert database_rows(runtime) == before


@pytest.mark.parametrize("damage", ["cross-form-default", "unowned-default", "locked-default"])
def test_selected_template_default_is_checked_readonly_before_writable_start(rich_runtime, monkeypatch, damage):
    runtime, token = rich_runtime, ready(rich_runtime)
    owned(runtime)
    owned(runtime, "module_initial")
    with TestClient(create_game_app(runtime)) as client:
        assert select(client, token).status_code == 200
    runtime.database.close()
    with sqlite3.connect(runtime.settings.database_path) as db:
        if damage == "cross-form-default":
            db.execute("UPDATE operator_templates SET current_module='module_initial'")
        elif damage == "unowned-default":
            db.execute("DELETE FROM operator_modules WHERE module_id='module_patch'")
        else:
            db.execute("UPDATE operator_modules SET level=0,unlocked=0 WHERE module_id='module_patch'")
    held = runtime.settings.database_path.read_bytes()
    writable = []
    monkeypatch.setattr(Database, "initialize", lambda self: writable.append(True))
    with pytest.raises(ValueError):
        Runtime(runtime.settings)
    assert not writable and runtime.settings.database_path.read_bytes() == held
