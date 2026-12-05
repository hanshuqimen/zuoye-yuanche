"""Versioned owned-form skill tasks, credited only from admitted native clears."""

import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy

import pytest
from fastapi.testclient import TestClient
from test_character_templates import BASE, PATCH, qualify
from test_module_catalog import definition, write_tables
from test_module_unlock import unlock
from test_native_battle_finish import complete, encoded
from test_native_battle_start import begin, body, login
from test_native_battle_usage import database_rows
from test_template_formations import body as formation_body
from test_template_formations import formation_tables
from test_template_formations import save as save_formation

from terralocal.config import Settings
from terralocal.server.domain import accounts, module_cumulative
from terralocal.server.domain.context import Context
from terralocal.server.gamedata import import_data
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.persistence.database import Database
from terralocal.server.protocol.delta import apply
from terralocal.server.protocol.sync import SyncDataAssembler
from terralocal.server.services.backups import backup_existing_save, recover_backup
from terralocal.server.services.runtime import Runtime


def tables(kind):
    value = formation_tables()
    for char in (value["character_table"][BASE], value["char_patch_table"]["patchChars"][PATCH]):
        char["phases"].append({"maxLevel": 5, "evolveCost": []})
    value["gamedata_const"]["characterExpMap"].append([400, 500, 600, 700])
    value["gamedata_const"]["characterUpgradeCostMap"].append([90, 120, 150, 180])
    initial = definition("module_patch_initial", category="INITIAL")
    initial["tmplId"] = PATCH
    value["uniequip_table"]["equipDict"][initial["uniEquipId"]] = initial
    module = value["uniequip_table"]["equipDict"]["module_patch"]
    module.update(type="ADVANCED", unlockLevel=1, hasUnlockMission=True, missionList=["patch_task"],
                  itemCost={"1": [{"id": "material", "count": 2, "type": "MATERIAL"}]}, unlockFavors={"1": 0})
    value["uniequip_table"]["charEquip"][PATCH] = ["module_patch_initial", "module_patch"]
    params = ([PATCH, "patch_second", "5", PATCH] if kind == "EquipmentSkillCast"
              else ["2", "patch_second", "1", PATCH])
    value["uniequip_table"]["missionList"]["patch_task"] = {"uniEquipMissionId": "patch_task",
        "uniEquipId": "module_patch", "template": kind, "paramList": params,
        "desc": "Authored per-form skill task", "jumpStageId": None, "uniEquipMissionSort": 1}
    for stage in value["stage_table"]["stages"].values():
        stage.update(stageType="MAIN", difficulty="NORMAL", diffGroup="NONE", apProtectTimes=0,
                     isPredefined=False, isHardPredefined=False, isStagePatch=False)
    value["stage_table"]["apProtectZoneInfo"] = {}
    return value


@pytest.fixture(params=["EquipmentSkillCast", "EquipmentSkillCastBattle"])
def form_tasks(tmp_path, request):
    source = tmp_path / "source"
    write_tables(source, tables(request.param))
    manifest = import_data(source, tmp_path / "data/cache")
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
    qualify(runtime, at=1_800_000_000)
    token = login(runtime)
    runtime.sync(token)
    with TestClient(create_game_app(runtime)) as client:
        assert save_formation(client, token, formation_body(patch_skill=1)).status_code == 200
    yield runtime, token, request.param
    runtime.database.close()


def stats(count, *, actor=PATCH, skill="patch_second", spawned=True, spawn_actor=BASE):
    # Frozen LogManualSpawn uses BattleEntityData.id; OnSkillTrig prefers
    # tmplId. The converter binds those to owner and selected form separately.
    return {"charStats": [{"Key": {"charId": spawn_actor, "counterType": "SPAWN"}, "Value": 1 if spawned else 0}],
            "skillTrigStats": [{"Key": {"charId": actor, "skillId": skill}, "Value": count}]}


def start_payload(*, template=PATCH):
    payload = body()
    payload["squad"]["slots"] = formation_body(current=template, patch_skill=1)["slots"]
    return payload


def settle(client, runtime, token, key, *, count=2, state=3, usage=None, template=PATCH):
    response = begin(client, token, start_payload(template=template), key="start-" + key)
    assert response.status_code == 200, response.text
    ident = response.json()["battleId"]
    before = runtime.sync(token)["user"]
    response = complete(client, token, encoded(ident, state=state,
        trace_changes={"stats": stats(count) if usage is None else usage}), key="finish-" + key)
    return ident, before, response


def progress(runtime, token):
    return runtime.sync(token)["user"]["equipment"]["missions"]["patch_task"]


def test_owned_form_partial_cold_completion_and_material_unlock(form_tasks):
    runtime, token, kind = form_tasks
    with TestClient(create_game_app(runtime)) as client:
        first, before, response = settle(client, runtime, token, "first")
        assert response.status_code == 200, response.text
        assert apply(before, response.json()["playerDataDelta"]) == runtime.sync(token)["user"]
        assert progress(runtime, token)["value"] == (2 if kind == "EquipmentSkillCast" else 1)
        with runtime.database.transaction(write=False) as session:
            saved = deepcopy(session.get(m.BattleSession, first).native_context[module_cumulative.KEY])
            assert saved["value"]["policy"].endswith("v2")
            entry = saved["value"]["entries"][0]
            assert entry["actor_id"] == PATCH and entry["operator_id"] == 1 and entry["skill_id"] == "patch_second"
    runtime.database.close()
    cold = Runtime(runtime.settings)
    cold.drop_rules = runtime.drop_rules
    try:
        with TestClient(create_game_app(cold)) as client:
            _, before, response = settle(client, cold, token, "second", count=3)
            assert response.status_code == 200, response.text
            assert apply(before, response.json()["playerDataDelta"]) == cold.sync(token)["user"]
            assert progress(cold, token)["value"] == progress(cold, token)["target"]
            result = unlock(client, token, templateId=PATCH, equipId="module_patch")
            assert result.status_code == 200, result.text
        with cold.database.transaction(write=False) as session:
            assert session.get(m.BattleSession, first).native_context[module_cumulative.KEY] == saved
            assert session.query(m.ModuleMissionEvent).filter_by(mission_id="patch_task").count() == 2
            assert session.query(m.OperatorModule).filter_by(module_id="module_patch").one().level == 1
            assert session.get(m.InventoryItem, (1, "material")).count == 18
    finally:
        cold.database.close()


@pytest.mark.parametrize("damage", ["root-skill-key", "wrong-skill", "form-deploy-key", "not-spawned",
                                   "unknown-characters", "unknown-skills", "empty", "failure"])
def test_form_skill_admission_does_not_accept_other_keys_or_unknown_pools(form_tasks, damage):
    runtime, token, _ = form_tasks
    usage, state = stats(9), 3
    if damage == "root-skill-key":
        usage = stats(9, actor=BASE)
    elif damage == "wrong-skill":
        usage = stats(9, skill="skill")
    elif damage == "form-deploy-key":
        usage = stats(9, spawn_actor=PATCH)
    elif damage == "not-spawned":
        usage = stats(9, spawned=False)
    elif damage == "unknown-characters":
        usage["charStats"] = None
    elif damage == "unknown-skills":
        usage["skillTrigStats"] = None
    elif damage == "empty":
        usage = {"charStats": [], "skillTrigStats": []}
    else:
        state = 1
    with TestClient(create_game_app(runtime)) as client:
        _, _, response = settle(client, runtime, token, damage, usage=usage, state=state)
        assert response.status_code == 200, response.text
    assert progress(runtime, token)["value"] == 0
    with runtime.database.transaction(write=False) as session:
        assert session.query(m.ModuleMissionEvent).filter_by(mission_id="patch_task").count() == 0


def test_base_formation_cannot_claim_selected_form_skill_progress(form_tasks):
    runtime, token, _ = form_tasks
    with TestClient(create_game_app(runtime)) as client:
        assert save_formation(client, token, formation_body(current=BASE, patch_skill=1), seq="use-base").status_code == 200
        _, _, response = settle(client, runtime, token, "base", count=9, template=BASE)
        assert response.status_code == 200, response.text
    assert progress(runtime, token)["value"] == 0


def test_old_form_start_without_form_admission_is_not_backfilled(form_tasks, monkeypatch):
    runtime, token, _ = form_tasks

    def legacy_freeze(ctx, battle):
        value = {"policy": module_cumulative.POLICY, "data_hash": ctx.data.manifest["hash"],
                 "formation_hash": fingerprint(battle.squad_snapshot),
                 "entries": module_cumulative._entries(ctx, battle)}
        return {"value": value, "hash": fingerprint(value)}

    with TestClient(create_game_app(runtime)) as client:
        with monkeypatch.context() as patch:
            patch.setattr(module_cumulative, "freeze", legacy_freeze)
            begun = begin(client, token, start_payload(), key="legacy-start")
        assert begun.status_code == 200, begun.text
        ident = begun.json()["battleId"]
        with runtime.database.transaction(write=False) as session:
            held = deepcopy(session.get(m.BattleSession, ident).native_context[module_cumulative.KEY])
            assert held["value"]["policy"] == module_cumulative.POLICY and held["value"]["entries"] == []
        result = complete(client, token, encoded(ident, state=3, trace_changes={"stats": stats(9)}))
        assert result.status_code == 200, result.text
    assert progress(runtime, token)["value"] == 0
    runtime.database.close()
    cold = Runtime(runtime.settings)
    try:
        assert progress(cold, token)["value"] == 0
        with cold.database.transaction(write=False) as session:
            assert session.get(m.BattleSession, ident).native_context[module_cumulative.KEY] == held
    finally:
        cold.database.close()


def test_form_cumulative_concurrent_finish_counts_once_and_rejects_changed_fact(form_tasks):
    runtime, token, kind = form_tasks
    with TestClient(create_game_app(runtime)) as client:
        begun = begin(client, token, start_payload(), key="concurrent-start")
        assert begun.status_code == 200, begun.text
        ident = begun.json()["battleId"]
        request = encoded(ident, state=3, trace_changes={"stats": stats(2)})
        with ThreadPoolExecutor(max_workers=4) as pool:
            replies = list(pool.map(lambda key: complete(client, token, request, key=key), ["same", "same", "a", "b"]))
        assert all(reply.status_code == 200 for reply in replies)
        assert replies[0].json() == replies[1].json()
        held = database_rows(runtime)
        conflict = complete(client, token, encoded(ident, state=3, trace_changes={"stats": stats(3)}), key="conflicting-fact")
        assert conflict.status_code == 409, conflict.text
        assert database_rows(runtime) == held
    assert progress(runtime, token)["value"] == (2 if kind == "EquipmentSkillCast" else 1)
    with runtime.database.transaction(write=False) as session:
        assert session.query(m.ModuleMissionEvent).filter_by(mission_id="patch_task").count() == 1


def test_form_cumulative_response_failure_rolls_back_progress_event_and_finish(form_tasks, monkeypatch):
    runtime, token, _ = form_tasks
    with TestClient(create_game_app(runtime), raise_server_exceptions=False) as client:
        begun = begin(client, token, start_payload(), key="rollback-start")
        assert begun.status_code == 200, begun.text
        ident = begun.json()["battleId"]
        held = database_rows(runtime)
        original = SyncDataAssembler.assemble

        def fail_after_progress(self):
            if self.ctx.session.query(m.ModuleMissionEvent).filter_by(mission_id="patch_task").count():
                raise RuntimeError("Authored response failure after scoped task/event/finish writes")
            return original(self)

        with monkeypatch.context() as patch:
            patch.setattr(SyncDataAssembler, "assemble", fail_after_progress)
            result = complete(client, token, encoded(ident, state=3, trace_changes={"stats": stats(2)}))
        assert result.status_code == 500
        assert database_rows(runtime) == held
        retry = complete(client, token, encoded(ident, state=3, trace_changes={"stats": stats(2)}))
        assert retry.status_code == 200, retry.text


def test_form_admission_uses_frozen_growth_and_time_after_current_state_changes(form_tasks):
    runtime, token, kind = form_tasks
    with TestClient(create_game_app(runtime)) as client:
        begun = begin(client, token, start_payload(), key="frozen-start")
        assert begun.status_code == 200, begun.text
        ident = begun.json()["battleId"]
        with runtime.database.transaction() as session:
            op = session.get(m.Operator, 1)
            op.evolve_phase, op.level = 0, 1  # Explicit rewind in isolated QA.
            session.get(m.ServerClockState, 1).fixed_at = 1_600_000_000
        result = complete(client, token, encoded(ident, state=3, trace_changes={"stats": stats(2)}))
        assert result.status_code == 200, result.text
    assert progress(runtime, token)["value"] == (2 if kind == "EquipmentSkillCast" else 1)


def test_form_partial_progress_survives_independent_backup_recovery(form_tasks, tmp_path):
    runtime, token, _ = form_tasks
    with TestClient(create_game_app(runtime)) as client:
        _, _, result = settle(client, runtime, token, "archive")
        assert result.status_code == 200, result.text
    held = database_rows(runtime)
    archive = backup_existing_save(runtime.settings)
    target = tmp_path / "recovered/owned.sqlite3"
    recover_backup(runtime.settings, archive["name"], target)
    with sqlite3.connect(target) as db:
        for name in ("module_mission_progress", "module_mission_events", "operator_templates", "battle_sessions"):
            assert db.execute('SELECT * FROM "' + name + '" ORDER BY rowid').fetchall() == held[name]


@pytest.mark.parametrize("damage", ["policy", "downgrade", "rule-policy", "parent", "same-parent-and-form",
                                   "missing-form", "bool-index", "skill-counter", "deploy-counter", "progress"])
def test_form_task_corruption_is_rejected_before_writable_start(form_tasks, monkeypatch, damage):
    runtime, token, _ = form_tasks
    with TestClient(create_game_app(runtime)) as client:
        ident, _, result = settle(client, runtime, token, "corrupt")
        assert result.status_code == 200, result.text
    runtime.database.close()
    with sqlite3.connect(runtime.settings.database_path) as db:
        context = json.loads(db.execute("SELECT native_context FROM battle_sessions WHERE id=?", (ident,)).fetchone()[0])
        saved = context[module_cumulative.KEY]
        entry = saved["value"]["entries"][0]
        if damage == "policy":
            saved["value"]["policy"] = "unknown-policy"
        elif damage == "downgrade":
            saved["value"]["policy"] = module_cumulative.POLICY
        elif damage == "rule-policy":
            entry["rule"]["policy"] = "unknown-rule"
        elif damage in {"parent", "same-parent-and-form"}:
            entry["rule"]["character_id"] = "char_foreign" if damage == "parent" else PATCH
        elif damage == "missing-form":
            del entry["rule"]["template_id"]
        elif damage == "bool-index":
            entry["skill_index"] = True
        elif damage == "skill-counter":
            context["usage_stats"]["skills"][0][0] = BASE
        elif damage == "deploy-counter":
            context["usage_stats"]["characters"][0][0] = PATCH
        else:
            db.execute("UPDATE module_mission_progress SET progress=progress+1 WHERE mission_id='patch_task'")
        # Keep all plain hashes and reference keys consistent. The remaining
        # semantic/identity mismatch must still reject the candidate save.
        old_hash = entry["rule_hash"]
        entry["rule_hash"] = fingerprint(entry["rule"])
        if old_hash != entry["rule_hash"]:
            for table in ("module_mission_progress", "module_mission_events"):
                db.execute("UPDATE " + table + " SET rule_hash=? WHERE mission_id='patch_task'", (entry["rule_hash"],))
        saved["hash"] = fingerprint(saved["value"])
        context["usage_hash"] = fingerprint(context["usage_stats"])
        db.execute("UPDATE battle_sessions SET native_context=? WHERE id=?", (json.dumps(context), ident))
    held, writable = runtime.settings.database_path.read_bytes(), []
    monkeypatch.setattr(Database, "initialize", lambda self: writable.append(True))
    with pytest.raises(ValueError):
        Runtime(runtime.settings)
    assert not writable and runtime.settings.database_path.read_bytes() == held


@pytest.fixture(params=["EquipmentSkillCast", "EquipmentSkillCastBattle"])
def mixed_form_tasks(tmp_path, request):
    other = "char_other"
    value = tables(request.param)
    value["character_table"][other] = deepcopy(value["character_table"][BASE])
    value["skin_table"]["charSkins"][other + "#1"] = {
        "skinId": other + "#1", "charId": other, "tmplId": None, "isBuySkin": False, "displaySkin": {}}
    value["skin_table"]["buildinEvolveMap"][other] = {"0": other + "#1"}
    value["charword_table"]["voiceLangDict"][other] = deepcopy(value["charword_table"]["voiceLangDict"][BASE])
    value["charword_table"]["charDefaultTypeDict"][other] = value["charword_table"]["charDefaultTypeDict"][BASE]
    initial, advanced = definition("other_initial", category="INITIAL"), definition("other_advanced")
    initial["charId"], advanced["charId"] = other, other
    advanced.update(hasUnlockMission=True, missionList=["other_task"])
    value["uniequip_table"]["equipDict"].update(other_initial=initial, other_advanced=advanced)
    value["uniequip_table"]["charEquip"][other] = ["other_initial", "other_advanced"]
    params = ([other, "skill", "5", other] if request.param == "EquipmentSkillCast" else ["2", "skill", "1", other])
    value["uniequip_table"]["missionList"]["other_task"] = {"uniEquipMissionId": "other_task", "uniEquipId": "other_advanced",
        "template": request.param, "paramList": params, "desc": "Authored ordinary task in a mixed squad",
        "jumpStageId": None, "uniEquipMissionSort": 1}
    source = tmp_path / "source"
    write_tables(source, value)
    manifest = import_data(source, tmp_path / "data/cache")
    settings = Settings(data_dir=tmp_path / "data", gamedata_hash=manifest["hash"], tls=False)
    settings.save()
    runtime = Runtime(settings)
    runtime.drop_rules = {stage: {"rewards": [], "first_rewards": []} for stage in ("test_1", "test_2")}
    with runtime.database.transaction() as session:
        clock = session.get(m.ServerClockState, 1)
        clock.mode, clock.fixed_at = "fixed", 1_800_000_000
        accounts.create_account(session, runtime.data, "Doctor")
        ctx = Context(session, runtime.data, 1)
        op, _ = ctx.acquire_operator(other)
        other_id = op.id
        for current in ctx.rows(m.Operator):
            current.evolve_phase, current.level = 2, 4
    qualify(runtime, at=1_800_000_000)
    token = login(runtime)
    runtime.sync(token)
    yield runtime, token, other_id, request.param
    runtime.database.close()


def test_mixed_squad_keeps_ordinary_rules_v1_inside_form_envelope_v2(mixed_form_tasks):
    runtime, token, other_id, kind = mixed_form_tasks
    formation = formation_body(patch_skill=1)
    formation["slots"].append({"charInstId": other_id, "skillIndex": 0, "currentEquip": None})
    with TestClient(create_game_app(runtime)) as client:
        assert save_formation(client, token, formation).status_code == 200
        payload = start_payload()
        payload["squad"]["slots"] = formation["slots"]
        begun = begin(client, token, payload)
        assert begun.status_code == 200, begun.text
        ident = begun.json()["battleId"]
        with runtime.database.transaction(write=False) as session:
            saved = session.get(m.BattleSession, ident).native_context[module_cumulative.KEY]["value"]
            entries = {row["mission_id"]: row for row in saved["entries"]}
            assert saved["policy"] == module_cumulative.FORM_POLICY
            assert entries["other_task"]["rule"]["policy"] == module_cumulative.POLICY
            assert entries["patch_task"]["rule"]["policy"] == module_cumulative.FORM_POLICY
        usage = stats(2)
        usage["charStats"].append({"Key": {"charId": "char_other", "counterType": "SPAWN"}, "Value": 1})
        usage["skillTrigStats"].append({"Key": {"charId": "char_other", "skillId": "skill"}, "Value": 2})
        result = complete(client, token, encoded(ident, state=3, trace_changes={"stats": usage}))
        assert result.status_code == 200, result.text
        expected = 2 if kind == "EquipmentSkillCast" else 1
        for key in ("other_task", "patch_task"):
            assert runtime.sync(token)["user"]["equipment"]["missions"][key]["value"] == expected
    runtime.database.close()
    cold = Runtime(runtime.settings)
    try:
        for key in ("other_task", "patch_task"):
            assert cold.sync(token)["user"]["equipment"]["missions"][key]["value"] == expected
    finally:
        cold.database.close()
